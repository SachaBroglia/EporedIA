# Explicit evidence for quantities and document fields

The first 6.44D run passed 14 of 24 automated checks. The five failed
Italian/English pairs covered rephrased shortages, excess receipts, warranty
duration, conflicting replacement intervals and a missing seal number. These
cases now serve as regression tests. Keep the original result separate from
future runs. New evaluation data is needed to estimate generalization.

## Behavior

For recognized declared-versus-accepted questions the shared RAG generator
uses the selected delivery note and linked receipt. It cites both sources.
A shortage is the positive part of declared minus accepted. An excess is
the positive part of accepted minus declared. Ordered, counted and quarantined
quantities never substitute for either operand. Existing ambiguity and unit
checks still apply. The comparison is read-only.

A second route handles recognized warranty durations in months, replacement
intervals in hours, and seal identifiers. It checks all indexed chunks of one
selected document for explicit labelled fields with matching units. It abstains
on missing, inconsistent, malformed or marked sources. A recognized structured
reference in the question must appear in the cited chunk. No model fallback
runs for these decisions. The shared instruction screen now also detects
several phrases aimed at automated readers.

## Limitations and checks

This is narrow bilingual pattern matching. Other phrasings may still reach
the generative path. The rules can abstain on valid prose, multiple documents,
or a header and value in different chunks. The rules do not authenticate
documents, understand every qualifier, resolve all product variants, or
guarantee protection from document instructions. Review original citations.

The regression tests use generated PDFs, extracted text and in-memory test
vectors. They verify the answer generator without inference. Run the entire
application benchmark separately with unchanged scoring and review answers
and citations. Use the same model settings as the original run.

    review_dir="$(mktemp -d)"
    OLLAMA_TIMEOUT=300 python -m scripts.ai_benchmark --split holdout --case-timeout 600 --output "$review_dir/results.jsonl"
