import json
import os
from math import hypot, isfinite
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

OLLAMA_URL = os.getenv(
    "OLLAMA_URL", "http://127.0.0.1:11434"
).rstrip("/")

EMBEDDING_MODEL = os.getenv(
    "OLLAMA_EMBEDDING_MODEL", "qwen3-embedding:0.6b"
)

EMBEDDING_TIMEOUT = int(
    os.getenv("OLLAMA_EMBEDDING_TIMEOUT", "120")
)

MAX_EMBEDDING_BATCH_SIZE = 8
MAX_EMBEDDING_INPUT_LENGTH = 4000

QUERY_INSTRUCTION = (
    "Retrieve relevant business documents "
    "that answer the user question."
)


class EmbeddingError(RuntimeError):
    """Raised when embedding generation fails."""


def validate_vector(vector: object) -> tuple[float, ...]:
    """Validate a numerical embedding vector."""

    if not isinstance(vector, list) or not vector:
        raise EmbeddingError(
            "Ollama returned an invalid embedding vector."
        )

    values = []

    for value in vector:
        if isinstance(value, bool) or not isinstance(
            value, (int, float)
        ):
            raise EmbeddingError(
                "The embedding contains a non-numeric value."
            )

        try:
            number = float(value)
        except OverflowError as exc:
            raise EmbeddingError(
                "The embedding contains an invalid numerical value."
            ) from exc

        if not isfinite(number):
            raise EmbeddingError(
                "The embedding contains a non-finite value."
            )

        values.append(number)

    norm = hypot(*values)

    if not isfinite(norm) or norm == 0:
        raise EmbeddingError(
            "The embedding has an invalid vector norm."
        )

    return tuple(values)


def generate_embeddings(
    texts: list[str] | tuple[str, ...],
) -> tuple[tuple[float, ...], ...]:
    """Generate embeddings for a batch of texts."""

    if not isinstance(texts, (list, tuple)):
        raise TypeError("Texts must be a list or tuple.")

    if not texts:
        raise ValueError("At least one text is required.")

    if len(texts) > MAX_EMBEDDING_BATCH_SIZE:
        raise ValueError(
            "The embedding batch exceeds the maximum size."
        )

    for text in texts:
        if not isinstance(text, str):
            raise TypeError("Embedding inputs must be strings.")

        if not text.strip():
            raise ValueError("Embedding text cannot be empty.")

        if len(text) > MAX_EMBEDDING_INPUT_LENGTH:
            raise ValueError(
                "Embedding text exceeds the maximum length."
            )

    payload = {
        "model": EMBEDDING_MODEL,
        "input": list(texts),
        "truncate": False,
    }

    request = Request(
        url=f"{OLLAMA_URL}/api/embed",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urlopen(
            request,
            timeout=EMBEDDING_TIMEOUT,
        ) as response:
            result = json.load(response)

    except HTTPError as exc:
        raise EmbeddingError(
            f"Ollama returned HTTP error {exc.code}."
        ) from exc

    except TimeoutError as exc:
        raise EmbeddingError(
            "Embedding generation timed out."
        ) from exc

    except URLError as exc:
        raise EmbeddingError(
            "Unable to connect to the Ollama server."
        ) from exc

    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise EmbeddingError(
            "Ollama returned invalid JSON."
        ) from exc

    if not isinstance(result, dict):
        raise EmbeddingError(
            "Ollama returned an invalid embedding response."
        )

    raw_embeddings = result.get("embeddings")

    if (
        not isinstance(raw_embeddings, list)
        or len(raw_embeddings) != len(texts)
    ):
        raise EmbeddingError(
            "Ollama returned an invalid number of embeddings."
        )

    embeddings = tuple(
        validate_vector(vector)
        for vector in raw_embeddings
    )

    dimension = len(embeddings[0])

    if any(len(vector) != dimension for vector in embeddings):
        raise EmbeddingError(
            "Embedding vector dimensions are inconsistent."
        )

    return embeddings


def embed_query(query: str) -> tuple[float, ...]:
    """Generate an embedding for a semantic search query."""

    if not isinstance(query, str):
        raise TypeError("The search query must be a string.")

    if not query.strip():
        raise ValueError("The search query cannot be empty.")

    instructed_query = (
        f"Instruct: {QUERY_INSTRUCTION}\n"
        f"Query: {query.strip()}"
    )

    return generate_embeddings((instructed_query,))[0]