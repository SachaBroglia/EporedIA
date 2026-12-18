from io import BytesIO

import pytesseract
from PIL import Image, ImageOps

from backend.app.documents.models import Document, DocumentPage

MAX_IMAGE_SIZE = 10 * 1024 * 1024
MAX_IMAGE_PIXELS = 20_000_000
MAX_OCR_TEXT_LENGTH = 1_000_000
OCR_TIMEOUT = 30
OCR_LANGUAGE = "ita+eng"

SUPPORTED_IMAGE_FORMATS = frozenset({"JPEG", "PNG"})


class OCRExtractionError(Exception):
    """Raised when an image cannot be processed."""


class OCRServiceError(Exception):
    """Raised when the OCR engine cannot complete its task."""


def prepare_image(image: Image.Image) -> Image.Image:
    """Prepare an image for optical character recognition."""

    width, height = image.size

    if width * height > MAX_IMAGE_PIXELS:
        raise OCRExtractionError("The image exceeds the maximum pixel count.")

    oriented = ImageOps.exif_transpose(image)

    if "A" in oriented.getbands() or "transparency" in oriented.info:
        foreground = oriented.convert("RGBA")
        background = Image.new("RGBA", foreground.size, "white")
        oriented = Image.alpha_composite(background, foreground)

    grayscale = ImageOps.grayscale(oriented)

    return ImageOps.autocontrast(grayscale)


def recognize_text(image: Image.Image) -> str:
    """Recognize Italian and English text using Tesseract."""

    prepared = prepare_image(image)

    try:
        text = pytesseract.image_to_string(
            prepared,
            lang=OCR_LANGUAGE,
            config="--psm 3",
            timeout=OCR_TIMEOUT,
        ).strip()

    except pytesseract.TesseractNotFoundError as exc:
        raise OCRServiceError("The Tesseract OCR engine is not available.") from exc

    except (RuntimeError, OSError) as exc:
        raise OCRServiceError("OCR text recognition failed or timed out.") from exc

    if len(text) > MAX_OCR_TEXT_LENGTH:
        raise OCRExtractionError("The image exceeds the maximum extracted text length.")

    return text


def _extract_image(
    content: bytes,
    expected_format: str | None = None,
) -> tuple[str, str]:
    """Extract image text and identify its original format."""

    if not content:
        raise OCRExtractionError("The image file is empty.")

    if len(content) > MAX_IMAGE_SIZE:
        raise OCRExtractionError("The image exceeds the maximum file size.")

    try:
        with Image.open(BytesIO(content)) as image:
            if image.format not in SUPPORTED_IMAGE_FORMATS:
                raise OCRExtractionError("Only JPEG and PNG images are supported.")

            if expected_format is not None and image.format != expected_format:
                raise OCRExtractionError(
                    "The image format does not match the file extension."
                )

            if getattr(image, "n_frames", 1) != 1:
                raise OCRExtractionError("Animated images are not supported.")

            source_format = image.format.lower()
            text = recognize_text(image)

    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise OCRExtractionError("Unable to process the image.") from exc

    if not text:
        raise OCRExtractionError("The image contains no recognizable text.")

    return text, source_format


def extract_image_text(content: bytes) -> str:
    """Extract text from a JPEG or PNG image."""

    text, _ = _extract_image(content)

    return text


def extract_image_document(
    content: bytes,
    filename: str,
    expected_format: str | None = None,
) -> Document:
    """Convert an image into a structured document."""

    text, source_format = _extract_image(
        content,
        expected_format,
    )

    return Document(
        filename=filename,
        title=None,
        author=None,
        pages=(
            DocumentPage(
                page_number=1,
                text=text,
                extraction_method="ocr",
            ),
        ),
        source_format=source_format,
    )
