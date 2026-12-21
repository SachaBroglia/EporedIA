"""Private archive request envelope; no plaintext temporary-file spool."""

import base64
import binascii
import json
import re
import subprocess
import sys
from datetime import date
from uuid import UUID

from backend.app.archive.storage import MAX_ARCHIVE_BYTES
from backend.app.archive.workflow import UploadMetadata

MAX_ENVELOPE_BYTES = 4 * ((MAX_ARCHIVE_BYTES + 2) // 3) + 16384
EXTENSIONS = {
    "application/pdf": (".pdf",),
    "image/jpeg": (".jpeg", ".jpg"),
    "image/png": (".png",),
}


class UploadInputError(Exception):
    def __init__(self, status: int):
        super().__init__("Archive input refused.")
        self.status = status


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON field.")
        result[key] = value
    return result


def _flat_object(raw: bytes | bytearray) -> None:
    # Reject nested containers and excessive field counts before JSON can
    # expand a small wire payload into millions of Python objects.
    quoted = escaped = False
    braces = commas = 0
    for byte in raw:
        if quoted:
            if escaped:
                escaped = False
            elif byte == 92:  # backslash
                escaped = True
            elif byte == 34:  # quote
                quoted = False
        elif byte == 34:
            quoted = True
        elif byte in (91, 93):  # array
            raise ValueError
        elif byte in (123, 125):  # object delimiters
            braces += 1
            if braces > 2:
                raise ValueError
        elif byte == 44:
            commas += 1
            if commas > 5:
                raise ValueError


def decode_envelope(raw: bytes | bytearray, site: UUID | None):
    """Validate metadata and decode only the bounded, strict JSON envelope."""
    if len(raw) > MAX_ENVELOPE_BYTES:
        raise UploadInputError(413)
    try:
        _flat_object(raw)
        body = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
        required = {"title", "category", "original_filename", "content_type", "content"}
        if (
            not isinstance(body, dict)
            or not required <= body.keys()
            or body.keys() - required - {"document_date"}
            or any(not isinstance(body[key], str) for key in required)
        ):
            raise ValueError
        media = body["content_type"]
        if media not in EXTENSIONS:
            raise UploadInputError(415)
        if not body["original_filename"].lower().endswith(EXTENSIONS[media]):
            raise UploadInputError(415)
        document_date = body.get("document_date")
        if document_date is not None:
            if not isinstance(document_date, str) or not re.fullmatch(
                r"[0-9]{4}-[0-9]{2}-[0-9]{2}", document_date
            ):
                raise ValueError
            document_date = date.fromisoformat(document_date)
        metadata = UploadMetadata(
            title=body["title"],
            category=body["category"],
            original_filename=body["original_filename"],
            content_type=media,
            site_id=site,
            document_date=document_date,
        )
        # Reject lone surrogate characters before sending metadata to PostgreSQL.
        metadata.title.encode("utf-8")
        metadata.original_filename.encode("utf-8")
        encoded = body["content"]
        if len(encoded) > 4 * ((MAX_ARCHIVE_BYTES + 2) // 3):
            raise UploadInputError(413)
        content = base64.b64decode(encoded, validate=True)
        if base64.b64encode(content).decode("ascii") != encoded:
            raise ValueError
        if not content:
            raise ValueError
        if len(content) > MAX_ARCHIVE_BYTES:
            raise UploadInputError(413)
    except (ValueError, TypeError, RecursionError, binascii.Error):
        raise UploadInputError(400) from None
    return metadata, content


def inspect_content(media: str, content: bytes) -> None:
    """Parse in a short-lived bounded child; never echo file data or parser logs."""
    if media not in EXTENSIONS or not 1 <= len(content) <= MAX_ARCHIVE_BYTES:
        raise UploadInputError(415)
    try:
        result = subprocess.run(
            [sys.executable, "-m", "backend.app.archive.inspect_file", media],
            input=content,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env={"PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1"},
            timeout=10,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise UploadInputError(422) from None
    except OSError:
        raise UploadInputError(503) from None
    if result.returncode == 2:
        raise UploadInputError(503)
    if result.returncode != 0:
        raise UploadInputError(422)
