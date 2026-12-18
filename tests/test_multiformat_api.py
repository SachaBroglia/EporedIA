from io import BytesIO
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from backend.app.documents import ocr_extractor
from backend.app.documents import router as documents_router
from backend.app.main import app

client = TestClient(app)


def make_image(image_format: str = "PNG") -> bytes:
    with BytesIO() as buffer, Image.new("RGB", (400, 200), "white") as image:
        image.save(buffer, format=image_format)
        return buffer.getvalue()


def make_pdf(*page_types: str) -> bytes:
    buffer = BytesIO()

    pdf = canvas.Canvas(
        buffer,
        pagesize=(300, 400),
        invariant=1,
    )

    for page_type in page_types:
        if page_type == "text":
            pdf.drawString(30, 350, "Digital document.")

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


@pytest.mark.parametrize(
    ("filename", "image_format"),
    [
        ("invoice.jpg", "JPEG"),
        ("invoice.jpeg", "JPEG"),
        ("invoice.PNG", "PNG"),
    ],
)
def test_upload_image_success(
    monkeypatch,
    filename,
    image_format,
):
    mock_ocr = Mock(return_value="Total: EUR 1500.")

    monkeypatch.setattr(
        ocr_extractor.pytesseract,
        "image_to_string",
        mock_ocr,
    )

    response = client.post(
        "/documents/upload",
        files={
            "file": (
                filename,
                make_image(image_format),
                f"image/{image_format.lower()}",
            )
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["filename"] == filename
    assert data["source_format"] == image_format.lower()
    assert data["page_count"] == 1
    assert data["chunk_count"] == 1
    assert data["title"] is None
    assert data["author"] is None

    assert data["pages"][0]["extraction_method"] == "ocr"
    assert data["pages"][0]["text"] == "Total: EUR 1500."

    assert data["chunks"][0]["page_number"] == 1
    assert data["chunks"][0]["text"] == "Total: EUR 1500."

    mock_ocr.assert_called_once()


@pytest.mark.parametrize(
    ("filename", "image_format"),
    [
        ("invoice.jpg", "PNG"),
        ("invoice.png", "JPEG"),
    ],
)
def test_image_format_mismatch(
    monkeypatch,
    filename,
    image_format,
):
    mock_ocr = Mock()

    monkeypatch.setattr(
        ocr_extractor.pytesseract,
        "image_to_string",
        mock_ocr,
    )

    response = client.post(
        "/documents/upload",
        files={
            "file": (
                filename,
                make_image(image_format),
                "application/octet-stream",
            )
        },
    )

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "The image format does not match the file extension."
    )

    mock_ocr.assert_not_called()


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"", "The image file is empty."),
        (b"Invalid image", "Unable to process the image."),
    ],
)
def test_invalid_image_upload(content, message):
    response = client.post(
        "/documents/upload",
        files={"file": ("invalid.jpg", content, "image/jpeg")},
    )

    assert response.status_code == 422
    assert response.json()["detail"] == message


def test_disguised_unsupported_image():
    response = client.post(
        "/documents/upload",
        files={
            "file": (
                "invoice.jpg",
                make_image("GIF"),
                "image/jpeg",
            )
        },
    )

    assert response.status_code == 422
    assert response.json()["detail"] == ("Only JPEG and PNG images are supported.")


def test_image_upload_size_limit(monkeypatch):
    content = make_image()

    monkeypatch.setattr(
        documents_router,
        "MAX_IMAGE_SIZE",
        len(content) - 1,
    )

    response = client.post(
        "/documents/upload",
        files={"file": ("large.png", content, "image/png")},
    )

    assert response.status_code == 413
    assert response.json()["detail"] == ("The image exceeds the maximum file size.")


def test_image_without_text(monkeypatch):
    monkeypatch.setattr(
        ocr_extractor.pytesseract,
        "image_to_string",
        Mock(return_value=""),
    )

    response = client.post(
        "/documents/upload",
        files={"file": ("blank.png", make_image(), "image/png")},
    )

    assert response.status_code == 422
    assert response.json()["detail"] == ("The image contains no recognizable text.")


@pytest.mark.parametrize("filename", ["invoice.png", "invoice.pdf"])
def test_ocr_service_unavailable(monkeypatch, filename):
    monkeypatch.setattr(
        ocr_extractor.pytesseract,
        "image_to_string",
        Mock(side_effect=RuntimeError("OCR timeout")),
    )

    if filename.endswith(".pdf"):
        content = make_pdf("image")
        media_type = "application/pdf"
    else:
        content = make_image()
        media_type = "image/png"

    response = client.post(
        "/documents/upload",
        files={"file": (filename, content, media_type)},
    )

    assert response.status_code == 503
    assert response.json()["detail"] == ("The OCR service failed or is unavailable.")


def test_upload_scanned_pdf(monkeypatch):
    monkeypatch.setattr(
        ocr_extractor.pytesseract,
        "image_to_string",
        Mock(return_value="Scanned invoice."),
    )

    response = client.post(
        "/documents/upload",
        files={
            "file": (
                "scanned.pdf",
                make_pdf("image"),
                "application/pdf",
            )
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["source_format"] == "pdf"
    assert data["page_count"] == 1
    assert data["pages"][0]["extraction_method"] == "ocr"
    assert data["pages"][0]["text"] == "Scanned invoice."


def test_upload_mixed_pdf(monkeypatch):
    monkeypatch.setattr(
        ocr_extractor.pytesseract,
        "image_to_string",
        Mock(return_value="Scanned invoice."),
    )

    response = client.post(
        "/documents/upload",
        files={
            "file": (
                "mixed.pdf",
                make_pdf("text", "image", "blank"),
                "application/pdf",
            )
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["page_count"] == 3
    assert data["chunk_count"] == 2

    assert [page["extraction_method"] for page in data["pages"]] == [
        "text",
        "ocr",
        "empty",
    ]

    assert [chunk["page_number"] for chunk in data["chunks"]] == [1, 2]


def test_digital_pdf_upload_skips_ocr(monkeypatch):
    mock_ocr = Mock()

    monkeypatch.setattr(
        ocr_extractor.pytesseract,
        "image_to_string",
        mock_ocr,
    )

    response = client.post(
        "/documents/upload",
        files={
            "file": (
                "digital.pdf",
                make_pdf("text"),
                "application/pdf",
            )
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["source_format"] == "pdf"
    assert data["pages"][0]["extraction_method"] == "text"

    mock_ocr.assert_not_called()
