"""Explicit private archive configuration; never generate or log service keys."""

import base64
import json
import os
import stat
from collections.abc import Mapping
from pathlib import Path
from uuid import UUID

from backend.app.archive.storage import LocalArchiveStore


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError
        result[key] = value
    return result


def _key_id(value):
    identifier = UUID(value)
    if str(identifier) != value:
        raise ValueError
    return identifier


def load_archive_store(env: Mapping[str, str]) -> LocalArchiveStore | None:
    """Enable only with a private root and separate, pre-provisioned key file."""
    root_name = env.get("EPOREDIA_ARCHIVE_ROOT")
    file_name = env.get("EPOREDIA_ARCHIVE_KEY_FILE")
    if root_name is None and file_name is None:
        return None
    try:
        if not root_name or not file_name:
            raise ValueError
        root, key_file = Path(root_name), Path(file_name)
        if not root.is_absolute() or not key_file.is_absolute():
            raise ValueError
        if key_file.resolve(strict=True).is_relative_to(root.resolve(strict=True)):
            raise ValueError
        fd = os.open(key_file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.geteuid()
                or info.st_mode & 0o077
                or info.st_nlink != 1
            ):
                raise ValueError
            raw = stream.read(16385)
        if len(raw) > 16384:
            raise ValueError
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs)
        if not isinstance(data, dict) or set(data) != {"active_key", "keys"}:
            raise ValueError
        if not isinstance(data["keys"], dict) or not 1 <= len(data["keys"]) <= 32:
            raise ValueError
        keys = {}
        for identifier, encoded in data["keys"].items():
            if not isinstance(encoded, str):
                raise TypeError
            key = base64.b64decode(encoded, validate=True)
            if len(key) != 32 or base64.b64encode(key).decode("ascii") != encoded:
                raise ValueError
            keys[_key_id(identifier)] = key
        return LocalArchiveStore(
            root, keys=keys, active_key=_key_id(data["active_key"])
        )
    except Exception:  # noqa: BLE001 - no path, key, or malformed secret in diagnostics
        raise RuntimeError("Archive configuration is invalid.") from None
