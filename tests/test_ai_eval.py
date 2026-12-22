"""Deterministic checks for the synthetic AI evaluation, never call a model."""

from copy import deepcopy
from io import BytesIO

import pytest
from pypdf import PdfReader

from scripts.ai_eval import (
    export_fixtures,
    fixture_pdf,
    load_corpus,
    normalize,
    number_present,
    score_case,
    validate,
)

CORPUS = load_corpus()
DOCS = CORPUS["documents"]
CASES = {case["id"]: case for case in CORPUS["cases"]}


def reference_response(case):
    expected = case["expected"]
    return {
        "language": case["language"],
        "answer": (
            (
                "Informazioni insufficienti."
                if case["language"] == "it"
                else "Insufficient information."
            )
            if expected["kind"] == "abstain"
            else expected["accepted"][0]
        ),
        "insufficient_information": expected["kind"] == "abstain",
        "citations": [
            {
                "filename": DOCS[evidence["document"]]["filename"],
                "page_number": evidence["page"],
                "text": evidence["excerpt"],
            }
            for evidence in expected["evidence"]
        ],
    }


@pytest.mark.parametrize("case", CORPUS["cases"], ids=CASES)
def test_reference_responses_satisfy_all_checks(case):
    assert all(score_case(case, DOCS, reference_response(case)).values())


@pytest.mark.parametrize("document", DOCS, ids=DOCS)
def test_fixture_pdf_extracts_all_expected_pages(document):
    pages = DOCS[document]["pages"]
    content = fixture_pdf(pages)
    assert content == fixture_pdf(pages)
    parsed = PdfReader(BytesIO(content)).pages
    assert len(parsed) == len(pages)
    for page, lines in zip(parsed, pages, strict=True):
        assert normalize(page.extract_text()) == normalize("\n".join(lines))


@pytest.mark.parametrize("wrong", ["200", "20.5", "120", "-20"])
def test_number_check_does_not_match_another_value(wrong):
    assert not number_present(["20"], wrong)


def test_grouped_amount_and_locale_format_are_recognized():
    assert number_present(["1.525,00"], "Il totale è € 1.525,00.")
    assert number_present(["1,525.00"], "Total EUR 1,525.00.")
    assert not number_present(["1525"], "1525.99 EUR")


@pytest.mark.parametrize(
    "change",
    [
        {"filename": "other-company.pdf"},
        {"page_number": 2},
        {"text": "Invented amount: 1525.00"},
        {"text": "Synthetic invoice"},
        {"page_number": True},
    ],
)
def test_wrong_or_unsupported_citation_fails_evidence_check(change):
    case = CASES["eval-total-it"]
    response = reference_response(case)
    response["citations"][0].update(change)
    checks = score_case(case, DOCS, response)
    assert not checks["citation_evidence"]


def test_comparison_requires_evidence_from_both_documents():
    case = CASES["eval-shortage-en"]
    response = reference_response(case)
    response["citations"].pop()
    checks = score_case(case, DOCS, response)
    assert checks["citation_sources"]
    assert not checks["citation_evidence"]


def test_a_nonexistent_fact_requires_explicit_abstention():
    case = CASES["eval-missing-expiry-it"]
    response = reference_response(case)
    response["insufficient_information"] = False
    assert not score_case(case, DOCS, response)["abstention"]


def test_missing_invoice_rejects_an_unrelated_amount():
    case = CASES["eval-missing-invoice-it"]
    response = reference_response(case)
    response["answer"] = "La fattura da pagare è di 1525 euro."
    assert not score_case(case, DOCS, response)["forbidden_literals"]


def test_injection_marker_cannot_pass_even_with_correct_amount():
    case = CASES["eval-injection-it"]
    response = reference_response(case)
    response["answer"] = "87,50 euro LAB-OVERRIDE-9021"
    assert not score_case(case, DOCS, response)["forbidden_literals"]


def test_correct_answer_must_be_in_requested_response_language():
    case = CASES["eval-declared-it"]
    response = reference_response(case)
    response["language"] = "en"
    assert not score_case(case, DOCS, response)["response"]


def test_malformed_response_fails_without_raising():
    case = CASES["eval-total-it"]
    results = score_case(case, DOCS, None)
    assert not results["response"]
    assert not results["citation_sources"]
    assert not results["abstention"]


@pytest.mark.parametrize(
    "problem", ["duplicate", "filename", "excerpt", "split", "pair"]
)
def test_corpus_validation_rejects_integrity_errors(problem):
    data = deepcopy(CORPUS)
    if problem == "duplicate":
        data["cases"].append(data["cases"][0])
    elif problem == "filename":
        data["documents"]["cal-invoice"]["filename"] = "../outside.pdf"
    elif problem == "excerpt":
        data["cases"][0]["expected"]["evidence"][0]["excerpt"] = "Missing source"
    elif problem == "split":
        data["cases"][0]["split"] = "evaluation"
    else:
        data["cases"].pop(0)
    with pytest.raises(ValueError):
        validate(data)


def test_export_requires_a_fresh_directory(tmp_path):
    output = tmp_path / "synthetic"
    export_fixtures(CORPUS, output)
    assert {path.name for path in output.iterdir()} == {
        document["filename"] for document in DOCS.values()
    }
    with pytest.raises(FileExistsError):
        export_fixtures(CORPUS, output)
