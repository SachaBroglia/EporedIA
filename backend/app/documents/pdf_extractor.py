from io import BytesIO

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from backend.app.documents.models import Document as PDFDocument
from backend.app.documents.models import DocumentPage as PDFPage
from backend.app.documents.ocr_extractor import OCRExtractionError
from backend.app.documents.pdf_ocr import extract_scanned_page_text

MAX_PDF_SIZE = 10 * 1024 * 1024
MAX_PDF_PAGES = 200
MAX_TEXT_LENGTH = 1_000_000
MAX_OCR_PAGES = 10


class PDFExtractionError(Exception):
    """Raised when a PDF document cannot be processed."""


def extract_pdf(content: bytes, filename: str) -> PDFDocument:
    """Extract text from digital and scanned PDF documents."""

    if not content:
        raise PDFExtractionError("The PDF file is empty.")

    if len(content) > MAX_PDF_SIZE:
        raise PDFExtractionError("The PDF exceeds the maximum file size.")

    if not content.startswith(b"%PDF-"):
        raise PDFExtractionError("The file is not a valid PDF.")

    try:
        with BytesIO(content) as stream:
            reader = PdfReader(stream)

            if reader.is_encrypted:
                raise PDFExtractionError("Encrypted PDFs are not supported.")

            if len(reader.pages) == 0:
                raise PDFExtractionError("The PDF contains no pages.")

            if len(reader.pages) > MAX_PDF_PAGES:
                raise PDFExtractionError("The PDF exceeds the maximum page count.")

            metadata = reader.metadata

            pages = []
            total_text_length = 0
            ocr_page_count = 0

            for page_number, page in enumerate(reader.pages, start=1):
                text = (page.extract_text() or "").strip()

                extraction_method = "text" if text else "empty"

                if not text and len(page.images) > 0:
                    ocr_page_count += 1

                    if ocr_page_count > MAX_OCR_PAGES:
                        raise PDFExtractionError(
                            "The PDF exceeds the maximum OCR page count."
                        )

                    try:
                        text = extract_scanned_page_text(
                            content,
                            page_number,
                        )

                    except OCRExtractionError as exc:
                        raise PDFExtractionError(
                            f"Unable to process scanned page " f"{page_number}: {exc}"
                        ) from exc

                    extraction_method = "ocr"

                total_text_length += len(text)

                if total_text_length > MAX_TEXT_LENGTH:
                    raise PDFExtractionError(
                        "The PDF exceeds the maximum " "extracted text length."
                    )

                pages.append(
                    PDFPage(
                        page_number=page_number,
                        text=text,
                        extraction_method=extraction_method,
                    )
                )

            if not any(page.text for page in pages):
                raise PDFExtractionError("The PDF contains no extractable text.")

            return PDFDocument(
                filename=filename,
                title=metadata.title if metadata else None,
                author=metadata.author if metadata else None,
                pages=tuple(pages),
                source_format="pdf",
            )

    except (
        PyPdfError,
        ValueError,
        OSError,
        RecursionError,
    ) as exc:
        raise PDFExtractionError("Unable to process the PDF document.") from exc
