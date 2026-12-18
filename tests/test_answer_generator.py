import json
from unittest.mock import Mock, patch

import pytest

from backend.app.documents.text_chunker import TextChunk
from backend.app.rag.answer_generator import (
    MAX_QUESTION_LENGTH,
    RAG_MAX_TOKENS,
    RagAnswerError,
    generate_rag_answer,
)
from backend.app.rag.vector_store import (
    InMemoryVectorStore,
    SearchResult,
)


@pytest.fixture
def store():
    return Mock(spec=InMemoryVectorStore)


@pytest.fixture
def source():
    text = "Invoice INV-2026-002. Total amount: EUR 1,800.00."

    return SearchResult(
        document_id="invoice-document",
        chunk=TextChunk(
            filename="invoice.pdf",
            page_number=2,
            chunk_index=1,
            start_offset=0,
            end_offset=len(text),
            text=text,
        ),
        score=0.85,
    )


def model_response(
    answer="The total amount is EUR 1,800.00.",
    citations=("S1",),
    insufficient=False,
):
    return json.dumps(
        {
            "answer": answer,
            "citations": list(citations),
            "insufficient_information": insufficient,
        }
    )


@pytest.mark.parametrize(
    ("language", "language_name"),
    [
        ("it", "Italian"),
        ("en", "English"),
    ],
)
def test_generate_answer_with_citations(store, source, language, language_name):
    with (
        patch(
            "backend.app.rag.answer_generator.retrieve",
            return_value=(source,),
        ),
        patch(
            "backend.app.rag.answer_generator.generate_response",
            return_value=model_response(),
        ) as mock_generate,
    ):
        result = generate_rag_answer(
            store,
            "Invoice total?",
            language=language,
        )

    assert result.answer == "The total amount is EUR 1,800.00."
    assert result.language == language
    assert result.insufficient_information is False
    assert len(result.citations) == 1

    citation = result.citations[0]

    assert citation.source_id == "S1"
    assert citation.document_id == source.document_id
    assert citation.filename == "invoice.pdf"
    assert citation.page_number == 2
    assert citation.score == 0.85
    assert citation.text == source.chunk.text

    options = mock_generate.call_args.kwargs

    assert options["max_tokens"] == RAG_MAX_TOKENS
    assert language_name in options["system_prompt"]
    assert options["response_schema"]["type"] == "object"


@pytest.mark.parametrize("language", ["it", "en"])
def test_no_sources_skips_generation(store, language):
    with (
        patch(
            "backend.app.rag.answer_generator.retrieve",
            return_value=(),
        ),
        patch("backend.app.rag.answer_generator.generate_response") as mock_generate,
    ):
        result = generate_rag_answer(
            store,
            "Unknown invoice?",
            language=language,
        )

    assert result.insufficient_information is True
    assert result.citations == ()
    assert result.answer
    assert result.language == language

    mock_generate.assert_not_called()


def test_model_reports_insufficient_information(store, source):
    with (
        patch(
            "backend.app.rag.answer_generator.retrieve",
            return_value=(source,),
        ),
        patch(
            "backend.app.rag.answer_generator.generate_response",
            return_value=model_response(
                answer="",
                citations=(),
                insufficient=True,
            ),
        ),
    ):
        result = generate_rag_answer(
            store,
            "Unknown information?",
        )

    assert result.insufficient_information is True
    assert result.citations == ()


def test_duplicate_citations_are_removed(store, source):
    with (
        patch(
            "backend.app.rag.answer_generator.retrieve",
            return_value=(source,),
        ),
        patch(
            "backend.app.rag.answer_generator.generate_response",
            return_value=model_response(
                citations=("S1", "S1"),
            ),
        ),
    ):
        result = generate_rag_answer(store, "Invoice total?")

    assert len(result.citations) == 1


@pytest.mark.parametrize(
    ("response", "message"),
    [
        ("Not JSON", "invalid structured answer"),
        ("{}", "invalid structured answer"),
        (
            model_response(citations=("S99",)),
            "unknown source identifier",
        ),
        (
            model_response(citations=()),
            "empty or missing citations",
        ),
        (
            model_response(answer=""),
            "empty or missing citations",
        ),
        (
            (
                '{"answer": 123, "citations": ["S1"], '
                '"insufficient_information": false}'
            ),
            "invalid structured answer",
        ),
    ],
)
def test_invalid_model_responses(store, source, response, message):
    with (
        patch(
            "backend.app.rag.answer_generator.retrieve",
            return_value=(source,),
        ),
        patch(
            "backend.app.rag.answer_generator.generate_response",
            return_value=response,
        ),
        pytest.raises(RagAnswerError, match=message),
    ):
        generate_rag_answer(store, "Invoice total?")


@pytest.mark.parametrize(
    ("question", "language", "error", "message"),
    [
        (None, "it", TypeError, "must be a string"),
        (" ", "it", ValueError, "cannot be empty"),
        (
            "a" * (MAX_QUESTION_LENGTH + 1),
            "it",
            ValueError,
            "too long",
        ),
        ("Invoice total?", "de", ValueError, "Unsupported language"),
    ],
)
def test_invalid_question_or_language(store, question, language, error, message):
    with (
        patch("backend.app.rag.answer_generator.retrieve") as mock_retrieve,
        pytest.raises(error, match=message),
    ):
        generate_rag_answer(
            store,
            question,
            language=language,
        )

    mock_retrieve.assert_not_called()


def test_generation_error_propagates(store, source):
    with (
        patch(
            "backend.app.rag.answer_generator.retrieve",
            return_value=(source,),
        ),
        patch(
            "backend.app.rag.answer_generator.generate_response",
            side_effect=RuntimeError("Ollama response timed out."),
        ),
        pytest.raises(RuntimeError, match="timed out"),
    ):
        generate_rag_answer(store, "Invoice total?")
