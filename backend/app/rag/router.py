from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from backend.app.documents.router import load_uploaded_document
from backend.app.rag.answer_generator import (
    MAX_QUESTION_LENGTH,
    generate_rag_answer,
)
from backend.app.rag.document_indexer import (
    MAX_INDEX_DOCUMENTS,
    build_document_index,
    create_document_source,
)

MAX_RAG_UPLOAD_SIZE = 25 * 1024 * 1024

router = APIRouter(
    prefix="/rag",
    tags=["Document Intelligence"],
)


class RagCitationResponse(BaseModel):
    source_id: str
    document_id: str
    filename: str
    page_number: int
    chunk_index: int
    score: float
    text: str


class RagAskResponse(BaseModel):
    answer: str
    citations: list[RagCitationResponse]
    insufficient_information: bool
    language: Literal["it", "en"]


@router.post("/ask", response_model=RagAskResponse)
def ask_documents(
    files: Annotated[
        list[UploadFile],
        File(description="PDF, JPEG or PNG documents"),
    ],
    question: Annotated[
        str,
        Form(
            min_length=1,
            max_length=MAX_QUESTION_LENGTH,
        ),
    ],
    language: Annotated[
        Literal["it", "en"],
        Form(),
    ] = "it",
) -> RagAskResponse:
    """Answer a question using only the uploaded documents."""

    if not question.strip():
        raise HTTPException(
            status_code=422,
            detail="The question cannot be empty.",
        )

    if not files:
        raise HTTPException(
            status_code=422,
            detail="At least one document is required.",
        )

    if len(files) > MAX_INDEX_DOCUMENTS:
        raise HTTPException(
            status_code=413,
            detail="Too many documents were uploaded.",
        )

    sources = []
    total_bytes = 0

    for file in files:
        document, content = load_uploaded_document(
            file,
            remaining_bytes=MAX_RAG_UPLOAD_SIZE - total_bytes,
        )

        total_bytes += len(content)

        sources.append(create_document_source(document, content))

    try:
        index = build_document_index(sources)

        result = generate_rag_answer(
            index,
            question,
            language=language,
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc

    except RuntimeError as exc:
        raise HTTPException(
            status_code=502,
            detail="Document intelligence processing failed.",
        ) from exc

    return RagAskResponse(
        answer=result.answer,
        citations=[
            RagCitationResponse.model_validate(
                citation,
                from_attributes=True,
            )
            for citation in result.citations
        ],
        insufficient_information=result.insufficient_information,
        language=language,
    )
