from dataclasses import dataclass
from hashlib import sha256

from backend.app.ai.embedding_client import (
    EMBEDDING_MODEL,
    MAX_EMBEDDING_BATCH_SIZE,
    generate_embeddings,
)
from backend.app.documents.models import Document
from backend.app.documents.text_chunker import (
    TextChunk,
    chunk_document,
)
from backend.app.rag.vector_store import (
    InMemoryVectorStore,
    VectorEntry,
)

MAX_INDEX_DOCUMENTS = 10
MAX_INDEX_CHUNKS = 64


@dataclass(frozen=True)
class DocumentSource:
    document_id: str
    document: Document


def create_document_source(
    document: Document,
    content: bytes,
) -> DocumentSource:
    """Create an identifier based on the original document content."""

    return DocumentSource(
        document_id=sha256(content).hexdigest(),
        document=document,
    )


def build_document_index(
    sources: list[DocumentSource] | tuple[DocumentSource, ...],
) -> InMemoryVectorStore:
    """Chunk and index documents using batch embedding generation."""

    if not sources:
        raise ValueError("At least one document is required.")

    if len(sources) > MAX_INDEX_DOCUMENTS:
        raise ValueError(
            "The maximum number of indexed documents was exceeded."
        )

    identifiers = [source.document_id for source in sources]

    if len(set(identifiers)) != len(identifiers):
        raise ValueError("Duplicate documents are not supported.")

    indexed_chunks: list[tuple[str, TextChunk]] = []

    for source in sources:
        if not source.document_id.strip():
            raise ValueError(
                "A document identifier is required."
            )

        chunks = chunk_document(source.document)

        if not chunks:
            raise ValueError(
                "A document contains no indexable text."
            )

        indexed_chunks.extend(
            (source.document_id, chunk)
            for chunk in chunks
        )

        if len(indexed_chunks) > MAX_INDEX_CHUNKS:
            raise ValueError(
                "The maximum number of indexed chunks was exceeded."
            )

    entries = []

    for start in range(
        0,
        len(indexed_chunks),
        MAX_EMBEDDING_BATCH_SIZE,
    ):
        batch = indexed_chunks[
            start : start + MAX_EMBEDDING_BATCH_SIZE
        ]

        embeddings = generate_embeddings(
            [chunk.text for _, chunk in batch]
        )

        entries.extend(
            VectorEntry(
                document_id=document_id,
                chunk=chunk,
                embedding=embedding,
            )
            for (document_id, chunk), embedding in zip(
                batch,
                embeddings,
                strict=True,
            )
        )

    return InMemoryVectorStore(
        entries,
        embedding_model=EMBEDDING_MODEL,
    )