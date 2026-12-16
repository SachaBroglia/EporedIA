from dataclasses import dataclass
from io import BytesIO

from pypdf import PdfReader
from pypdf.errors import PyPdfError

MAX_PDF_SIZE = 10 * 1024 * 1024
MAX_PDF_PAGES = 200
MAX_TEXT_LENGTH = 1_000_000


class PDFExtractionError(Exception):
    """Raised when a PDF document cannot be processed."""


@dataclass(frozen=True)
class PDFPage:
    page_number: int
    text: str


@dataclass(frozen=True)
class PDFDocument:
    filename: str
    title: str | None
    author: str | None
    pages: tuple[PDFPage, ...]

    @property
    def page_count(self) -> int:
        return len(self.pages)


def extract_pdf(content: bytes, filename: str) -> PDFDocument:
    """Extract text and metadata from a PDF document."""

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

            for page_number, page in enumerate(reader.pages, start=1):
                text = (page.extract_text() or "").strip()
                total_text_length += len(text)

                if total_text_length > MAX_TEXT_LENGTH:
                    raise PDFExtractionError(
                        "The PDF exceeds the maximum extracted text length."
                    )

                pages.append(
                    PDFPage(
                        page_number=page_number,
                        text=text,
                    )
                )

            if not any(page.text for page in pages):
                raise PDFExtractionError("The PDF contains no extractable text.")

            return PDFDocument(
                filename=filename,
                title=metadata.title if metadata else None,
                author=metadata.author if metadata else None,
                pages=tuple(pages),
            )

    except (PyPdfError, ValueError, OSError, RecursionError) as exc:
        raise PDFExtractionError("Unable to process the PDF document.") from exc
