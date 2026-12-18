from unittest.mock import patch

import pytest

from backend.app.ai.embedding_client import EMBEDDING_MODEL
from backend.app.documents.text_chunker import TextChunk
from backend.app.rag.retriever import extract_identifiers, retrieve
from backend.app.rag.vector_store import (
    InMemoryVectorStore,
    VectorEntry,
)


def make_entry(document_id, page_number, text, embedding):
    return VectorEntry(
        document_id=document_id,
        chunk=TextChunk(
            filename=f"{document_id}.pdf",
            page_number=page_number,
            chunk_index=page_number,
            start_offset=0,
            end_offset=len(text),
            text=text,
        ),
        embedding=embedding,
    )


@pytest.fixture
def store():
    entries = [
        make_entry(
            "scanned",
            1,
            "Invoice F-2026-001. Total EUR 3050.",
            (1.0, 0.0),
        ),
        make_entry(
            "scanned",
            2,
            "Invoice INV-2026-002. Total EUR 1800.",
            (0.8, 0.6),
        ),
        make_entry(
            "invoice",
            1,
            "Invoice INV-2026-002. Total EUR 1800.",
            (0.6, 0.8),
        ),
        make_entry(
            "contract",
            1,
            "Contract CF-2026-001.",
            (0.0, 1.0),
        ),
        make_entry(
            "contract",
            2,
            "Payment within 60 days.",
            (0.9, 0.1),
        ),
    ]

    return InMemoryVectorStore(
        entries,
        embedding_model=EMBEDDING_MODEL,
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Invoice INV-2026-002", {"INV-2026-002"}),
        ("Contract cf-2026-001", {"CF-2026-001"}),
        ("Date 01/12/2026", set()),
        ("No identifier", set()),
        (
            "Compare F-2026-001 and INV-2026-002",
            {"F-2026-001", "INV-2026-002"},
        ),
    ],
)
def test_extract_identifiers(text, expected):
    assert extract_identifiers(text) == expected


def test_retrieve_selects_correct_pages(store):
    with patch(
        "backend.app.rag.retriever.embed_query",
        return_value=(1.0, 0.0),
    ):
        results = retrieve(store, "Invoice INV-2026-002")

    assert len(results) == 2

    assert {
        (result.document_id, result.chunk.page_number)
        for result in results
    } == {
        ("scanned", 2),
        ("invoice", 1),
    }


def test_retrieve_preserves_contract_pages(store):
    with patch(
        "backend.app.rag.retriever.embed_query",
        return_value=(1.0, 0.0),
    ):
        results = retrieve(
            store,
            "Payment terms of contract CF-2026-001",
        )

    assert len(results) == 2

    assert all(
        result.document_id == "contract"
        for result in results
    )

    assert {
        result.chunk.page_number for result in results
    } == {1, 2}


@pytest.mark.parametrize(
    "question",
    [
        "Invoice INV-2099-999",
        "Invoice INV-2026-02",
        "Compare INV-2026-002 and INV-2099-999",
    ],
)
def test_missing_identifier_returns_no_results(store, question):
    with patch(
        "backend.app.rag.retriever.embed_query"
    ) as mock_embed:
        results = retrieve(store, question)

    assert results == ()
    mock_embed.assert_not_called()


def test_retrieve_without_identifier(store):
    with patch(
        "backend.app.rag.retriever.embed_query",
        return_value=(1.0, 0.0),
    ):
        results = retrieve(store, "Invoice amount", top_k=1)

    assert len(results) == 1
    assert results[0].document_id == "scanned"
    assert results[0].chunk.page_number == 1


def test_top_k_applied_after_page_filter(store):
    with patch(
        "backend.app.rag.retriever.embed_query",
        return_value=(1.0, 0.0),
    ):
        results = retrieve(
            store,
            "Invoice INV-2026-002",
            top_k=1,
        )

    assert len(results) == 1
    assert results[0].document_id == "scanned"
    assert results[0].chunk.page_number == 2


def test_retrieve_respects_minimum_score(store):
    with patch(
        "backend.app.rag.retriever.embed_query",
        return_value=(1.0, 0.0),
    ):
        results = retrieve(
            store,
            "Invoice INV-2026-002",
            min_score=0.75,
        )

    assert len(results) == 1
    assert results[0].chunk.page_number == 2