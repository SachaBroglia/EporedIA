from hashlib import sha256
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from fastapi.testclient import TestClient

from backend.app.ai.embedding_client import EmbeddingError
from backend.app.documents.models import Document, DocumentPage
from backend.app.main import app
from backend.app.rag.answer_generator import RagAnswer, RagCitation
from backend.app.rag.document_indexer import MAX_INDEX_DOCUMENTS
from backend.app.rag.vector_store import InMemoryVectorStore

client = TestClient(app)

DOCUMENTS = Path("examples/documents")


@pytest.fixture
def pdf_file():
    return (
        "files",
        (
            "contratto_fornitura_001.pdf",
            (DOCUMENTS / "contratto_fornitura_001.pdf").read_bytes(),
            "application/pdf",
        ),
    )


def test_rag_multiple_documents(pdf_file):
    image_file = (
        "files",
        (
            "invoice_ocr_001.png",
            (DOCUMENTS / "invoice_ocr_001.png").read_bytes(),
            "image/png",
        ),
    )

    image_document = Document(
        filename="invoice_ocr_001.png",
        title=None,
        author=None,
        pages=(
            DocumentPage(
                page_number=1,
                text="Invoice total: EUR 1800.",
                extraction_method="ocr",
            ),
        ),
        source_format="png",
    )

    citation = RagCitation(
        source_id="S1",
        document_id=sha256(pdf_file[1][1]).hexdigest(),
        filename="contratto_fornitura_001.pdf",
        page_number=2,
        chunk_index=2,
        score=0.85,
        text="Il pagamento deve avvenire entro 60 giorni.",
    )

    answer = RagAnswer(
        answer="Il pagamento deve avvenire entro 60 giorni.",
        citations=(citation,),
        insufficient_information=False,
        language="it",
    )

    index = Mock(spec=InMemoryVectorStore)

    with (
        patch(
            "backend.app.documents.router.extract_image_document",
            return_value=image_document,
        ),
        patch(
            "backend.app.rag.router.build_document_index",
            return_value=index,
        ) as mock_index,
        patch(
            "backend.app.rag.router.generate_rag_answer",
            return_value=answer,
        ) as mock_answer,
    ):
        response = client.post(
            "/rag/ask",
            files=[pdf_file, image_file],
            data={
                "question": "Quali sono le condizioni di pagamento?",
                "language": "it",
            },
        )

    assert response.status_code == 200

    result = response.json()

    assert result["answer"] == answer.answer
    assert result["language"] == "it"
    assert result["insufficient_information"] is False
    assert len(result["citations"]) == 1
    assert result["citations"][0]["page_number"] == 2

    sources = mock_index.call_args.args[0]

    assert len(sources) == 2
    assert {source.document.source_format for source in sources} == {
        "pdf",
        "png",
    }

    assert mock_answer.call_args.kwargs["language"] == "it"


def test_rag_insufficient_information(pdf_file):
    answer = RagAnswer(
        answer="Le informazioni disponibili sono insufficienti.",
        citations=(),
        insufficient_information=True,
        language="it",
    )

    with (
        patch(
            "backend.app.rag.router.build_document_index",
            return_value=Mock(spec=InMemoryVectorStore),
        ),
        patch(
            "backend.app.rag.router.generate_rag_answer",
            return_value=answer,
        ),
    ):
        response = client.post(
            "/rag/ask",
            files=[pdf_file],
            data={"question": "Informazioni non disponibili?"},
        )

    assert response.status_code == 200
    assert response.json()["insufficient_information"] is True
    assert response.json()["citations"] == []
    assert response.json()["language"] == "it"


@pytest.mark.parametrize(
    ("question", "language"),
    [
        (" ", "it"),
        ("a" * 2001, "it"),
        ("Invoice total?", "fr"),
    ],
)
def test_rag_invalid_request(pdf_file, question, language):
    response = client.post(
        "/rag/ask",
        files=[pdf_file],
        data={
            "question": question,
            "language": language,
        },
    )

    assert response.status_code == 422


def test_rag_missing_documents():
    response = client.post(
        "/rag/ask",
        data={"question": "Invoice total?"},
    )

    assert response.status_code == 422


def test_rag_unsupported_file():
    response = client.post(
        "/rag/ask",
        files=[
            ("files", ("sample.txt", b"Text", "text/plain")),
        ],
        data={"question": "Business information?"},
    )

    assert response.status_code == 415


def test_rag_invalid_pdf():
    response = client.post(
        "/rag/ask",
        files=[
            (
                "files",
                ("invalid.pdf", b"Not a PDF", "application/pdf"),
            ),
        ],
        data={"question": "Business information?"},
    )

    assert response.status_code == 422


def test_rag_document_count_limit(pdf_file):
    response = client.post(
        "/rag/ask",
        files=[pdf_file] * (MAX_INDEX_DOCUMENTS + 1),
        data={"question": "Business information?"},
    )

    assert response.status_code == 413


def test_rag_individual_file_size_limit(pdf_file):
    with patch(
        "backend.app.documents.router.MAX_PDF_SIZE",
        10,
    ):
        response = client.post(
            "/rag/ask",
            files=[pdf_file],
            data={"question": "Business information?"},
        )

    assert response.status_code == 413


def test_rag_total_upload_size_limit(pdf_file):
    second_file = (
        "files",
        (
            "fattura_001.pdf",
            (DOCUMENTS / "fattura_001.pdf").read_bytes(),
            "application/pdf",
        ),
    )

    total_size = len(pdf_file[1][1]) + len(second_file[1][1])

    with patch(
        "backend.app.rag.router.MAX_RAG_UPLOAD_SIZE",
        total_size - 1,
    ):
        response = client.post(
            "/rag/ask",
            files=[pdf_file, second_file],
            data={"question": "Business information?"},
        )

    assert response.status_code == 413


def test_rag_duplicate_documents(pdf_file):
    response = client.post(
        "/rag/ask",
        files=[pdf_file, pdf_file],
        data={"question": "Business information?"},
    )

    assert response.status_code == 422
    assert "Duplicate documents" in response.json()["detail"]


def test_rag_embedding_service_failure(pdf_file):
    with patch(
        "backend.app.rag.router.build_document_index",
        side_effect=EmbeddingError("Service unavailable"),
    ):
        response = client.post(
            "/rag/ask",
            files=[pdf_file],
            data={"question": "Business information?"},
        )

    assert response.status_code == 502


def test_rag_generation_failure(pdf_file):
    with (
        patch(
            "backend.app.rag.router.build_document_index",
            return_value=Mock(spec=InMemoryVectorStore),
        ),
        patch(
            "backend.app.rag.router.generate_rag_answer",
            side_effect=RuntimeError("AI generation failed"),
        ),
    ):
        response = client.post(
            "/rag/ask",
            files=[pdf_file],
            data={"question": "Business information?"},
        )

    assert response.status_code == 502
