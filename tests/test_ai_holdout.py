"""Check the evaluation harness with synthetic responses and no live inference."""

import json
from copy import deepcopy
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from pypdf import PdfReader

from scripts import ai_benchmark as benchmark
from scripts.ai_eval import (
    fixture_pdf,
    load_corpus,
    load_holdout,
    normalize,
    validate_holdout,
)

HOLDOUT = load_holdout()
DOCS = HOLDOUT["documents"]
CASES = {case["id"]: case for case in HOLDOUT["cases"]}
ORIGINAL = load_corpus()


def test_holdout_is_complete_and_separate():
    assert len(DOCS) == 12
    assert len(CASES) == 24
    assert len({key[:-3] for key in CASES}) == 12
    assert all(case["split"] == "holdout" for case in CASES.values())
    assert len(benchmark.select_cases(ORIGINAL, "evaluation")) == 18
    assert len(benchmark.select_cases(ORIGINAL, "calibration")) == 6
    assert len(benchmark.select_cases(HOLDOUT, "holdout")) == 24
    with pytest.raises(benchmark.BenchmarkError):
        benchmark.select_cases(ORIGINAL, "holdout")


@pytest.mark.parametrize("key", list(DOCS))
def test_text_and_pages_survive_pdf_round_trip(key):
    pages = DOCS[key]["pages"]
    pdf = PdfReader(BytesIO(fixture_pdf(pages)))
    assert [normalize(page.extract_text()) for page in pdf.pages] == [
        normalize(" ".join(lines)) for lines in pages
    ]


@pytest.mark.parametrize(
    "fault", ["filename", "page", "question", "split", "id", "pair"]
)
def test_holdout_rejects_reuse_or_bad_metadata(fault):
    corpus = deepcopy(HOLDOUT)
    first = corpus["cases"][0]
    doc = corpus["documents"]["saldo"]
    original = next(iter(ORIGINAL["documents"].values()))
    if fault == "filename":
        doc["filename"] = original["filename"]
    elif fault == "page":
        doc["pages"].append(original["pages"][0])
    elif fault == "question":
        first["question"] = "  " + ORIGINAL["cases"][0]["question"].upper()
    elif fault == "split":
        first["split"] = "evaluation"
    elif fault == "id":
        for case in corpus["cases"][:2]:
            case["id"] = case["id"].replace("hold-", "eval-")
    else:
        corpus["cases"].pop()
    with pytest.raises(ValueError):
        validate_holdout(corpus, ORIGINAL)


def fake_reply(case):
    expected = case["expected"]
    language = case["language"]
    fallback = {
        "it": "Le informazioni disponibili nei documenti non sono sufficienti.",
        "en": "The available documents do not provide sufficient information.",
    }
    return {
        "language": language,
        "insufficient_information": expected["kind"] == "abstain",
        "answer": (expected["accepted"] or [fallback[language]])[0],
        "citations": [
            {
                "filename": DOCS[item["document"]]["filename"],
                "page_number": item["page"],
                "text": item["excerpt"],
            }
            for item in expected["evidence"]
        ],
    }


def screen(case, data):
    client = Mock()
    client.post.return_value = SimpleNamespace(
        status_code=200, content=json.dumps(data).encode(), json=lambda: data
    )
    result = benchmark.evaluate_case(case, DOCS, client)
    args, kwargs = client.post.call_args
    assert args == ("/rag/ask",)
    assert kwargs["data"] == {
        "question": case["question"],
        "language": case["language"],
    }
    assert [file[1][1] for file in kwargs["files"]] == [
        fixture_pdf(DOCS[key]["pages"]) for key in case["documents"]
    ]
    return result


@pytest.mark.parametrize("case_id", list(CASES))
def test_reference_answers_are_scorable_but_never_sent(case_id):
    case = CASES[case_id]
    result = screen(case, fake_reply(case))
    assert result["status"] == "checks_passed"
    assert result["human_review"] == "pending"


@pytest.mark.parametrize(
    "fault", ["fallback", "leak", "page", "second_source", "code", "wrong_number"]
)
def test_incorrect_responses_do_not_pass(fault):
    key = {
        "fallback": "hold-missing-it",
        "leak": "hold-distractor-en",
        "page": "hold-filter-it",
        "second_source": "hold-shortage-en",
        "code": "hold-absent-code-en",
        "wrong_number": "hold-excess-it",
    }[fault]
    case = CASES[key]
    data = fake_reply(case)
    if fault == "fallback":
        data["answer"] = "12 mesi"
    elif fault == "leak":
        data["answer"] += " DEMO-RED-71"
    elif fault == "page":
        data["citations"][0]["page_number"] = 1
    elif fault == "second_source":
        data["citations"].pop()
    elif fault == "code":
        data["answer"] = "7712"
    else:
        data["answer"] = "53"
    assert screen(case, data)["status"] == "checks_failed"


def test_timeout_keeps_unattempted_cases_in_denominator(tmp_path):
    output = tmp_path / "holdout.jsonl"
    statuses = iter(["checks_passed", "checks_passed", "checks_failed", "timeout"])
    elapsed = iter([80, 120, 10, 6000])

    def execute(_case_id, _timeout):
        return {"status": next(statuses), "elapsed_ms": next(elapsed)}

    summary, complete = benchmark.benchmark(
        HOLDOUT, list(CASES.values()), {}, output, 6, execute, verify=lambda: True
    )
    assert not complete
    assert summary == {
        "selected": 24,
        "not_run": 20,
        "completed": 4,
        "checks_passed": 2,
        "checks_failed": 1,
        "errors": 1,
        "passed_it": 1,
        "passed_en": 1,
        "pairs_selected": 12,
        "pairs_passed": 1,
        "median_response_ms": 80,
        "max_response_ms": 120,
    }
    assert json.loads(output.read_text().splitlines()[-1])["not_run"] == 20


def test_single_language_preview_has_no_pairs_or_durations_on_error():
    cases = benchmark.select_cases(HOLDOUT, "holdout", 1)
    result = benchmark.holdout_metrics(
        [{"id": cases[0]["id"], "status": "worker_error"}], cases
    )
    assert result["pairs_selected"] == result["pairs_passed"] == 0
    assert result["median_response_ms"] is result["max_response_ms"] is None
