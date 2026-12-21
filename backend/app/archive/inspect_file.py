"""Bounded format inspection, not malware detection or a security sandbox."""

import resource
import sys
from io import BytesIO

MAX_BYTES = 10 * 1024 * 1024
MAX_PIXELS = 20_000_000


def main() -> int:
    # Linux backend only. Set limits before importing either file parser.
    resource.setrlimit(resource.RLIMIT_AS, (256 * 1024**2, 256 * 1024**2))
    resource.setrlimit(resource.RLIMIT_CPU, (5, 6))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    try:
        from PIL import Image
        from pypdf import PdfReader
    except ImportError:
        return 2

    try:
        if len(sys.argv) != 2:
            return 1
        media = sys.argv[1]
        data = sys.stdin.buffer.read(MAX_BYTES + 1)
        if not 1 <= len(data) <= MAX_BYTES:
            return 1
        if media == "application/pdf":
            if not data.startswith(b"%PDF-") or not data.rstrip().endswith(b"%%EOF"):
                return 1
            reader = PdfReader(BytesIO(data), strict=True)
            if reader.is_encrypted or not 1 <= len(reader.pages) <= 200:
                return 1
        elif media in ("image/png", "image/jpeg"):
            expected = "PNG" if media == "image/png" else "JPEG"
            with Image.open(BytesIO(data), formats=[expected]) as image:
                if (
                    image.format != expected
                    or image.width * image.height > MAX_PIXELS
                    or getattr(image, "n_frames", 1) != 1
                ):
                    return 1
                image.verify()
            with Image.open(BytesIO(data), formats=[expected]) as image:
                image.load()
        else:
            return 1
    except Exception:  # noqa: BLE001 - malformed/oversized content fails closed
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
