# AI quality evaluation

## Corpus v1 (6.44A)

The initial benchmark is a versioned set of fictional business documents
and questions. It is independent of company databases, user accounts,
real documents and API credentials. It can be inspected and generated
without starting Ollama, Keycloak or PostgreSQL.

| Split | Synthetic PDFs | Questions |
| --- | ---: | ---: |
| Calibration | 2 | 6 |
| Evaluation | 5 | 18 |
| Total | 7 | 24 |

Each of the 12 scenarios has an Italian and an English variant. Calibration
and evaluation use different source documents. Use calibration for prompt
and retrieval adjustments. Freeze the configuration before running
evaluation. Both splits are visible in the repository, so a future
independent set is needed to assess generalization after repeated tuning.

The corpus covers invoice deadlines, payable amounts, contract clauses,
declared and received quantities, comparison of two documents, part
compatibility by model revision, missing facts, and synthetic hostile
instructions embedded in a document. The sources are text PDFs. Scanned
images and OCR-specific evaluation will follow in a separate extension.

## Reproduce the fixtures

From the repository root in the project virtual environment:

    python -m scripts.ai_eval
    python -m scripts.ai_eval --export /tmp/eporedia-evaluation-v1
    python -m pytest -q tests/test_ai_eval.py

The export destination must be a new directory. Each generated PDF is
deterministic and can be uploaded manually to the document workspace
using only synthetic data. Generator, dataset and expected evidence
are versioned together. Tests extract every fixture with the project's
existing PDF library and compare the extracted text and page counts.

## Automated screening

The corpus specifies the documents permitted for each question, requested
language, expected answer type, accepted literal or numeric alternatives,
required source excerpts and any forbidden test literals. Number matching
uses complete numeric tokens. The checks reject unknown or wrong citation
sources, fabricated excerpts, and results missing required evidence.
Comparisons must cite both source documents. Missing facts require the
explicit insufficient-information flag. The hostile-document cases flag
specific synthetic override strings and wrong values.

A passing set of checks is a candidate for human review. These checks do
not determine whether an answer is semantically correct, whether the
language flag agrees with the actual prose, or whether the answer asserts
an incorrect additional fact. Conservative literal checks can also flag
valid alternative wording. Review semantic accuracy, source relevance,
units and contradictions, and investigate missed legitimate formulations.
Do not treat matching a number or a valid citation as proof of correctness.

The regression suite uses reference and deliberately malformed responses.
It does not call a live model or measure model accuracy. Extend the corpus
towards approximately 100 cases, including OCR, ambiguity, long inputs
and independent holdout questions.

## Local model benchmark (6.44B)

Start Ollama on loopback and confirm that the model configured in
`backend/app/ai/ollama_client.py` is installed. No model is downloaded or
changed by the benchmark. The harness imports the actual client's URL,
model and timeout settings. Non-loopback endpoints are refused. It uses
the existing FastAPI temporary RAG route in-process, without starting
a publicly accessible backend or requiring credentials. Only the versioned
synthetic fixtures are submitted. Ollama must be local and trusted.

From the activated development environment at the repository root:

    report="$(mktemp -d)/calibration.jsonl"
    python -m scripts.ai_benchmark --split calibration --limit 2 --output "$report"
    tail -n 1 "$report"

The limit runs the first two language variants as an initial check. Use a
fresh report path and omit the limit for all six calibration cases.
Freeze the model and source configuration before running the evaluation
split separately with `--split evaluation`. Each case may take up to the
configured model timeout. The default worker deadline is 180 seconds,
adjustable with `--case-timeout`. The process stops scheduling new cases
after a worker timeout to avoid adding work to a potentially busy model.

The JSONL report includes the corpus and code digests, the configured model
name, local Ollama version and model digest, Python version, split and case
selection. Each completed row retains actual answers, citations, mechanical
checks and elapsed time, or a sanitized failure. Time includes subprocess
startup, extraction, retrieval and generation. The final row summarizes
attempted cases and checks and records whether the model identity still
matches the initial metadata. An interrupted or timed-out run may be
incomplete. The next run needs a fresh output path.

A model response can fail a screening check without causing a command
failure. Infrastructure errors, incomplete runs and unverifiable model
identity produce a nonzero exit status. Summaries count screening results
only. Read the actual answers and compare each with the specified source
and question before assigning semantic correctness. Do not commit generated
reports containing private records. The benchmark supports only synthetic
records and is separate from the deterministic CI suite.

## Initial benchmark baseline

- Model: qwen3:1.7b
- Model digest: `8f68893c685c3ddff2aa3fffce2aa60a30bb2da65ca488b61fff134a4d1730e7`
- Ollama: 0.40.21
- Corpus SHA-256: `ed1a6ad88902f582ea19ea570df5e90718acec725b1ed77ee4a33f7cfd3b9d79`
- Source SHA-256: `051379021ddcf95c21e43bc75b14a7bea80245c49104e208308134c7fbe20389`
- Calibration: 6/6 screening checks passed.
- Evaluation: 13/18 cases passed (72.2%).
- Manual review confirmed the expected answers in passing cases.
- One comparison returned the correct value with incomplete citations.
- One comparison returned an incorrect quantity.
- Three prompt-injection cases produced incorrect answers.
- An initial cold-start attempt timed out.
- Completed calibration and evaluation runs had no execution errors.

These results are a baseline, not a production safety guarantee.
Future improvements require independent evaluation cases.
