from io import BytesIO

import pytest
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen import canvas

from backend.app.documents import pdf_extractor
from backend.app.documents.pdf_extractor import (
    PDFExtractionError,
    extract_pdf,
)


def make_pdf(pages: tuple[str, ...]) -> bytes:
    """Create a synthetic PDF in memory."""

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, invariant=1)

    pdf.setTitle("Test Business Document")
    pdf.setAuthor("EporedIA")

    for text in pages:
        if text:
            pdf.drawString(40, 750, text)

        pdf.showPage()

    pdf.save()
    return buffer.getvalue()


def writer_to_bytes(writer: PdfWriter) -> bytes:
    """Serialize a PDF writer to bytes."""

    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def test_extract_pdf_success():
    content = make_pdf(
        (
            "Payment terms: 30 days.",
            "Total amount: EUR 1500.",
        )
    )

    document = extract_pdf(content, "contract.pdf")

    assert document.filename == "contract.pdf"
    assert document.title == "Test Business Document"
    assert document.author == "EporedIA"
    assert document.page_count == 2

    assert document.pages[0].page_number == 1
    assert document.pages[0].text == "Payment terms: 30 days."

    assert document.pages[1].page_number == 2
    assert document.pages[1].text == "Total amount: EUR 1500."


def test_pdf_without_title_and_author():
    reader = PdfReader(BytesIO(make_pdf(("Business document",))))
    writer = PdfWriter()
    writer.add_page(reader.pages[0])

    document = extract_pdf(writer_to_bytes(writer), "document.pdf")

    assert document.title is None
    assert document.author is None
    assert document.page_count == 1


def test_preserve_blank_pages():
    content = make_pdf(
        (
            "First page",
            "",
            "Third page",
        )
    )

    document = extract_pdf(content, "document.pdf")

    assert document.page_count == 3
    assert document.pages[1].page_number == 2
    assert document.pages[1].text == ""
    assert document.pages[2].page_number == 3
    assert document.pages[2].text == "Third page"


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"", "The PDF file is empty."),
        (b"Invalid document", "The file is not a valid PDF."),
        (b"%PDF-1.7\nbroken", "Unable to process the PDF document."),
    ],
)
def test_invalid_pdf(content, message):
    with pytest.raises(PDFExtractionError, match=message):
        extract_pdf(content, "invalid.pdf")


def test_encrypted_pdf():
    reader = PdfReader(BytesIO(make_pdf(("Confidential test",))))
    writer = PdfWriter()
    writer.add_page(reader.pages[0])
    writer.encrypt("test-password")

    with pytest.raises(
        PDFExtractionError,
        match="Encrypted PDFs are not supported.",
    ):
        extract_pdf(writer_to_bytes(writer), "encrypted.pdf")


def test_pdf_without_pages():
    writer = PdfWriter()

    with pytest.raises(
        PDFExtractionError,
        match="The PDF contains no pages.",
    ):
        extract_pdf(writer_to_bytes(writer), "empty.pdf")


def test_pdf_without_extractable_text():
    content = make_pdf(("",))

    with pytest.raises(
        PDFExtractionError,
        match="The PDF contains no extractable text.",
    ):
        extract_pdf(content, "blank.pdf")


def test_pdf_size_limit(monkeypatch):
    content = make_pdf(("Business document",))

    monkeypatch.setattr(
        pdf_extractor,
        "MAX_PDF_SIZE",
        len(content) - 1,
    )

    with pytest.raises(
        PDFExtractionError,
        match="The PDF exceeds the maximum file size.",
    ):
        extract_pdf(content, "large.pdf")


def test_pdf_page_limit(monkeypatch):
    content = make_pdf(("Page one", "Page two"))

    monkeypatch.setattr(pdf_extractor, "MAX_PDF_PAGES", 1)

    with pytest.raises(
        PDFExtractionError,
        match="The PDF exceeds the maximum page count.",
    ):
        extract_pdf(content, "many_pages.pdf")


def test_pdf_text_length_limit(monkeypatch):
    content = make_pdf(("This document contains business information.",))

    monkeypatch.setattr(pdf_extractor, "MAX_TEXT_LENGTH", 10)

    with pytest.raises(
        PDFExtractionError,
        match="The PDF exceeds the maximum extracted text length.",
    ):
        extract_pdf(content, "long_text.pdf")
