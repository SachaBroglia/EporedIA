from io import BytesIO
from unittest.mock import Mock, call

import pytest
from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from backend.app.documents import pdf_extractor, pdf_ocr
from backend.app.documents.ocr_extractor import (
    OCRExtractionError,
    OCRServiceError,
)
from backend.app.documents.pdf_extractor import (
    PDFExtractionError,
    extract_pdf,
)
from backend.app.documents.pdf_ocr import (
    extract_scanned_page_text,
    render_pdf_page,
)


def make_pdf(*page_types: str) -> bytes:
    """Create digital, scanned and blank PDF pages."""

    buffer = BytesIO()

    pdf = canvas.Canvas(
        buffer,
        pagesize=(300, 400),
        invariant=1,
    )

    for page_type in page_types:
        if page_type == "text":
            pdf.drawString(30, 350, "Digital business document.")

        elif page_type == "image":
            with Image.new("RGB", (400, 200), "white") as image:
                pdf.drawImage(
                    ImageReader(image),
                    20,
                    150,
                    width=260,
                    height=120,
                )

        pdf.showPage()

    pdf.save()
    return buffer.getvalue()


def test_render_pdf_page():
    content = make_pdf("text")

    with render_pdf_page(content, 1) as image:
        assert image.width > 300
        assert image.height > 400
        assert image.mode == "L"


@pytest.mark.parametrize("page_number", [0, 2])
def test_invalid_page_number(page_number):
    with pytest.raises(
        OCRExtractionError,
        match="Invalid PDF page number.",
    ):
        render_pdf_page(make_pdf("text"), page_number)


def test_render_invalid_pdf():
    with pytest.raises(
        OCRExtractionError,
        match="Unable to render the PDF page.",
    ):
        render_pdf_page(b"Invalid PDF", 1)


def test_render_pixel_limit(monkeypatch):
    monkeypatch.setattr(pdf_ocr, "MAX_IMAGE_PIXELS", 100)

    with pytest.raises(
        OCRExtractionError,
        match="The rendered PDF page exceeds the maximum pixel count.",
    ):
        render_pdf_page(make_pdf("text"), 1)


def test_scanned_page_recognition(monkeypatch):
    mock_ocr = Mock(return_value="Scanned invoice.")

    monkeypatch.setattr(pdf_ocr, "recognize_text", mock_ocr)

    result = extract_scanned_page_text(
        make_pdf("image"),
        1,
    )

    assert result == "Scanned invoice."
    mock_ocr.assert_called_once()


def test_extract_mixed_pdf(monkeypatch):
    content = make_pdf("text", "image", "blank", "image")

    mock_ocr = Mock(
        side_effect=[
            "First scanned invoice.",
            "Second scanned invoice.",
        ]
    )

    monkeypatch.setattr(
        pdf_extractor,
        "extract_scanned_page_text",
        mock_ocr,
    )

    document = extract_pdf(content, "mixed.pdf")

    assert document.page_count == 4
    assert document.source_format == "pdf"

    assert [page.extraction_method for page in document.pages] == [
        "text",
        "ocr",
        "empty",
        "ocr",
    ]

    assert document.pages[0].text == "Digital business document."
    assert document.pages[1].text == "First scanned invoice."
    assert document.pages[2].text == ""
    assert document.pages[3].text == "Second scanned invoice."

    assert mock_ocr.call_args_list == [
        call(content, 2),
        call(content, 4),
    ]


def test_extract_scanned_only_pdf(monkeypatch):
    monkeypatch.setattr(
        pdf_extractor,
        "extract_scanned_page_text",
        Mock(return_value="Scanned document."),
    )

    document = extract_pdf(
        make_pdf("image"),
        "scanned.pdf",
    )

    assert document.page_count == 1
    assert document.pages[0].extraction_method == "ocr"
    assert document.pages[0].text == "Scanned document."


def test_scanned_pdf_without_text(monkeypatch):
    monkeypatch.setattr(
        pdf_extractor,
        "extract_scanned_page_text",
        Mock(return_value=""),
    )

    with pytest.raises(
        PDFExtractionError,
        match="The PDF contains no extractable text.",
    ):
        extract_pdf(make_pdf("image"), "blank_scan.pdf")


def test_ocr_page_limit(monkeypatch):
    monkeypatch.setattr(pdf_extractor, "MAX_OCR_PAGES", 1)

    mock_ocr = Mock(return_value="Scanned document.")

    monkeypatch.setattr(
        pdf_extractor,
        "extract_scanned_page_text",
        mock_ocr,
    )

    with pytest.raises(
        PDFExtractionError,
        match="The PDF exceeds the maximum OCR page count.",
    ):
        extract_pdf(
            make_pdf("image", "image"),
            "many_scans.pdf",
        )

    mock_ocr.assert_called_once()


def test_ocr_text_length_limit(monkeypatch):
    monkeypatch.setattr(
        pdf_extractor,
        "MAX_TEXT_LENGTH",
        5,
    )

    monkeypatch.setattr(
        pdf_extractor,
        "extract_scanned_page_text",
        Mock(return_value="Long scanned document."),
    )

    with pytest.raises(
        PDFExtractionError,
        match="The PDF exceeds the maximum extracted text length.",
    ):
        extract_pdf(make_pdf("image"), "long_scan.pdf")


def test_scanned_page_error(monkeypatch):
    monkeypatch.setattr(
        pdf_extractor,
        "extract_scanned_page_text",
        Mock(side_effect=OCRExtractionError("Invalid image.")),
    )

    with pytest.raises(
        PDFExtractionError,
        match="Unable to process scanned page 1",
    ):
        extract_pdf(make_pdf("image"), "invalid_scan.pdf")


def test_ocr_service_error(monkeypatch):
    monkeypatch.setattr(
        pdf_extractor,
        "extract_scanned_page_text",
        Mock(side_effect=OCRServiceError("OCR unavailable.")),
    )

    with pytest.raises(
        OCRServiceError,
        match="OCR unavailable.",
    ):
        extract_pdf(make_pdf("image"), "scanned.pdf")


def test_digital_pdf_does_not_use_ocr(monkeypatch):
    mock_ocr = Mock()

    monkeypatch.setattr(
        pdf_extractor,
        "extract_scanned_page_text",
        mock_ocr,
    )

    document = extract_pdf(
        make_pdf("text", "blank"),
        "digital.pdf",
    )

    assert document.pages[0].extraction_method == "text"
    assert document.pages[1].extraction_method == "empty"

    mock_ocr.assert_not_called()
