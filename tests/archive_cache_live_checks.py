"""Opt-in real Ollama, encrypted storage, PostgreSQL and protected ASGI checks.

Run only via the disposable development database's cache-live command.
"""

import os
from dataclasses import replace
from uuid import uuid4

import pytest
import sqlalchemy as sa
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.ai import ollama_client
from backend.app.archive import ask as archive_ask
from backend.app.archive.index_cache import embedding_identity
from backend.app.auth.http import SESSION_COOKIE
from backend.app.business_app import protect_business_api
from backend.app.db.models import RolePermission
from backend.app.db.sessions import revoke_session
from scripts.ai_eval import (
    fixture_pdf,
    literal_present,
    load_corpus,
    normalize,
    number_present,
)

# Reuse the production-role, disposable-schema and encrypted-store fixtures.
pytest_plugins = ("postgres_checks",)


def check_answer(response, lab, case, versions):
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-eporedia-protected"] == "1"
    result = response.json()
    assert result["company_id"] == str(lab.env.ids.a)
    assert result["documents"] == lab.body["documents"]
    assert result["language"] == case["language"]
    assert result["insufficient_information"] is False
    expected = case["expected"]
    accepted = expected["accepted"]
    check = number_present if expected["kind"] == "number" else literal_present
    if expected["kind"] == "number":
        assert check(accepted, result["answer"])
    else:
        assert any(check(item, result["answer"]) for item in accepted)
    assert not any(
        literal_present(item, result["answer"]) for item in expected["forbidden"]
    )
    citations = result["citations"]
    assert citations
    for citation in citations:
        assert {
            "document_id": citation["document_id"],
            "version_id": citation["version_id"],
        } in lab.body["documents"]
    for evidence in expected["evidence"]:
        pair = versions[evidence["document"]]
        assert any(
            row["document_id"] == pair["document_id"]
            and row["version_id"] == pair["version_id"]
            and row["page_number"] == evidence["page"]
            and normalize(evidence["excerpt"]) in normalize(row["text"])
            for row in citations
        )


@pytest.mark.parametrize(
    "first,second",
    [
        ("cal-due-it", "cal-total-en"),
        ("eval-shortage-it", "eval-shortage-en"),
    ],
    ids=["invoice", "delivery-comparison"],
)
def test_archive_cache_live_authenticated_pipeline(
    upload_lab, monkeypatch, first, second
):
    """No patched extraction, index, embedding, retrieval or generation."""

    from postgres_checks import (
        ObservedStore,
        ask_pair,
        audit_rows,
        business_grant,
        choose,
        post_ask,
        run_upload,
        upload_access,
    )

    assert (
        os.getenv("EPOREDIA_ARCHIVE_CACHE_LIVE") == "1"
    ), "Run through scripts/dev_database.sh cache-live."
    identity = embedding_identity()
    assert identity is not None, "A verified local Ollama embedding model is required."
    assert (
        ollama_client.OLLAMA_URL.rstrip("/") == identity.origin
    ), "Both generation and embeddings must use the same local Ollama service."

    corpus = load_corpus()
    cases = {item["id"]: item for item in corpus["cases"]}
    first_case, second_case = cases[first], cases[second]
    assert first_case["documents"] == second_case["documents"]
    lab = upload_lab
    upload_access(lab)
    versions = {}
    for key in first_case["documents"]:
        fixture = corpus["documents"][key]
        receipt = run_upload(
            lab,
            request_id=uuid4(),
            metadata=replace(
                lab.metadata,
                title="Synthetic cache evaluation",
                original_filename=fixture["filename"],
            ),
            content=fixture_pdf(fixture["pages"]),
        )
        versions[key] = ask_pair(receipt)

    # Read-only session with all question permissions.
    with lab.env.owner.begin() as conn:
        conn.execute(
            sa.delete(RolePermission).where(
                RolePermission.role_id == lab.env.ids.reader,
                RolePermission.permission_code == "archive.upload",
            )
        )
    business_grant(lab.env, "archive.download", "archive.ask", "documents.ask")
    business_grant(
        lab.env,
        "archive.read",
        "archive.download",
        "archive.ask",
        "documents.ask",
        role=lab.env.ids.reviewer,
    )
    lab.context = choose(lab.env, lab.token)
    lab.observed = ObservedStore(lab)
    monkeypatch.setenv("EPOREDIA_ARCHIVE_AI_ENABLED", "1")
    monkeypatch.setenv("EPOREDIA_ARCHIVE_INDEX_CACHE", "1")

    # Count calls while exercising the original implementation, not substitutes.
    builds, generations = [], []
    original_index, original_generate = archive_ask._index, archive_ask._generate

    def index(files):
        assert lab.env.runtime.pool.checkedout() == 0
        builds.append(len(files))
        return original_index(files)

    def generate(store, question):
        assert lab.env.runtime.pool.checkedout() == 0
        generations.append(question.language)
        return original_generate(store, question)

    monkeypatch.setattr(archive_ask, "_index", index)
    monkeypatch.setattr(archive_ask, "_generate", generate)
    count = len(versions)

    def ask_case(case):
        lab.body = {
            "documents": list(versions.values()),
            "question": case["question"],
            "language": case["language"],
        }
        check_answer(post_ask(lab), lab, case, versions)

    origin = "https://app.demo.invalid"
    with TestClient(
        protect_business_api(
            FastAPI(), lab.env.runtime, origin, archive_store=lab.observed
        ),
        base_url=origin,
    ) as client:
        client.headers.update(
            {"Origin": origin, "Cookie": f"{SESSION_COOKIE}={lab.token}"}
        )
        lab.client = client
        ask_case(first_case)
        ask_case(second_case)
        assert builds == [count], "Expected a real warm cache hit."
        assert generations == ["it", "en"]
        assert lab.observed.reads == count * 2 and lab.observed.puts == 0

        success = [
            row
            for row in audit_rows(lab.env)
            if row.action == "archive.ask" and row.outcome == "success"
        ]
        assert len(success) == count * 2
        for pair in versions.values():
            assert (
                sum(str(row.resource_id) == pair["version_id"] for row in success) == 2
            )

        # A warm entry cannot bypass an obsolete context, tenant or revoked session.
        old = lab.context
        lab.context = choose(lab.env, lab.token, lab.env.ids.b)
        for reply in (
            post_ask(lab, **{"X-Eporedia-Context": str(old)}),
            post_ask(lab),
        ):
            assert reply.status_code == 403 and set(reply.json()) == {"error"}
        assert lab.observed.reads == count * 2
        assert builds == [count] and generations == ["it", "en"]
        assert revoke_session(lab.env.runtime, lab.token)
        reply = post_ask(lab)
        assert reply.status_code == 401 and set(reply.json()) == {"error"}
        assert lab.observed.reads == count * 2
        assert builds == [count] and generations == ["it", "en"]

    assert embedding_identity() == identity, "Embedding identity changed in the lab."
