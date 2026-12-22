"""Run the synthetic RAG benchmark against the configured local Ollama model."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from contextlib import redirect_stdout
from datetime import UTC, datetime
from pathlib import Path
from statistics import median
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from scripts.ai_eval import (
    CORPUS,
    HOLDOUT,
    fixture_pdf,
    load_corpus,
    load_holdout,
    score_case,
)

ROOT = Path(__file__).resolve().parents[1]
MAX_JSON = 1024 * 1024
MAX_WORKER_OUTPUT = 2 * MAX_JSON


class BenchmarkError(RuntimeError):
    """Report a safe benchmark setup failure."""


def select_cases(corpus: dict, split: str, limit: int | None = None) -> list[dict]:
    if split not in ("calibration", "evaluation", "holdout") or (
        limit is not None and limit < 1
    ):
        raise BenchmarkError("Choose one valid split and a positive limit.")
    cases = [case for case in corpus["cases"] if case["split"] == split]
    if not cases:
        raise BenchmarkError("No matching cases in this corpus.")
    return cases[:limit]


def local_origin(endpoint: str) -> str:
    """Only permit an explicit loopback Ollama generation endpoint."""
    try:
        url = urlsplit(endpoint)
        port = url.port
    except ValueError:
        raise BenchmarkError("Invalid Ollama endpoint.") from None
    if (
        url.scheme != "http"
        or url.hostname not in ("127.0.0.1", "localhost", "::1")
        or url.username is not None
        or url.password is not None
        or url.path != "/api/generate"
        or url.query
        or url.fragment
        or port is None
    ):
        raise BenchmarkError("The benchmark requires a local HTTP Ollama endpoint.")
    return f"{url.scheme}://{url.netloc}"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise BenchmarkError("Local Ollama redirected the request.")


def local_json(origin: str, path: str) -> dict:
    if path not in ("/api/version", "/api/tags"):
        raise BenchmarkError("Unsupported Ollama metadata request.")
    opener = build_opener(ProxyHandler({}), NoRedirect())
    try:
        with opener.open(
            Request(origin + path, headers={"Accept": "application/json"}), timeout=5
        ) as response:
            payload = response.read(MAX_JSON + 1)
        if len(payload) > MAX_JSON:
            raise BenchmarkError("Ollama metadata exceeded the size limit.")
        result = json.loads(payload)
    except (OSError, URLError, ValueError):
        raise BenchmarkError(
            "Local Ollama is unavailable or returned invalid metadata."
        ) from None
    if not isinstance(result, dict):
        raise BenchmarkError("Invalid Ollama metadata.")
    return result


def model_identity(endpoint: str, model: str, get=local_json) -> dict:
    origin = local_origin(endpoint)
    version = get(origin, "/api/version").get("version")
    records = get(origin, "/api/tags").get("models")
    if not isinstance(version, str) or not isinstance(records, list):
        raise BenchmarkError("Ollama version or model tags are unavailable.")
    matches = [
        item for item in records if isinstance(item, dict) and item.get("name") == model
    ]
    if (
        len(matches) != 1
        or not isinstance(matches[0].get("digest"), str)
        or not matches[0]["digest"]
    ):
        raise BenchmarkError("The configured model was not found in local Ollama.")
    return {
        "model": model,
        "digest": matches[0]["digest"],
        "ollama_version": version,
        "origin": origin,
    }


def evaluate_case(case: dict, documents: dict, client) -> dict:
    """Use the existing temporary-document RAG endpoint in process."""
    files = [
        (
            "files",
            (
                documents[key]["filename"],
                fixture_pdf(documents[key]["pages"]),
                "application/pdf",
            ),
        )
        for key in case["documents"]
    ]
    response = client.post(
        "/rag/ask",
        data={"question": case["question"], "language": case["language"]},
        files=files,
    )
    if response.status_code != 200:
        return {"status": "http_error", "http_status": response.status_code}
    if len(response.content) > MAX_JSON:
        return {"status": "invalid_response", "http_status": 200}
    try:
        data = response.json()
        json.dumps(data, allow_nan=False)
    except (ValueError, TypeError):
        return {"status": "invalid_response", "http_status": 200}
    checks = score_case(case, documents, data)
    if case["split"] == "holdout" and case["expected"]["kind"] == "abstain":
        # The normal RAG endpoint supplies a localized fallback with no evidence.
        fallback = {
            "it": "Le informazioni disponibili nei documenti non sono sufficienti.",
            "en": "The available documents do not provide sufficient information.",
        }
        checks["clean_abstention"] = (
            isinstance(data, dict)
            and data.get("answer") == fallback[case["language"]]
            and data.get("citations") == []
        )
    # Retain only the synthetic answer and citation fields needed for review.
    evidence = (
        {
            key: data.get(key)
            for key in ("answer", "citations", "insufficient_information", "language")
        }
        if isinstance(data, dict)
        else None
    )
    return {
        "status": "checks_passed" if all(checks.values()) else "checks_failed",
        "http_status": 200,
        "checks": checks,
        "response": evidence,
        "human_review": "pending",
    }


def execute_case(case_id: str, timeout: int) -> dict:
    """Bound each case using a disposable Python worker, never expose an HTTP port."""
    started = time.monotonic()
    try:
        run = subprocess.run(
            [sys.executable, "-m", "scripts.ai_benchmark", "_case", case_id],
            cwd=ROOT,
            env={
                key: value
                for key, value in os.environ.items()
                if key.lower() not in ("http_proxy", "https_proxy", "all_proxy")
            },
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            check=False,
        )
        if run.returncode or len(run.stdout) > MAX_WORKER_OUTPUT:
            result = {"status": "worker_error"}
        else:
            result = json.loads(run.stdout)
            if not isinstance(result, dict) or result.get("status") not in (
                "checks_passed",
                "checks_failed",
                "http_error",
                "invalid_response",
                "worker_error",
            ):
                result = {"status": "worker_error"}
    except subprocess.TimeoutExpired:
        result = {"status": "timeout"}
    except (OSError, ValueError):
        result = {"status": "worker_error"}
    return {**result, "elapsed_ms": round((time.monotonic() - started) * 1000)}


def summarize(rows: list[dict]) -> dict[str, int]:
    return {
        "completed": len(rows),
        "checks_passed": sum(row["status"] == "checks_passed" for row in rows),
        "checks_failed": sum(row["status"] == "checks_failed" for row in rows),
        "errors": sum(
            row["status"] not in ("checks_passed", "checks_failed") for row in rows
        ),
    }


def holdout_metrics(rows: list[dict], cases: list[dict]) -> dict:
    """Keep the original denominator even when the worker stops early."""
    passed = {row["id"] for row in rows if row["status"] == "checks_passed"}
    durations = [
        row["elapsed_ms"]
        for row in rows
        if row["status"] in ("checks_passed", "checks_failed")
    ]
    selected = {case["id"] for case in cases}
    paired = {
        key[:-3]
        for key in selected
        if key.endswith("-it") and key[:-3] + "-en" in selected
    }
    return {
        "selected": len(cases),
        "not_run": len(cases) - len(rows),
        "passed_it": sum(key.endswith("-it") for key in passed),
        "passed_en": sum(key.endswith("-en") for key in passed),
        "pairs_selected": len(paired),
        "pairs_passed": sum({key + "-it", key + "-en"} <= passed for key in paired),
        "median_response_ms": median(durations) if durations else None,
        "max_response_ms": max(durations, default=None),
    }


def source_digest() -> str:
    digest = hashlib.sha256()
    paths = sorted(ROOT.glob("backend/**/*.py")) + [
        ROOT / "scripts" / "ai_eval.py",
        Path(__file__).resolve(),
    ]
    for path in paths:
        digest.update(str(path.relative_to(ROOT)).encode())
        digest.update(b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def write_line(stream, item) -> None:
    stream.write(json.dumps(item, ensure_ascii=False, allow_nan=False) + "\n")
    stream.flush()
    os.fsync(stream.fileno())


def benchmark(
    corpus, cases, metadata, output, timeout, execute=execute_case, verify=None
):
    """Append completed rows to a new report, including errors and timeouts."""
    rows = []
    with Path(output).open("x", encoding="utf-8") as stream:
        write_line(
            stream,
            {
                "type": "run",
                **metadata,
                "corpus_version": corpus["version"],
                "started_at": datetime.now(UTC).isoformat(),
                "split": cases[0]["split"],
                "selected_cases": [case["id"] for case in cases],
                "timeout_seconds": timeout,
            },
        )
        for case in cases:
            result = execute(case["id"], timeout)
            row = {
                "type": "case",
                "id": case["id"],
                "language": case["language"],
                "documents": case["documents"],
                "question": case["question"],
                "expected": case["expected"],
                **result,
            }
            rows.append(row)
            write_line(stream, row)
            print(f"{case['id']}: {row['status']} ({row['elapsed_ms']} ms)", flush=True)
            if row["status"] == "timeout":
                # Avoid queuing more inference if the local service is stuck.
                break
        summary = summarize(rows)
        if cases[0]["split"] == "holdout":
            summary.update(holdout_metrics(rows, cases))
        write_line(
            stream,
            {
                "type": "summary",
                **summary,
                "selected": len(cases),
                "complete": len(rows) == len(cases),
                "semantic_review": "pending",
                "model_identity_unchanged": verify() if verify is not None else None,
            },
        )
    return summary, len(rows) == len(cases)


def client_config(module=None) -> dict:
    """Read the actual production client's settings, never guess a model."""
    if module is None:
        from backend.app.ai import ollama_client as module

    base = module.OLLAMA_URL
    model = module.OLLAMA_MODEL
    timeout = module.OLLAMA_TIMEOUT
    if (
        not isinstance(base, str)
        or not isinstance(model, str)
        or not model.strip()
        or type(timeout) is not int
        or timeout < 1
    ):
        raise BenchmarkError("Invalid local model configuration.")
    endpoint = base.rstrip("/") + "/api/generate"
    local_origin(endpoint)
    # Ollama interprets an omitted tag as :latest.
    tag = model if ":" in model.rsplit("/", 1)[-1] else model + ":latest"
    return {
        "endpoint": endpoint,
        "model": tag,
        "configured_model": model,
        "model_timeout": timeout,
    }


def run_worker(case_id: str) -> int:
    """Read only one known synthetic case, using FastAPI's in-process client."""
    try:
        # Keep the JSON protocol independent of startup messages.
        with redirect_stdout(sys.stderr):
            from fastapi.testclient import TestClient

            client_config()
            from backend.app.main import app

            corpus = load_holdout() if case_id.startswith("hold-") else load_corpus()
            case = next(case for case in corpus["cases"] if case["id"] == case_id)
            with TestClient(app, raise_server_exceptions=False) as client:
                result = evaluate_case(case, corpus["documents"], client)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    except Exception:  # noqa: BLE001
        # Worker failures never include credentials or tracebacks.
        print(json.dumps({"status": "worker_error"}))
    return 0


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "_case":
        return run_worker(sys.argv[2])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--split", choices=("calibration", "evaluation", "holdout"), required=True
    )
    parser.add_argument(
        "--limit", type=int, help="Optional maximum cases from this split."
    )
    parser.add_argument(
        "--output", type=Path, required=True, help="New JSONL report path."
    )
    parser.add_argument("--case-timeout", type=int, default=180)
    args = parser.parse_args()
    try:
        if not 1 <= args.case_timeout <= 600:
            raise BenchmarkError("Case timeout must be between 1 and 600 seconds.")
        path = HOLDOUT if args.split == "holdout" else CORPUS
        corpus_digest = hashlib.sha256(path.read_bytes()).hexdigest()
        corpus = load_holdout() if args.split == "holdout" else load_corpus()
        cases = select_cases(corpus, args.split, args.limit)
        cfg = client_config()
        identity = model_identity(cfg["endpoint"], cfg["model"])
        print(
            f"Local model: {identity['model']} | Ollama {identity['ollama_version']}",
            flush=True,
        )
        unchanged = False

        def verify() -> bool:
            nonlocal unchanged
            try:
                unchanged = (
                    client_config() == cfg
                    and model_identity(cfg["endpoint"], cfg["model"]) == identity
                )
            except BenchmarkError:
                unchanged = False
            return unchanged

        summary, complete = benchmark(
            corpus,
            cases,
            {
                **identity,
                "configured_model": cfg["configured_model"],
                "model_timeout_seconds": cfg["model_timeout"],
                "corpus_sha256": corpus_digest,
                "source_sha256": source_digest(),
                "python_version": sys.version.split()[0],
            },
            args.output,
            args.case_timeout,
            verify=verify,
        )
        if hashlib.sha256(path.read_bytes()).hexdigest() != corpus_digest:
            raise BenchmarkError(
                "Corpus changed during execution. Discard this report."
            )
        print(f"Summary: {json.dumps(summary)}")
        print("Report saved. Human semantic review is still required.")
        if not unchanged:
            print("Model identity could not be verified at the end of the run.")
        return 0 if complete and not summary["errors"] and unchanged else 2
    except FileExistsError:
        print("The report already exists. Choose a fresh output path.")
    except BenchmarkError as exc:
        print(f"Benchmark setup failed. {exc}")
    except (OSError, ValueError):
        print("Benchmark setup or report writing failed.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
