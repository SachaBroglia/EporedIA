# Fresh bilingual document evaluation (6.44D)

Run this set for the first time on the unchanged 6.44C2 application. Use the
same generation model, embedding model and settings as for the original
regression run. Keep the first complete result, including failures. Once a
case has informed a change, subsequent runs are regression checks. Do not
combine these results with the 18 known evaluation cases or count a live run
as unit tests.

The separate holdout-v1.json contains 12 synthetic text PDFs, 12 matched
Italian/English pairs and 24 questions. It covers a partial payment and
deadline, service terms, absent facts, revision-specific parts, shortages,
surplus, a mismatched receipt, conflicting figures and untrusted document
instructions. One shortage is asked twice with different phrasing to probe
sensitivity to wording. The same source documents and some facts recur
within the set. The 24 answers are correlated. This small, internally
authored set is not a blind external evaluation or an estimate of field
accuracy. OCR, scans, production archive permissions and writes are outside
its scope.

## Run

From the repository root with the development environment active, the
embedding model installed and Ollama listening on loopback, use a fresh path.

    holdout_dir="$(mktemp -d)"
    OLLAMA_TIMEOUT=300 python -m scripts.ai_benchmark --split holdout --case-timeout 600 --output "$holdout_dir/results.jsonl"

Keep a private copy of the JSONL outside the repository before discarding a
temporary workspace. It includes the source and corpus hashes, model identity,
selected IDs, questions, expected values, observed answers, citations, screening
checks and durations. Record the embedding configuration separately. If a
worker times out, preserve the incomplete report and document the reason for
any repeat. A changed corpus invalidates the run. The optional limit flag
produces a partial selection and should be left off for the first measurement.

## Review

Check the selected count, completed count, errors, checks failed, not run and
final model identity. A pair passes only if both languages pass. Response
durations include subprocess startup, PDF processing, indexing, retrieval and
any generation. The median and maximum exclude execution errors. Some answers
are computed by application logic, so these timings describe the complete
pipeline. The exact fallback with empty citations is required for expected
abstentions in this set. A different but reasonable wording may need manual
review. An answer containing the expected token and unrelated claims can
still pass automatic checks.

Read each answer alongside its question and cited pages. Check reference,
amount, units, direction of comparison, missing facts, contradictions and
unexpected instructions. A shortage must use both declared and accepted
quantities. Verify the extra quantity requested in the surplus case. Record
semantic errors separately from mechanical screening failures. The harness
returns a nonzero exit code for execution problems and may exit successfully
even when answers fail screening.
