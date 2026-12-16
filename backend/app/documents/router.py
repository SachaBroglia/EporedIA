from typing import Annotated

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel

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


class PDFPageResponse(BaseModel):
    page_number: int
    text: str


class TextChunkResponse(BaseModel):
    filename: str
    page_number: int
    chunk_index: int
    start_offset: int
    end_offset: int
    text: str


class PDFUploadResponse(BaseModel):
    filename: str
    title: str | None
    author: str | None
    page_count: int
    chunk_count: int
    pages: list[PDFPageResponse]
    chunks: list[TextChunkResponse]


@router.post("/upload", response_model=PDFUploadResponse)
def upload_document(
    file: Annotated[UploadFile, File(description="PDF document")],
) -> PDFUploadResponse:
    """Upload, extract and chunk a PDF document."""

    filename = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1]

    if not filename.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=415,
            detail="Only PDF documents are supported.",
        )

    content = file.file.read(MAX_PDF_SIZE + 1)

    if len(content) > MAX_PDF_SIZE:
        raise HTTPException(
            status_code=413,
            detail="The PDF exceeds the maximum file size.",
        )

    try:
        document = extract_pdf(content, filename)
    except PDFExtractionError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc

    chunks = chunk_document(document)

    return PDFUploadResponse(
        filename=document.filename,
        title=document.title,
        author=document.author,
        page_count=document.page_count,
        chunk_count=len(chunks),
        pages=[
            PDFPageResponse.model_validate(page, from_attributes=True)
            for page in document.pages
        ],
        chunks=[
            TextChunkResponse.model_validate(chunk, from_attributes=True)
            for chunk in chunks
        ],
    )
