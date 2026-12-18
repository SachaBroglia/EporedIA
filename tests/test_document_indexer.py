from unittest.mock import patch

import pytest

from backend.app.ai.embedding_client import (
    EMBEDDING_MODEL,
    MAX_EMBEDDING_BATCH_SIZE,
    EmbeddingError,
)
from backend.app.documents.models import Document, DocumentPage
from backend.app.rag.document_indexer import (
    MAX_INDEX_CHUNKS,
    MAX_INDEX_DOCUMENTS,
    DocumentSource,
    build_document_index,
    create_document_source,
)


def make_document(*texts, filename="sample.pdf"):
    return Document(
        filename=filename,
        title="Test document",
        author="EporedIA tests",
        pages=tuple(
            DocumentPage(
                page_number=number,
                text=text,
            )
            for number, text in enumerate(texts, start=1)
        ),
    )


def make_source(content, *texts, filename="sample.pdf"):
    document = make_document(*texts, filename=filename)
    return create_document_source(document, content)


def test_create_document_source_sha256():
    source = make_source(b"abc", "Business document")

    assert source.document_id == (
        "ba7816bf8f01cfea414140de5dae2223"
        "b00361a396177a9cb410ff61f20015ad"
    )


def test_different_content_creates_different_identifiers():
    first = make_source(b"first", "First document")
    second = make_source(b"second", "Second document")

    assert first.document_id != second.document_id


def test_build_index_preserves_document_metadata():
    first = make_source(
        b"first",
        "Invoice information.",
        "Payment conditions.",
        filename="invoice.pdf",
    )

    second = make_source(
        b"second",
        "Business report.",
        filename="report.pdf",
    )

    with patch(
        "backend.app.rag.document_indexer.generate_embeddings",
        return_value=(
            (1.0, 0.0),
            (0.8, 0.6),
            (0.0, 1.0),
        ),
    ):
        index = build_document_index([first, second])

    assert index.size == 3
    assert index.dimension == 2
    assert index.embedding_model == EMBEDDING_MODEL

    assert [
        (
            entry.document_id,
            entry.chunk.filename,
            entry.chunk.page_number,
        )
        for entry in index.entries
    ] == [
        (first.document_id, "invoice.pdf", 1),
        (first.document_id, "invoice.pdf", 2),
        (second.document_id, "report.pdf", 1),
    ]


def test_embeddings_are_generated_in_batches():
    page_count = MAX_EMBEDDING_BATCH_SIZE + 1

    source = make_source(
        b"multiple-pages",
        *(
            f"Business information for page {number}."
            for number in range(page_count)
        ),
    )

    with patch(
        "backend.app.rag.document_indexer.generate_embeddings",
        side_effect=lambda texts: tuple(
            (1.0, 0.0) for _ in texts
        ),
    ) as mock_embeddings:
        index = build_document_index([source])

    assert index.size == page_count
    assert mock_embeddings.call_count == 2

    assert [
        len(call.args[0])
        for call in mock_embeddings.call_args_list
    ] == [MAX_EMBEDDING_BATCH_SIZE, 1]


def test_empty_sources_rejected():
    with pytest.raises(
        ValueError,
        match="At least one document",
    ):
        build_document_index([])


def test_duplicate_documents_rejected():
    first = make_source(
        b"same-content",
        "Invoice.",
        filename="invoice.pdf",
    )

    second = make_source(
        b"same-content",
        "Invoice.",
        filename="invoice_copy.pdf",
    )

    with pytest.raises(
        ValueError,
        match="Duplicate documents",
    ):
        build_document_index([first, second])


def test_blank_document_identifier_rejected():
    source = DocumentSource(
        document_id=" ",
        document=make_document("Business document."),
    )

    with pytest.raises(
        ValueError,
        match="A document identifier is required",
    ):
        build_document_index([source])


def test_document_without_text_rejected():
    source = make_source(b"empty-document", "")

    with pytest.raises(
        ValueError,
        match="no indexable text",
    ):
        build_document_index([source])


def test_document_limit_enforced():
    sources = [
        make_source(
            f"document-{number}".encode(),
            f"Business document {number}.",
        )
        for number in range(MAX_INDEX_DOCUMENTS + 1)
    ]

    with pytest.raises(
        ValueError,
        match="maximum number of indexed documents",
    ):
        build_document_index(sources)


def test_chunk_limit_enforced():
    source = make_source(
        b"large-document",
        *(
            f"Business information for page {number}."
            for number in range(MAX_INDEX_CHUNKS + 1)
        ),
    )

    with pytest.raises(
        ValueError,
        match="maximum number of indexed chunks",
    ):
        build_document_index([source])


def test_embedding_error_propagates():
    source = make_source(b"invoice", "Invoice information.")

    with (
        patch(
            "backend.app.rag.document_indexer.generate_embeddings",
            side_effect=EmbeddingError("Service unavailable"),
        ),
        pytest.raises(
            EmbeddingError,
            match="Service unavailable",
        ),
    ):
        build_document_index([source])