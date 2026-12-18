from dataclasses import dataclass
from math import hypot, isfinite

from backend.app.documents.text_chunker import TextChunk


@dataclass(frozen=True)
class VectorEntry:
    document_id: str
    chunk: TextChunk
    embedding: tuple[float, ...]


@dataclass(frozen=True)
class SearchResult:
    document_id: str
    chunk: TextChunk
    score: float


def normalize_vector(
    vector: tuple[float, ...],
) -> tuple[float, ...]:
    """Normalize a numerical vector to unit length."""

    if not vector:
        raise ValueError("The vector cannot be empty.")

    if any(
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        for value in vector
    ):
        raise TypeError("The vector must contain numerical values.")

    try:
        values = tuple(float(value) for value in vector)
    except OverflowError as exc:
        raise ValueError(
            "The vector contains an invalid numerical value."
        ) from exc

    if not all(isfinite(value) for value in values):
        raise ValueError("The vector contains non-finite values.")

    norm = hypot(*values)

    if not isfinite(norm) or norm == 0:
        raise ValueError("The vector has an invalid norm.")

    return tuple(value / norm for value in values)


def dot_product(
    a: tuple[float, ...],
    b: tuple[float, ...],
) -> float:
    """Calculate the dot product of two vectors."""

    if len(a) != len(b):
        raise ValueError("Vector dimensions must match.")

    return sum(
        x * y
        for x, y in zip(a, b, strict=True)
    )


def cosine_similarity(
    a: tuple[float, ...],
    b: tuple[float, ...],
) -> float:
    """Calculate cosine similarity between two vectors."""

    score = dot_product(
        normalize_vector(a),
        normalize_vector(b),
    )

    return max(-1.0, min(1.0, score))


class InMemoryVectorStore:
    """Store and search document embeddings in memory."""

    def __init__(
        self,
        entries: list[VectorEntry] | tuple[VectorEntry, ...],
        embedding_model: str,
    ) -> None:
        if not entries:
            raise ValueError("The vector store cannot be empty.")

        if not embedding_model.strip():
            raise ValueError("An embedding model is required.")

        self.embedding_model = embedding_model
        self._entries = tuple(entries)

        self.dimension = len(self._entries[0].embedding)

        identifiers = set()

        for entry in self._entries:
            if not entry.document_id.strip():
                raise ValueError(
                    "A document identifier is required."
                )

            if len(entry.embedding) != self.dimension:
                raise ValueError(
                    "Embedding dimensions are inconsistent."
                )

            identifier = (
                entry.document_id,
                entry.chunk.chunk_index,
            )

            if identifier in identifiers:
                raise ValueError(
                    "Duplicate document chunk detected."
                )

            identifiers.add(identifier)

        self._normalized_vectors = tuple(
            normalize_vector(entry.embedding)
            for entry in self._entries
        )

    @property
    def entries(self) -> tuple[VectorEntry, ...]:
        """Return the indexed entries."""
        return self._entries

    @property
    def size(self) -> int:
        """Return the number of indexed chunks."""

        return len(self._entries)

    def search(
        self,
        query_embedding: tuple[float, ...],
        *,
        embedding_model: str,
        top_k: int = 3,
        min_score: float | None = None,
        document_ids: frozenset[str] | None = None,
    ) -> tuple[SearchResult, ...]:
        """Retrieve the most similar document chunks."""

        if embedding_model != self.embedding_model:
            raise ValueError(
                "The query embedding model does not match the index."
            )

        if len(query_embedding) != self.dimension:
            raise ValueError(
                "The query embedding dimension does not match the index."
            )

        if top_k <= 0:
            raise ValueError("Top K must be greater than zero.")

        if min_score is not None and not -1 <= min_score <= 1:
            raise ValueError(
                "Minimum similarity must be between -1 and 1."
            )

        normalized_query = normalize_vector(query_embedding)

        results = []

        for entry, vector in zip(
            self._entries,
            self._normalized_vectors,
            strict=True,
        ):
            if document_ids is not None and entry.document_id not in document_ids:
                continue

            score = dot_product(normalized_query, vector)
            score = max(-1.0, min(1.0, score))

            if min_score is not None and score < min_score:
                continue

            results.append(
                SearchResult(
                    document_id=entry.document_id,
                    chunk=entry.chunk,
                    score=score,
                )
            )

        results.sort(
            key=lambda result: result.score,
            reverse=True,
        )

        return tuple(results[:top_k])