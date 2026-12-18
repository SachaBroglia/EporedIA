from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas

from backend.app.documents import router as documents_router
from backend.app.main import app

client = TestClient(app)


def make_pdf(*pages: str) -> bytes:
    """Create a synthetic PDF in memory."""

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, invariant=1)

    pdf.setTitle("Test Business Document")
    pdf.setAuthor("EporedIA")

    for text in pages:
        y = 750

        for line in text.splitlines():
            pdf.drawString(40, y, line)
            y -= 18

        pdf.showPage()

    pdf.save()
    return buffer.getvalue()


def test_upload_pdf_success():
    content = make_pdf(
        "Payment terms: 30 days.",
        "Total amount: EUR 1500.",
    )

    response = client.post(
        "/documents/upload",
        files={"file": ("contract.pdf", content, "application/pdf")},
    )

    assert response.status_code == 200

    data = response.json()

    assert data["filename"] == "contract.pdf"
    assert data["title"] == "Test Business Document"
    assert data["author"] == "EporedIA"
    assert data["page_count"] == 2
    assert data["chunk_count"] == 2

    assert data["pages"][0]["page_number"] == 1
    assert data["pages"][0]["text"] == "Payment terms: 30 days."

    assert data["pages"][1]["page_number"] == 2
    assert data["pages"][1]["text"] == "Total amount: EUR 1500."

    assert data["chunks"][0]["filename"] == "contract.pdf"
    assert data["chunks"][0]["page_number"] == 1
    assert data["chunks"][1]["page_number"] == 2


def test_upload_pdf_chunking():
    text = "\n".join(["Business information and payment conditions."] * 30)

    content = make_pdf(text)

    response = client.post(
        "/documents/upload",
        files={"file": ("document.pdf", content, "application/pdf")},
    )

    assert response.status_code == 200

    data = response.json()

    assert data["page_count"] == 1
    assert data["chunk_count"] > 1

    for chunk in data["chunks"]:
        assert len(chunk["text"]) <= 800
        assert chunk["page_number"] == 1

        original_text = data["pages"][0]["text"]
        start = chunk["start_offset"]
        end = chunk["end_offset"]

        assert chunk["text"] == original_text[start:end]


def test_upload_uppercase_extension():
    content = make_pdf("Business document.")

    response = client.post(
        "/documents/upload",
        files={"file": ("document.PDF", content, "application/pdf")},
    )

    assert response.status_code == 200


def test_upload_missing_file():
    response = client.post("/documents/upload")

    assert response.status_code == 422


@pytest.mark.parametrize(
    "filename",
    [
        "document.txt",
        "document.docx",
    ],
)
def test_upload_unsupported_extension(filename):
    response = client.post(
        "/documents/upload",
        files={"file": (filename, b"Invalid content", "text/plain")},
    )

    assert response.status_code == 415
    assert response.json()["detail"] == (
        "Only PDF, JPEG and PNG documents are supported."
    )


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"", "The PDF file is empty."),
        (b"Invalid content", "The file is not a valid PDF."),
        (b"%PDF-1.7\nbroken", "Unable to process the PDF document."),
    ],
)
def test_upload_invalid_pdf(content, message):
    response = client.post(
        "/documents/upload",
        files={"file": ("invalid.pdf", content, "application/pdf")},
    )

    assert response.status_code == 422
    assert response.json()["detail"] == message


def test_upload_pdf_without_text():
    content = make_pdf("")

    response = client.post(
        "/documents/upload",
        files={"file": ("blank.pdf", content, "application/pdf")},
    )

    assert response.status_code == 422
    assert response.json()["detail"] == ("The PDF contains no extractable text.")


def test_upload_pdf_size_limit(monkeypatch):
    content = make_pdf("Business document.")

    monkeypatch.setattr(
        documents_router,
        "MAX_PDF_SIZE",
        len(content) - 1,
    )

    response = client.post(
        "/documents/upload",
        files={"file": ("large.pdf", content, "application/pdf")},
    )

    assert response.status_code == 413
    assert response.json()["detail"] == ("The PDF exceeds the maximum file size.")
