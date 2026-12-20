"""Disposable deterministic model substitute for the private OIDC browser lab."""

import os

from sqlalchemy.engine import make_url

from backend.app.ai import ollama_client


def synthetic_answer(_prompt: str) -> str:
    return "EporedIA synthetic protected answer."


def create_lab_app():
    # Refuse non-laboratory databases before replacing the local model.
    url = make_url(os.environ["EPOREDIA_RUNTIME_DATABASE_URL"])
    if (
        url.database != "eporedia_test"
        or url.host != "127.0.0.1"
        or url.port != 55435
        or url.username != "eporedia_test_runtime"
        or not str(url.query.get("options", "")).startswith("-c search_path=oidc_")
        or os.environ.get("EPOREDIA_AUTH_PUBLIC_ORIGIN") != "https://localhost:3443"
    ):
        raise RuntimeError("The synthetic model is restricted to the disposable lab.")
    ollama_client.generate_response = synthetic_answer
    from backend.app.business_app import create_business_app

    return create_business_app()
