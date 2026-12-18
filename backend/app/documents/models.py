from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class DocumentPage:
    page_number: int
    text: str
    extraction_method: Literal["text", "ocr", "empty"] = "text"


@dataclass(frozen=True)
class Document:
    filename: str
    title: str | None
    author: str | None
    pages: tuple[DocumentPage, ...]
    source_format: str = "pdf"

    @property
    def page_count(self) -> int:
        return len(self.pages)
