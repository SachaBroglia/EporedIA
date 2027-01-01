"""Questions over explicitly selected, authorized archive versions."""

import json
from dataclasses import dataclass
from io import BytesIO
from uuid import UUID

from fastapi import HTTPException, UploadFile

from backend.app.archive.download import verified_bytes, version_decision
from backend.app.archive.index_cache import IndexKey, embedding_identity
from backend.app.archive.ingress import UploadInputError, unique_object

MAX_ASK_BODY = 16384
MAX_REPLY = 256 * 1024


@dataclass(frozen=True, slots=True)
class ArchiveQuestion:
    question: str
    language: str
    versions: tuple[tuple[UUID, UUID], ...]


def _identifier(value):
    if not isinstance(value, str) or str(UUID(value)) != value:
        raise ValueError
    return UUID(value)


def parse_question(raw: bytes | bytearray) -> ArchiveQuestion:
    try:
        body = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
        if not isinstance(body, dict) or set(body) != {
            "question",
            "language",
            "documents",
        }:
            raise ValueError
        question, language, documents = (
            body["question"],
            body["language"],
            body["documents"],
        )
        if (
            not isinstance(question, str)
            or not question.strip()
            or len(question) > 2000
            or "\x00" in question
            or language not in ("it", "en")
            or not isinstance(documents, list)
            or not 1 <= len(documents) <= 2
        ):
            raise ValueError
        question.encode("utf-8")
        pairs = []
        for item in documents:
            if not isinstance(item, dict) or set(item) != {"document_id", "version_id"}:
                raise ValueError
            document = _identifier(item["document_id"])
            version = _identifier(item["version_id"])
            if any(d == document or v == version for d, v in pairs):
                raise ValueError
            pairs.append((document, version))
        return ArchiveQuestion(question.strip(), language, tuple(pairs))
    except (ValueError, TypeError, RecursionError):
        raise UploadInputError(400) from None


def _extract(files):
    """Extract verified file bytes and preserve page evidence separately."""
    from backend.app.documents.router import load_uploaded_document
    from backend.app.rag.document_indexer import create_document_source

    sources = []
    pages = {}
    for filename, data in files:
        with BytesIO(data) as stream:
            doc, content = load_uploaded_document(
                UploadFile(file=stream, filename=filename), remaining_bytes=len(data)
            )
        pages[filename] = {
            page.page_number: " ".join(page.text.split()) for page in doc.pages
        }
        sources.append(create_document_source(doc, content))
    return sources, pages


def _index(files):
    from backend.app.rag.document_indexer import build_document_index

    sources, pages = _extract(files)
    return build_document_index(sources), pages


def _generate(index, question):
    from backend.app.rag.answer_generator import generate_rag_answer

    return generate_rag_answer(index, question.question, language=question.language)


def _project(result, question, decisions, pages):
    aliases = {decision.filename: decision for decision in decisions}
    if type(result.insufficient_information) is not bool:
        raise RuntimeError
    citations = []
    if result.insufficient_information:
        answer = (
            "Non ho trovato informazioni sufficienti nei documenti selezionati."
            if question.language == "it"
            else "I could not find enough information in the selected documents."
        )
    else:
        answer = result.answer
        if not isinstance(answer, str) or not answer.strip() or len(answer) > 16000:
            raise RuntimeError
        for item in result.citations:
            decision = aliases.get(item.filename)
            if (
                decision is None
                or len(citations) >= 20
                or type(item.page_number) is not int
                or item.page_number < 1
                or item.page_number not in pages[item.filename]
                or not isinstance(item.text, str)
                or not item.text.strip()
                or len(item.text) > 8000
                or " ".join(item.text.split())
                not in pages[item.filename][item.page_number]
                or not isinstance(item.source_id, str)
                or not 1 <= len(item.source_id) <= 128
            ):
                raise RuntimeError
            citations.append(
                {
                    "document_id": str(decision.document),
                    "version_id": str(decision.version),
                    "source_id": item.source_id,
                    "page_number": item.page_number,
                    "text": item.text,
                }
            )
        if not citations:
            raise RuntimeError
    return {
        "company_id": str(decisions[0].company),
        "documents": [
            {"document_id": str(d.document), "version_id": str(d.version)}
            for d in decisions
        ],
        "answer": answer,
        "citations": citations,
        "language": question.language,
        "insufficient_information": result.insufficient_information,
    }


def ask_archive(engine, store, token, context, site, question, *, cache=None):
    """No database connection spans storage, extraction, indexing or model work."""

    def authorize_all():
        decisions = tuple(
            version_decision(engine, token, context, site, doc, ver, for_question=True)
            for doc, ver in question.versions
        )
        if len({(d.user, d.company, d.revision) for d in decisions}) != 1:
            raise PermissionError
        return decisions

    initial = authorize_all()

    def recheck():
        if authorize_all() != initial:
            raise PermissionError

    # Resolve the full selection before accessing any object.
    files = []
    for decision in initial:
        if files:
            recheck()
        files.append((decision.filename, verified_bytes(store, decision)))
    recheck()
    identity = embedding_identity() if cache is not None else None
    key = IndexKey(context, site, initial, identity) if identity is not None else None
    cached = None

    def check_model():
        if key is not None and embedding_identity() != identity:
            cache.clear()
            raise RuntimeError("Embedding identity changed or is unavailable.")

    try:
        if key is not None:
            cached = cache.get(key)
        index, pages = cached if cached is not None else _index(files)
    except HTTPException as exc:
        raise UploadInputError(
            exc.status_code if exc.status_code in (413, 415, 422) else 503
        ) from None
    except ValueError:
        raise UploadInputError(422) from None
    finally:
        files.clear()
    check_model()
    recheck()
    result = _generate(index, question)
    reply = _project(result, question, initial, pages)
    check_model()
    recheck()
    if key is not None and cached is None:
        cache.put(key, index, pages)
    return reply
