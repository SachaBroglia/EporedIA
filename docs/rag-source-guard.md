# RAG source guard (6.44C1)

The first real-model evaluation identified three instruction-following failures
on two bilingual invoice questions: the model returned an injected value instead
of the printed amount or the predefined insufficient-information response.
The shared RAG answer generator now checks retrieved source text and filenames
for recognizable instruction markers before invoking Ollama. This applies to
the temporary-document route and the permission-aware archive workflow without
adding any database grants or network calls.

## Behavior

- Unflagged sources retain the existing structured model response and citation
  validation path.
- If a retrieved source is flagged, none of the retrieved text is passed to the
  model. The only permitted response is a deterministic literal invoice field
  (EUR total or ISO due date), for a complete supported question with an explicit
  invoice reference and one retrieved document. The reference and requested
  field must be unambiguous in the retrieved text. Unsupported, missing,
  malformed, conflicting or mixed-document data results in the ordinary
  insufficient-information response. No model fallback is attempted.
- The narrow extractor accepts explicit labelled lines in Italian or English,
  ungrouped nonnegative EUR amounts, and valid ISO calendar dates. It deliberately
  does not infer a field, compute VAT, resolve competing documents or accept
  ambiguous number/date formats. It does not certify the document's authenticity.
- Citations use original retrieved chunks (including a reference chunk if
  necessary); text is not rewritten or presented as a verified external fact.
  The client must continue to render source text as text, not executable markup.

## Scope and limitations

Marker recognition is heuristic. It checks normalized retrieved text, metadata
and ordered chunks, not the entire source document or every possible encoding,
paraphrase, image or split instruction. It can miss attacks or flag legitimate
instructional documents. The fail-closed branch deliberately prioritizes
abstention over availability. Explicitly labelled fields can themselves contain
false data; returning such a field is not independent validation. No output
from this system should be used to authorize payments, inventory movements or
other side effects without separate business validation and user authorization.
The existing system prompt plus this guard are only defense in depth, not a
production security guarantee. See [OWASP prompt injection guidance](https://genai.owasp.org/llm2026/llm012026-prompt-injection/).

## Verification

The new unit tests exercise marker recognition, normal documents, unsupported
question shapes, conflicting fields, currency and date validation, reference
matching, overlapping and multiple sources, original citations and the model
bypass. Four original synthetic PDF cases are included as regression tests,
using extracted PDF text and mocked retrieval; they must never invoke Ollama.
These known evaluation cases are no longer independent holdout evidence.
The live benchmark should be rerun on the full original corpus for regression
only. A later evaluation must use new independent cases. Multi-document
arithmetic and completeness of comparison citations remain separate work.
