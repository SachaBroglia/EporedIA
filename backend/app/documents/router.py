from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel

from backend.app.documents.models import Document
from backend.app.documents.ocr_extractor import (
    MAX_IMAGE_SIZE,
    OCRExtractionError,
    OCRServiceError,
    extract_image_document,
)
from backend.app.documents.pdf_extractor import (
    MAX_PDF_SIZE,
    PDFExtractionError,
    extract_pdf,
)
from backend.app.documents.text_chunker import chunk_document

router = APIRouter(
    prefix="/documents",
    tags=["Documents"],
)

IMAGE_EXTENSIONS = {
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".png": "PNG",
}


class DocumentPageResponse(BaseModel):
    page_number: int
    text: str
    extraction_method: Literal["text", "ocr", "empty"]


class TextChunkResponse(BaseModel):
    filename: str
    page_number: int
    chunk_index: int
    start_offset: int
    end_offset: int
    text: str


class DocumentUploadResponse(BaseModel):
    filename: str
    source_format: str
    title: str | None
    author: str | None
    page_count: int
    chunk_count: int
    pages: list[DocumentPageResponse]
    chunks: list[TextChunkResponse]


def load_uploaded_document(
    file: UploadFile,
    *,
    remaining_bytes: int | None = None,
) -> tuple[Document, bytes]:
    """Validate, read and extract an uploaded document."""

    filename = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1]

    extension = Path(filename).suffix.lower()

    if extension != ".pdf" and extension not in IMAGE_EXTENSIONS:
        raise HTTPException(
            status_code=415,
            detail="Only PDF, JPEG and PNG documents are supported.",
        )

    is_pdf = extension == ".pdf"

    size_limit = MAX_PDF_SIZE if is_pdf else MAX_IMAGE_SIZE

    read_limit = (
        size_limit if remaining_bytes is None else min(size_limit, remaining_bytes)
    )

    content = file.file.read(read_limit + 1)

    if len(content) > size_limit:
        document_type = "PDF" if is_pdf else "image"

        raise HTTPException(
            status_code=413,
            detail=f"The {document_type} exceeds the maximum file size.",
        )

    if len(content) > read_limit:
        raise HTTPException(
            status_code=413,
            detail="The total upload size exceeds the allowed limit.",
        )

    try:
        if is_pdf:
            document = extract_pdf(content, filename)
        else:
            document = extract_image_document(
                content,
                filename,
                expected_format=IMAGE_EXTENSIONS[extension],
            )

    except (PDFExtractionError, OCRExtractionError) as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc

    except OCRServiceError as exc:
        raise HTTPException(
            status_code=503,
            detail="The OCR service failed or is unavailable.",
        ) from exc

    return document, content


@router.post("/upload", response_model=DocumentUploadResponse)
def upload_document(
    file: Annotated[
        UploadFile,
        File(description="PDF, JPEG or PNG document"),
    ],
) -> DocumentUploadResponse:
    """Upload, extract and chunk a supported document."""

    document, _ = load_uploaded_document(file)

    chunks = chunk_document(document)

    return DocumentUploadResponse(
        filename=document.filename,
        source_format=document.source_format,
        title=document.title,
        author=document.author,
        page_count=document.page_count,
        chunk_count=len(chunks),
        pages=[
            DocumentPageResponse.model_validate(
                page,
                from_attributes=True,
            )
            for page in document.pages
        ],
        chunks=[
            TextChunkResponse.model_validate(
                chunk,
                from_attributes=True,
            )
            for chunk in chunks
        ],
    )
