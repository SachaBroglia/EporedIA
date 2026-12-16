import pytest

from backend.app.documents.pdf_extractor import PDFDocument, PDFPage
from backend.app.documents.text_chunker import (
    DEFAULT_CHUNK_OVERLAP,
    DEFAULT_CHUNK_SIZE,
    chunk_document,
)


def make_document(*pages: str) -> PDFDocument:
    """Create a synthetic document for chunking tests."""

    return PDFDocument(
        filename="test_document.pdf",
        title="Test Document",
        author="EporedIA",
        pages=tuple(
            PDFPage(page_number=index, text=text)
            for index, text in enumerate(pages, start=1)
        ),
    )


def test_short_document():
    document = make_document("Business document.")

    chunks = chunk_document(document)

    assert len(chunks) == 1
    assert chunks[0].text == "Business document."
    assert chunks[0].filename == "test_document.pdf"
    assert chunks[0].page_number == 1
    assert chunks[0].chunk_index == 1
    assert chunks[0].start_offset == 0
    assert chunks[0].end_offset == len("Business document.")


def test_chunk_size():
    document = make_document("A" * 2500)

    chunks = chunk_document(document)

    assert len(chunks) > 1
    assert all(len(chunk.text) <= DEFAULT_CHUNK_SIZE for chunk in chunks)


def test_chunk_overlap():
    document = make_document("ABCDEFGHIJKLMNOPQRSTUVWXYZ")

    chunks = chunk_document(document, chunk_size=10, overlap=3)

    assert chunks[0].text == "ABCDEFGHIJ"
    assert chunks[1].text == "HIJKLMNOPQ"
    assert chunks[0].text[-3:] == chunks[1].text[:3]


def test_default_overlap():
    document = make_document("A" * 2000)

    chunks = chunk_document(document)

    assert chunks[0].end_offset - chunks[1].start_offset == (DEFAULT_CHUNK_OVERLAP)


def test_page_references():
    document = make_document("A" * 30, "B" * 30)

    chunks = chunk_document(document, chunk_size=20, overlap=5)

    assert len(chunks) == 4
    assert [chunk.page_number for chunk in chunks] == [1, 1, 2, 2]


def test_chunk_index_sequence():
    document = make_document("A" * 30, "B" * 30)

    chunks = chunk_document(document, chunk_size=20, overlap=5)

    assert [chunk.chunk_index for chunk in chunks] == [1, 2, 3, 4]


def test_empty_pages_are_skipped():
    document = make_document("First page", "", "Third page")

    chunks = chunk_document(document)

    assert len(chunks) == 2
    assert [chunk.page_number for chunk in chunks] == [1, 3]


def test_whitespace_only_pages():
    document = make_document("   \n\t  ")

    assert chunk_document(document) == ()


def test_empty_document():
    document = make_document()

    assert chunk_document(document) == ()


def test_chunk_offsets():
    text = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    document = make_document(text)

    chunks = chunk_document(document, chunk_size=10, overlap=3)

    for chunk in chunks:
        assert chunk.text == text[chunk.start_offset : chunk.end_offset]


def test_without_overlap():
    document = make_document("ABCDEFGHIJ")

    chunks = chunk_document(document, chunk_size=5, overlap=0)

    assert len(chunks) == 2
    assert chunks[0].text == "ABCDE"
    assert chunks[1].text == "FGHIJ"


def test_exact_chunk_size():
    document = make_document("ABCDEFGHIJ")

    chunks = chunk_document(document, chunk_size=10, overlap=2)

    assert len(chunks) == 1
    assert chunks[0].text == "ABCDEFGHIJ"


@pytest.mark.parametrize(
    ("chunk_size", "overlap"),
    [
        (0, 0),
        (-1, 0),
        (10, -1),
        (10, 10),
        (10, 11),
    ],
)
def test_invalid_parameters(chunk_size, overlap):
    document = make_document("Business document.")

    with pytest.raises(ValueError):
        chunk_document(
            document,
            chunk_size=chunk_size,
            overlap=overlap,
        )
