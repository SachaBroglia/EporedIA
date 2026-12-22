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
It does not call a live model or measure model accuracy. A separate local
benchmark run will record actual model configuration, case ID, response,
citations, checks, latency and independent human review. Report calibration
and evaluation results separately and retain failures and timeouts. Avoid
sending company information or synthetic evaluation data to external
providers by default. Extend the corpus towards approximately 100 cases,
including OCR, ambiguity, long inputs and independent holdout questions.
