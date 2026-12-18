import json
from io import BytesIO
from unittest.mock import Mock
from urllib.error import HTTPError, URLError

import pytest

from backend.app.ai import embedding_client
from backend.app.ai.embedding_client import (
    EMBEDDING_MODEL,
    EMBEDDING_TIMEOUT,
    MAX_EMBEDDING_BATCH_SIZE,
    MAX_EMBEDDING_INPUT_LENGTH,
    OLLAMA_URL,
    QUERY_INSTRUCTION,
    EmbeddingError,
    embed_query,
    generate_embeddings,
)


def mock_response(monkeypatch, data):
    response = BytesIO(json.dumps(data).encode("utf-8"))
    mock_urlopen = Mock(return_value=response)

    monkeypatch.setattr(
        embedding_client,
        "urlopen",
        mock_urlopen,
    )

    return mock_urlopen


def test_generate_embeddings_success(monkeypatch):
    mock_urlopen = mock_response(
        monkeypatch,
        {
            "embeddings": [
                [0.6, 0.8],
                [0.8, 0.6],
            ]
        },
    )

    result = generate_embeddings(["Invoice", "Contract"])

    assert result == (
        (0.6, 0.8),
        (0.8, 0.6),
    )

    mock_urlopen.assert_called_once()

    request = mock_urlopen.call_args.args[0]
    payload = json.loads(request.data)

    assert request.full_url == f"{OLLAMA_URL}/api/embed"
    assert request.get_method() == "POST"
    assert request.get_header("Content-type") == "application/json"

    assert payload["model"] == EMBEDDING_MODEL
    assert payload["input"] == ["Invoice", "Contract"]
    assert payload["truncate"] is False

    assert (
        mock_urlopen.call_args.kwargs["timeout"]
        == EMBEDDING_TIMEOUT
    )


def test_embed_query(monkeypatch):
    mock_generate = Mock(return_value=((0.6, 0.8),))

    monkeypatch.setattr(
        embedding_client,
        "generate_embeddings",
        mock_generate,
    )

    result = embed_query("  Invoice payment terms  ")

    assert result == (0.6, 0.8)

    mock_generate.assert_called_once_with(
        (
            f"Instruct: {QUERY_INSTRUCTION}\n"
            "Query: Invoice payment terms",
        )
    )


@pytest.mark.parametrize(
    ("texts", "error"),
    [
        ("Invalid input", TypeError),
        ([], ValueError),
        ([""], ValueError),
        (["   "], ValueError),
        ([123], TypeError),
        (
            ["Invoice"] * (MAX_EMBEDDING_BATCH_SIZE + 1),
            ValueError,
        ),
        (
            ["a" * (MAX_EMBEDDING_INPUT_LENGTH + 1)],
            ValueError,
        ),
    ],
)
def test_invalid_embedding_inputs(monkeypatch, texts, error):
    mock_urlopen = Mock()

    monkeypatch.setattr(
        embedding_client,
        "urlopen",
        mock_urlopen,
    )

    with pytest.raises(error):
        generate_embeddings(texts)

    mock_urlopen.assert_not_called()


@pytest.mark.parametrize(
    ("query", "error"),
    [
        ("", ValueError),
        ("   ", ValueError),
        (123, TypeError),
    ],
)
def test_invalid_query(monkeypatch, query, error):
    mock_generate = Mock()

    monkeypatch.setattr(
        embedding_client,
        "generate_embeddings",
        mock_generate,
    )

    with pytest.raises(error):
        embed_query(query)

    mock_generate.assert_not_called()


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (
            HTTPError(
                url="http://127.0.0.1:11434/api/embed",
                code=500,
                msg="Internal Server Error",
                hdrs=None,
                fp=None,
            ),
            "Ollama returned HTTP error 500",
        ),
        (
            TimeoutError("Timeout"),
            "Embedding generation timed out",
        ),
        (
            URLError("Connection refused"),
            "Unable to connect to the Ollama server",
        ),
    ],
)
def test_embedding_service_errors(monkeypatch, error, message):
    monkeypatch.setattr(
        embedding_client,
        "urlopen",
        Mock(side_effect=error),
    )

    with pytest.raises(EmbeddingError, match=message):
        generate_embeddings(["Invoice"])


@pytest.mark.parametrize(
    "content",
    [
        b"Invalid JSON",
        b"\xff",
    ],
)
def test_invalid_embedding_json(monkeypatch, content):
    monkeypatch.setattr(
        embedding_client,
        "urlopen",
        Mock(return_value=BytesIO(content)),
    )

    with pytest.raises(
        EmbeddingError,
        match="Ollama returned invalid JSON",
    ):
        generate_embeddings(["Invoice"])


@pytest.mark.parametrize(
    "data",
    [
        [],
        None,
        {},
        {"embeddings": [[1.0], [2.0]]},
    ],
)
def test_invalid_embedding_response(monkeypatch, data):
    mock_response(monkeypatch, data)

    with pytest.raises(EmbeddingError):
        generate_embeddings(["Invoice"])


@pytest.mark.parametrize(
    "vector",
    [
        None,
        [],
        ["Invalid"],
        [True],
        [float("nan")],
        [float("inf")],
        [0, 0],
        [10**400],
        [1.7e308, 1.7e308],
    ],
)
def test_invalid_embedding_vector(monkeypatch, vector):
    mock_response(
        monkeypatch,
        {"embeddings": [vector]},
    )

    with pytest.raises(EmbeddingError):
        generate_embeddings(["Invoice"])


def test_inconsistent_embedding_dimensions(monkeypatch):
    mock_response(
        monkeypatch,
        {
            "embeddings": [
                [0.6, 0.8],
                [0.1, 0.2, 0.3],
            ]
        },
    )

    with pytest.raises(
        EmbeddingError,
        match="Embedding vector dimensions are inconsistent",
    ):
        generate_embeddings(["Invoice", "Contract"])