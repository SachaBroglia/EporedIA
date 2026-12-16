from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class GenerationRequest(BaseModel):
    """Schema for AI generation requests."""

    model_config = ConfigDict(str_strip_whitespace=True)

    prompt: str = Field(min_length=1, max_length=2000)
    language: Literal["it", "en"]


class GenerationResponse(BaseModel):
    """Schema for AI generation responses."""

    answer: str
