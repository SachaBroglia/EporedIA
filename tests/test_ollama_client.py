import json
from io import BytesIO
from unittest.mock import patch
from urllib.error import HTTPError, URLError

import pytest

from backend.app.ai.ollama_client import (
    OLLAMA_MODEL,
    OLLAMA_TIMEOUT,
    OLLAMA_URL,
    generate_response,
)


def test_generate_response_success():
    """Verify that the AI client returns the generated text."""

    mock_response = BytesIO(
        b'{"response": "A business invoice is a commercial document."}'
    )

    with patch(
        "backend.app.ai.ollama_client.urlopen",
        return_value=mock_response,
    ) as mock_urlopen:
        result = generate_response("What is a business invoice?")

        assert result == "A business invoice is a commercial document."
        mock_urlopen.assert_called_once()


def test_generate_response_connection_error():
    """Verify that connection errors are handled correctly."""

    with patch(
        "backend.app.ai.ollama_client.urlopen",
        side_effect=URLError("Connection refused"),
    ), pytest.raises(
        RuntimeError,
        match="Unable to connect to the Ollama server",
    ):
        generate_response("Hello")


def test_generate_response_timeout():
    """Verify that request timeouts are handled correctly."""

    with patch(
        "backend.app.ai.ollama_client.urlopen",
        side_effect=TimeoutError("Request timed out"),
    ), pytest.raises(
        RuntimeError,
        match="Ollama response timed out",
    ):
        generate_response("Hello")


def test_generate_response_http_error():
    """Verify that HTTP errors are handled correctly."""

    http_error = HTTPError(
        url="http://127.0.0.1:11434/api/generate",
        code=500,
        msg="Internal Server Error",
        hdrs=None,
        fp=None,
    )

    with patch(
        "backend.app.ai.ollama_client.urlopen",
        side_effect=http_error,
    ), pytest.raises(
        RuntimeError,
        match="Ollama returned HTTP error 500",
    ):
        generate_response("Hello")


def test_generate_response_request_parameters():
    """Verify that the request contains the expected parameters."""

    mock_response = BytesIO(b'{"response": "Hello"}')

    with patch(
        "backend.app.ai.ollama_client.urlopen",
        return_value=mock_response,
    ) as mock_urlopen:
        generate_response("Hello")

        mock_urlopen.assert_called_once()

        request = mock_urlopen.call_args.args[0]
        payload = json.loads(request.data)

        assert request.full_url == f"{OLLAMA_URL}/api/generate"
        assert request.get_method() == "POST"
        assert request.get_header("Content-type") == "application/json"

        assert payload["model"] == OLLAMA_MODEL
        assert payload["prompt"] == "Hello"
        assert payload["stream"] is False
        assert payload["think"] is False
        assert payload["options"]["temperature"] == 0.2
        assert payload["options"]["num_predict"] == 256

        assert mock_urlopen.call_args.kwargs["timeout"] == OLLAMA_TIMEOUT


@pytest.mark.parametrize(
    "raw_response",
    [
        b"Invalid JSON",
        b"\xff",
    ],
)
def test_generate_response_invalid_json(raw_response):
    """Verify that invalid JSON responses are rejected."""

    with patch(
        "backend.app.ai.ollama_client.urlopen",
        return_value=BytesIO(raw_response),
    ), pytest.raises(
        RuntimeError,
        match="Ollama returned invalid JSON",
    ):
        generate_response("Hello")


@pytest.mark.parametrize(
    "raw_response",
    [
        b"[]",
        b"null",
    ],
)
def test_generate_response_invalid_structure(raw_response):
    """Verify that unexpected JSON structures are rejected."""

    with patch(
        "backend.app.ai.ollama_client.urlopen",
        return_value=BytesIO(raw_response),
    ), pytest.raises(
        RuntimeError,
        match="Ollama returned an invalid response",
    ):
        generate_response("Hello")


@pytest.mark.parametrize(
    "raw_response",
    [
        b"{}",
        b'{"response": ""}',
        b'{"response": "   "}',
        b'{"response": 123}',
    ],
)
def test_generate_response_invalid_text(raw_response):
    """Verify that missing or invalid generated text is rejected."""

    with patch(
        "backend.app.ai.ollama_client.urlopen",
        return_value=BytesIO(raw_response),
    ), pytest.raises(
        RuntimeError,
        match="Ollama returned an invalid or empty response",
    ):
        generate_response("Hello")


def test_generate_response_truncated():
    """Verify that truncated responses are rejected."""

    mock_response = BytesIO(b'{"response": "An incomplete", "done_reason": "length"}')

    with patch(
        "backend.app.ai.ollama_client.urlopen",
        return_value=mock_response,
    ), pytest.raises(
        RuntimeError,
        match="Ollama response was truncated",
    ):
        generate_response("Hello")


def test_generate_response_completed():
    """Verify that completed responses are accepted."""

    mock_response = BytesIO(b'{"response": "Hello!", "done_reason": "stop"}')

    with patch(
        "backend.app.ai.ollama_client.urlopen",
        return_value=mock_response,
    ):
        assert generate_response("Hello") == "Hello!"
