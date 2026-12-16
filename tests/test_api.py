from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from backend.app.main import app

client = TestClient(app)


def test_health_check():
    """Verify that the health endpoint returns the expected response."""

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "EporedIA",
        "version": "0.1.0",
    }


def test_generate_italian():
    """Verify AI generation requests in Italian."""

    with patch(
        "backend.app.main.generate_response",
        return_value="Una fattura è un documento commerciale.",
    ) as mock_generate:
        response = client.post(
            "/generate",
            json={
                "prompt": "Che cos'è una fattura?",
                "language": "it",
            },
        )

        assert response.status_code == 200
        assert response.json() == {"answer": "Una fattura è un documento commerciale."}

        mock_generate.assert_called_once_with(
            "Answer exclusively in Italian.\n\nChe cos'è una fattura?"
        )


def test_generate_english():
    """Verify AI generation requests in English."""

    with patch(
        "backend.app.main.generate_response",
        return_value="An invoice is a commercial document.",
    ) as mock_generate:
        response = client.post(
            "/generate",
            json={
                "prompt": "What is an invoice?",
                "language": "en",
            },
        )

        assert response.status_code == 200
        assert response.json() == {"answer": "An invoice is a commercial document."}

        mock_generate.assert_called_once_with(
            "Answer exclusively in English.\n\nWhat is an invoice?"
        )


@pytest.mark.parametrize(
    "prompt",
    [
        "",
        "   ",
        "a" * 2001,
    ],
)
def test_generate_invalid_prompt(prompt):
    """Verify that invalid prompts are rejected."""

    with patch("backend.app.main.generate_response") as mock_generate:
        response = client.post(
            "/generate",
            json={
                "prompt": prompt,
                "language": "it",
            },
        )

        assert response.status_code == 422
        mock_generate.assert_not_called()


def test_generate_unsupported_language():
    """Verify that unsupported languages are rejected."""

    with patch("backend.app.main.generate_response") as mock_generate:
        response = client.post(
            "/generate",
            json={
                "prompt": "What is an invoice?",
                "language": "fr",
            },
        )

        assert response.status_code == 422
        mock_generate.assert_not_called()


def test_generate_ai_error():
    """Verify that AI service failures return HTTP 502."""

    with patch(
        "backend.app.main.generate_response",
        side_effect=RuntimeError("Unable to connect to the Ollama server."),
    ) as mock_generate:
        response = client.post(
            "/generate",
            json={
                "prompt": "What is an invoice?",
                "language": "en",
            },
        )

        assert response.status_code == 502
        assert response.json() == {"detail": "AI generation failed."}

        mock_generate.assert_called_once()
