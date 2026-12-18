import pytest

from backend.app.documents.text_chunker import TextChunk
from backend.app.rag.vector_store import (
    InMemoryVectorStore,
    VectorEntry,
    cosine_similarity,
    dot_product,
    normalize_vector,
)

MODEL = "test-embedding"


def make_entry(document_id, embedding, index=1):
    return VectorEntry(
        document_id=document_id,
        chunk=TextChunk(
            filename="document.pdf",
            page_number=1,
            chunk_index=index,
            start_offset=0,
            end_offset=8,
            text="Document",
        ),
        embedding=embedding,
    )


def make_store():
    return InMemoryVectorStore(
        [
            make_entry("doc-1", (1.0, 0.0)),
            make_entry("doc-2", (0.6, 0.8)),
            make_entry("doc-3", (0.0, 1.0)),
        ],
        embedding_model=MODEL,
    )


def test_vector_normalization():
    assert normalize_vector((3.0, 4.0)) == pytest.approx(
        (0.6, 0.8)
    )


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        ((1.0, 0.0), (1.0, 0.0), 1.0),
        ((1.0, 0.0), (0.0, 1.0), 0.0),
        ((1.0, 0.0), (-1.0, 0.0), -1.0),
        ((3.0, 4.0), (6.0, 8.0), 1.0),
    ],
)
def test_cosine_similarity(a, b, expected):
    assert cosine_similarity(a, b) == pytest.approx(expected)


@pytest.mark.parametrize(
    "function",
    [
        dot_product,
        cosine_similarity,
    ],
)
def test_vector_dimension_mismatch(function):
    with pytest.raises(ValueError):
        function((1.0, 0.0), (1.0,))


@pytest.mark.parametrize(
    ("vector", "error"),
    [
        ((), ValueError),
        ((0.0, 0.0), ValueError),
        ((float("nan"), 1.0), ValueError),
        ((float("inf"), 1.0), ValueError),
        ((True, 1.0), TypeError),
        (("Invalid", 1.0), TypeError),
        ((10**400,), ValueError),
        ((1.7e308, 1.7e308), ValueError),
    ],
)
def test_invalid_vectors(vector, error):
    with pytest.raises(error):
        normalize_vector(vector)


def test_search_ranking():
    store = make_store()

    results = store.search(
        (1.0, 0.0),
        embedding_model=MODEL,
    )

    assert store.size == 3
    assert store.dimension == 2

    assert [result.document_id for result in results] == [
        "doc-1",
        "doc-2",
        "doc-3",
    ]

    assert [result.score for result in results] == pytest.approx(
        [1.0, 0.6, 0.0]
    )

    assert results[0].chunk.filename == "document.pdf"
    assert results[0].chunk.page_number == 1
    assert results[0].chunk.text == "Document"


@pytest.mark.parametrize(
    ("top_k", "expected"),
    [
        (1, 1),
        (10, 3),
    ],
)
def test_top_k(top_k, expected):
    results = make_store().search(
        (1.0, 0.0),
        embedding_model=MODEL,
        top_k=top_k,
    )

    assert len(results) == expected


def test_minimum_similarity():
    results = make_store().search(
        (1.0, 0.0),
        embedding_model=MODEL,
        min_score=0.7,
    )

    assert len(results) == 1
    assert results[0].document_id == "doc-1"


def test_search_without_results():
    results = make_store().search(
        (-1.0, 0.0),
        embedding_model=MODEL,
        min_score=0.5,
    )

    assert results == ()


def test_duplicate_document_chunk():
    entry = make_entry("doc-1", (1.0, 0.0))

    with pytest.raises(
        ValueError,
        match="Duplicate document chunk detected",
    ):
        InMemoryVectorStore(
            [entry, entry],
            embedding_model=MODEL,
        )


def test_same_filename_different_documents():
    store = InMemoryVectorStore(
        [
            make_entry("doc-1", (1.0, 0.0)),
            make_entry("doc-2", (1.0, 0.0)),
        ],
        embedding_model=MODEL,
    )

    assert store.size == 2


def test_inconsistent_index_dimensions():
    with pytest.raises(
        ValueError,
        match="Embedding dimensions are inconsistent",
    ):
        InMemoryVectorStore(
            [
                make_entry("doc-1", (1.0, 0.0)),
                make_entry("doc-2", (1.0,)),
            ],
            embedding_model=MODEL,
        )


def test_empty_vector_store():
    with pytest.raises(
        ValueError,
        match="The vector store cannot be empty",
    ):
        InMemoryVectorStore(
            [],
            embedding_model=MODEL,
        )


def test_empty_embedding_model():
    with pytest.raises(
        ValueError,
        match="An embedding model is required",
    ):
        InMemoryVectorStore(
            [make_entry("doc-1", (1.0, 0.0))],
            embedding_model="",
        )


def test_empty_document_identifier():
    with pytest.raises(
        ValueError,
        match="A document identifier is required",
    ):
        InMemoryVectorStore(
            [make_entry("", (1.0, 0.0))],
            embedding_model=MODEL,
        )


def test_query_model_mismatch():
    with pytest.raises(
        ValueError,
        match="The query embedding model does not match the index",
    ):
        make_store().search(
            (1.0, 0.0),
            embedding_model="different-model",
        )


def test_query_dimension_mismatch():
    with pytest.raises(
        ValueError,
        match="The query embedding dimension does not match",
    ):
        make_store().search(
            (1.0,),
            embedding_model=MODEL,
        )


@pytest.mark.parametrize("top_k", [0, -1])
def test_invalid_top_k(top_k):
    with pytest.raises(ValueError):
        make_store().search(
            (1.0, 0.0),
            embedding_model=MODEL,
            top_k=top_k,
        )


@pytest.mark.parametrize(
    "min_score",
    [-1.1, 1.1, float("nan")],
)
def test_invalid_minimum_similarity(min_score):
    with pytest.raises(ValueError):
        make_store().search(
            (1.0, 0.0),
            embedding_model=MODEL,
            min_score=min_score,
        )


def test_zero_query_vector():
    with pytest.raises(ValueError):
        make_store().search(
            (0.0, 0.0),
            embedding_model=MODEL,
        )


def test_equal_similarity_order():
    store = InMemoryVectorStore(
        [
            make_entry("doc-1", (1.0, 0.0)),
            make_entry("doc-2", (1.0, 0.0)),
        ],
        embedding_model=MODEL,
    )

    results = store.search(
        (1.0, 0.0),
        embedding_model=MODEL,
    )

    assert [result.document_id for result in results] == [
        "doc-1",
        "doc-2",
    ]