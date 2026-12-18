from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from backend.app.ai.ollama_client import generate_response
from backend.app.documents.router import router as documents_router
from backend.app.rag.router import router as rag_router
from backend.app.schemas import GenerationRequest, GenerationResponse

app = FastAPI(
    title="EporedIA API",
    description="AI-powered platform for business operations and document intelligence.",
    version="0.1.0",
)

app.include_router(documents_router)
app.include_router(rag_router)


class HealthResponse(BaseModel):
    """Schema for the health check response."""

    status: str
    service: str
    version: str


@app.get("/health", response_model=HealthResponse)
def health_check() -> HealthResponse:
    """Return the application health status."""

    return HealthResponse(
        status="ok",
        service="EporedIA",
        version=app.version,
    )


@app.post("/generate", response_model=GenerationResponse)
def generate(request: GenerationRequest) -> GenerationResponse:
    """Generate an AI response in the selected language."""

    language = "Italian" if request.language == "it" else "English"

    prompt = f"Answer exclusively in {language}.\n\n" f"{request.prompt}"

    try:
        answer = generate_response(prompt)
    except RuntimeError as exc:
        raise HTTPException(
            status_code=502,
            detail="AI generation failed.",
        ) from exc

    return GenerationResponse(answer=answer)
