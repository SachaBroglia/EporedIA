from contextlib import closing
from math import ceil, isfinite
from threading import Lock

import pypdfium2 as pdfium
from PIL import Image

from backend.app.documents.ocr_extractor import (
    MAX_IMAGE_PIXELS,
    OCRExtractionError,
    recognize_text,
)

PDF_RENDER_DPI = 200

PDFIUM_LOCK = Lock()


def render_pdf_page(
    content: bytes,
    page_number: int,
) -> Image.Image:
    """Render a PDF page as an image for OCR processing."""

    if page_number < 1:
        raise OCRExtractionError("Invalid PDF page number.")

    scale = PDF_RENDER_DPI / 72

    try:
        with (
            PDFIUM_LOCK,
            closing(pdfium.PdfDocument(content)) as document,
        ):
            if page_number > len(document):
                raise OCRExtractionError("Invalid PDF page number.")

            with closing(document[page_number - 1]) as page:
                width, height = page.get_size()

                if (
                    not isfinite(width)
                    or not isfinite(height)
                    or width <= 0
                    or height <= 0
                ):
                    raise OCRExtractionError("Invalid PDF page dimensions.")

                pixels = ceil(width * scale) * ceil(height * scale)

                if pixels > MAX_IMAGE_PIXELS:
                    raise OCRExtractionError(
                        "The rendered PDF page exceeds " "the maximum pixel count."
                    )

                with (
                    closing(page.render(scale=scale, grayscale=True)) as bitmap,
                    bitmap.to_pil() as image,
                ):
                    return image.copy()

    except (
        pdfium.PdfiumError,
        OSError,
        ValueError,
        OverflowError,
    ) as exc:
        raise OCRExtractionError("Unable to render the PDF page.") from exc


def extract_scanned_page_text(
    content: bytes,
    page_number: int,
) -> str:
    """Extract text from a rendered PDF page using OCR."""

    with render_pdf_page(content, page_number) as image:
        return recognize_text(image)
