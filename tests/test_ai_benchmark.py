"""Regression tests for the benchmark harness, without a live model."""

import json
import subprocess
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from scripts import ai_benchmark as benchmark
from scripts.ai_eval import load_corpus

CORPUS = load_corpus()


def test_split_selection_does_not_mix_calibration_and_evaluation():
    assert len(benchmark.select_cases(CORPUS, "calibration")) == 6
    assert len(benchmark.select_cases(CORPUS, "evaluation")) == 18
    cases = benchmark.select_cases(CORPUS, "evaluation", 2)
    assert len(cases) == 2
    assert all(case["split"] == "evaluation" for case in cases)


@pytest.mark.parametrize("split,limit", [("all", None), ("calibration", 0)])
def test_invalid_split_or_limit_is_rejected(split, limit):
    with pytest.raises(benchmark.BenchmarkError):
        benchmark.select_cases(CORPUS, split, limit)


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "[::1]"])
def test_accepts_local_ollama_endpoints(host):
    assert (
        benchmark.local_origin(f"http://{host}:11434/api/generate")
        == f"http://{host}:11434"
    )


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://127.0.0.1:11434/api/generate",
        "http://192.0.2.1:11434/api/generate",
        "http://localhost.example.invalid:11434/api/generate",
        "http://name:password@localhost:11434/api/generate",
        "http://localhost:11434/api/generate?redirect=remote",
        "http://localhost:11434/api/chat",
    ],
)
def test_refuses_nonlocal_or_unexpected_model_endpoints(endpoint):
    with pytest.raises(benchmark.BenchmarkError):
        benchmark.local_origin(endpoint)


def fake_metadata(_origin, path):
    return (
        {"version": "0.0.synthetic"}
        if path == "/api/version"
        else {"models": [{"name": "local:demo", "digest": "synthetic-digest"}]}
    )


def test_model_identity_records_exact_model_and_digest():
    metadata = benchmark.model_identity(
        "http://localhost:11434/api/generate", "local:demo", fake_metadata
    )
    assert metadata["model"] == "local:demo"
    assert metadata["digest"] == "synthetic-digest"


def test_model_identity_refuses_missing_model():
    with pytest.raises(benchmark.BenchmarkError):
        benchmark.model_identity(
            "http://localhost:11434/api/generate", "missing:demo", fake_metadata
        )


def test_generation_uses_only_selected_synthetic_files_and_expected_fields():
    case = next(case for case in CORPUS["cases"] if case["id"] == "eval-shortage-en")
    data = {
        "answer": "20",
        "language": "en",
        "insufficient_information": False,
        "citations": [
            {
                "filename": CORPUS["documents"][item["document"]]["filename"],
                "page_number": item["page"],
                "text": item["excerpt"],
            }
            for item in case["expected"]["evidence"]
        ],
    }
    client = Mock()
    client.post.return_value = SimpleNamespace(
        status_code=200, content=json.dumps(data).encode(), json=lambda: data
    )
    result = benchmark.evaluate_case(case, CORPUS["documents"], client)
    assert result["status"] == "checks_passed"
    assert result["human_review"] == "pending"
    args, kwargs = client.post.call_args
    assert args == ("/rag/ask",)
    assert kwargs["data"] == {"question": case["question"], "language": "en"}
    assert [file[1][0] for file in kwargs["files"]] == [
        "eval-delivery.pdf",
        "eval-count.pdf",
    ]
    assert all(
        file[0] == "files" and file[1][1].startswith(b"%PDF-")
        for file in kwargs["files"]
    )


def test_wrong_answer_is_not_counted_as_a_pass():
    case = CORPUS["cases"][0]
    client = Mock()
    client.post.return_value = SimpleNamespace(
        status_code=200,
        content=b"{}",
        json=lambda: {
            "answer": "wrong",
            "language": "it",
            "citations": [],
            "insufficient_information": False,
        },
    )
    assert (
        benchmark.evaluate_case(case, CORPUS["documents"], client)["status"]
        == "checks_failed"
    )


@pytest.mark.parametrize("status", [422, 502, 503])
def test_http_failures_are_kept_without_raw_payload(status):
    client = Mock()
    client.post.return_value = SimpleNamespace(status_code=status)
    result = benchmark.evaluate_case(CORPUS["cases"][0], CORPUS["documents"], client)
    assert result == {"status": "http_error", "http_status": status}


def test_invalid_json_is_reported():
    client = Mock()
    client.post.return_value = Mock(status_code=200, content=b"invalid")
    client.post.return_value.json.side_effect = ValueError
    assert (
        benchmark.evaluate_case(CORPUS["cases"][0], CORPUS["documents"], client)[
            "status"
        ]
        == "invalid_response"
    )


def test_worker_timeout_becomes_a_result(monkeypatch):
    def fail(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd="worker", timeout=1)

    monkeypatch.setattr(benchmark.subprocess, "run", fail)
    result = benchmark.execute_case("cal-due-it", 1)
    assert result["status"] == "timeout"
    assert result["elapsed_ms"] >= 0


@pytest.mark.parametrize(
    "stdout,returncode", [(b"bad json", 0), (b"{}", 1), (b"[]", 0)]
)
def test_worker_failure_is_sanitized(monkeypatch, stdout, returncode):
    monkeypatch.setattr(
        benchmark.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(stdout=stdout, returncode=returncode),
    )
    assert benchmark.execute_case("cal-due-it", 1)["status"] == "worker_error"


def test_report_preserves_the_failure_and_stops_after_timeout(tmp_path):
    cases = benchmark.select_cases(CORPUS, "calibration")
    statuses = iter(["checks_passed", "checks_failed", "http_error", "timeout"])
    output = tmp_path / "report.jsonl"

    def run(_identifier, _timeout):
        return {"status": next(statuses), "elapsed_ms": 10}

    summary, complete = benchmark.benchmark(
        CORPUS, cases, {"model": "demo"}, output, 1, run
    )
    assert not complete
    assert summary == {
        "completed": 4,
        "checks_passed": 1,
        "checks_failed": 1,
        "errors": 2,
    }
    rows = [json.loads(line) for line in output.read_text().splitlines()]
    assert rows[0]["split"] == "calibration"
    assert rows[-1]["complete"] is False
    assert rows[-1]["semantic_review"] == "pending"
    assert rows[-2]["status"] == "timeout"
    with pytest.raises(FileExistsError):
        benchmark.benchmark(CORPUS, cases, {}, output, 1, run)


def test_source_digest_is_reproducible():
    digest = benchmark.source_digest()
    assert len(digest) == 64
    assert digest == benchmark.source_digest()


def test_client_config_uses_actual_client_constants():
    module = SimpleNamespace(
        OLLAMA_URL="http://127.0.0.1:11434",
        OLLAMA_MODEL="qwen3:1.7b",
        OLLAMA_TIMEOUT=120,
    )
    config = benchmark.client_config(module)
    assert config == {
        "endpoint": "http://127.0.0.1:11434/api/generate",
        "model": "qwen3:1.7b",
        "configured_model": "qwen3:1.7b",
        "model_timeout": 120,
    }


def test_untagged_model_has_explicit_latest_identity():
    module = SimpleNamespace(
        OLLAMA_URL="http://localhost:11434/",
        OLLAMA_MODEL="local/demo",
        OLLAMA_TIMEOUT=60,
    )
    assert benchmark.client_config(module)["model"] == "local/demo:latest"


@pytest.mark.parametrize(
    "endpoint,timeout",
    [("http://example.invalid:11434", 120), ("http://127.0.0.1:11434", 0)],
)
def test_client_config_rejects_remote_or_invalid_settings(endpoint, timeout):
    module = SimpleNamespace(
        OLLAMA_URL=endpoint,
        OLLAMA_MODEL="demo:latest",
        OLLAMA_TIMEOUT=timeout,
    )
    with pytest.raises(benchmark.BenchmarkError):
        benchmark.client_config(module)


def test_nonfinite_json_does_not_corrupt_report():
    client = Mock()
    client.post.return_value = SimpleNamespace(
        status_code=200, content=b"{}", json=lambda: {"score": float("nan")}
    )
    result = benchmark.evaluate_case(CORPUS["cases"][0], CORPUS["documents"], client)
    assert result["status"] == "invalid_response"


def test_report_records_final_model_verification(tmp_path):
    cases = benchmark.select_cases(CORPUS, "calibration", 1)
    output = tmp_path / "report.jsonl"
    summary, complete = benchmark.benchmark(
        CORPUS,
        cases,
        {"model": "demo"},
        output,
        1,
        lambda *_: {"status": "checks_passed", "elapsed_ms": 1},
        verify=lambda: False,
    )
    assert complete and summary["checks_passed"] == 1
    trailer = json.loads(output.read_text().splitlines()[-1])
    assert trailer["model_identity_unchanged"] is False
