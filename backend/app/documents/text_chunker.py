from dataclasses import dataclass

from backend.app.documents.pdf_extractor import PDFDocument

DEFAULT_CHUNK_SIZE = 800
DEFAULT_CHUNK_OVERLAP = 120


@dataclass(frozen=True)
class TextChunk:
    filename: str
    page_number: int
    chunk_index: int
    start_offset: int
    end_offset: int
    text: str


def chunk_document(
    document: PDFDocument,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> tuple[TextChunk, ...]:
    """Split document text into overlapping, page-aware chunks."""

    if chunk_size <= 0:
        raise ValueError("Chunk size must be greater than zero.")

    if overlap < 0:
        raise ValueError("Chunk overlap cannot be negative.")

    if overlap >= chunk_size:
        raise ValueError("Chunk overlap must be smaller than chunk size.")

    chunks: list[TextChunk] = []

    for page in document.pages:
        if not page.text.strip():
            continue

        start = 0

        while start < len(page.text):
            end = min(start + chunk_size, len(page.text))
            text = page.text[start:end]

            if text.strip():
                chunks.append(
                    TextChunk(
                        filename=document.filename,
                        page_number=page.page_number,
                        chunk_index=len(chunks) + 1,
                        start_offset=start,
                        end_offset=end,
                        text=text,
                    )
                )

            if end == len(page.text):
                break

            start = end - overlap

    return tuple(chunks)
