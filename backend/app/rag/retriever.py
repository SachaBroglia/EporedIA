import re

from backend.app.ai.embedding_client import (
    EMBEDDING_MODEL,
    embed_query,
)
from backend.app.rag.vector_store import (
    InMemoryVectorStore,
    SearchResult,
)

IDENTIFIER_PATTERN = re.compile(
    r"(?<![\w/-])[A-Za-z0-9]+(?:[-/][A-Za-z0-9]+)+(?![\w/-])"
)


def extract_identifiers(text: str) -> frozenset[str]:
    """Extract structured alphanumeric document identifiers."""

    return frozenset(
        match.upper()
        for match in IDENTIFIER_PATTERN.findall(text)
        if any(character.isalpha() for character in match)
        and any(character.isdigit() for character in match)
    )


def find_matching_documents(
    store: InMemoryVectorStore,
    identifiers: frozenset[str],
) -> frozenset[str]:
    """Find documents containing the requested identifiers."""

    matches: dict[str, set[str]] = {
        identifier: set() for identifier in identifiers
    }

    for entry in store.entries:
        available = extract_identifiers(entry.chunk.text)

        for identifier in identifiers & available:
            matches[identifier].add(entry.document_id)

    if any(not document_ids for document_ids in matches.values()):
        return frozenset()

    return frozenset().union(*matches.values())


def find_matching_pages(
    store: InMemoryVectorStore,
    document_ids: frozenset[str],
    identifiers: frozenset[str],
) -> frozenset[tuple[str, int]]:
    """Restrict pages in documents containing other identifiers."""

    all_pages: set[tuple[str, int]] = set()
    matching_pages: set[tuple[str, int]] = set()
    ambiguous_documents: set[str] = set()

    for entry in store.entries:
        if entry.document_id not in document_ids:
            continue

        page = (entry.document_id, entry.chunk.page_number)

        all_pages.add(page)

        available = extract_identifiers(entry.chunk.text)

        if available & identifiers:
            matching_pages.add(page)

        if available - identifiers:
            ambiguous_documents.add(entry.document_id)

    return frozenset(
        page
        for page in all_pages
        if page[0] not in ambiguous_documents
        or page in matching_pages
    )


def retrieve(
    store: InMemoryVectorStore,
    question: str,
    top_k: int = 3,
    min_score: float | None = None,
) -> tuple[SearchResult, ...]:
    """Retrieve relevant chunks using semantic and exact matching."""

    if not isinstance(question, str):
        raise TypeError("The question must be a string.")

    if not question.strip():
        raise ValueError("The question cannot be empty.")

    if top_k <= 0:
        raise ValueError("Top K must be greater than zero.")

    if min_score is not None and not -1 <= min_score <= 1:
        raise ValueError(
            "Minimum similarity must be between -1 and 1."
        )

    if store.embedding_model != EMBEDDING_MODEL:
        raise ValueError(
            "The embedding model does not match the index."
        )

    identifiers = extract_identifiers(question)

    document_ids = None
    allowed_pages = None
    search_limit = top_k

    if identifiers:
        document_ids = find_matching_documents(
            store,
            identifiers,
        )

        if not document_ids:
            return ()

        allowed_pages = find_matching_pages(
            store,
            document_ids,
            identifiers,
        )

        search_limit = store.size

    results = store.search(
        embed_query(question),
        embedding_model=EMBEDDING_MODEL,
        top_k=search_limit,
        min_score=min_score,
        document_ids=document_ids,
    )

    if allowed_pages is None:
        return results

    return tuple(
        result
        for result in results
        if (result.document_id, result.chunk.page_number)
        in allowed_pages
    )[:top_k]