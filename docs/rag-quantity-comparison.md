# Deterministic delivery quantity comparison (6.44C2)

The initial RAG benchmark found an incorrect English shortage answer and an
Italian answer with incomplete evidence. For supported Italian and English
shortage questions, the shared generator now performs the calculation using
Python, before semantic retrieval or text generation.

## Supported operation

Compare a declared delivery-note quantity with an accepted receipt quantity
for the same explicit delivery-note reference. If the question does not name
a delivery note, there must be exactly one unambiguous reference in the
selected indexed documents. The supported question templates and a conservative
recognition of other declared/accepted shortage requests are in
`backend/app/rag/quantity_comparison.py`. Recognized but unsupported comparison
requests return insufficient information, rather than fall back to model
arithmetic. Other RAG questions retain their ordinary processing path.

- Inspect the already authorized in-memory index, not only the top semantic
  matches. No new document fetch, query embedding or model generation occurs
  during this comparison. The normal document indexing step still uses embeddings.
- Require two distinct documents: one explicit delivery-note declaration
  (`Delivery note`, `DDT`) and one explicit linked receipt
  (`Reference delivery note`, `Riferimento DDT`). Reject duplicate or
  conflicting candidates, malformed references, and flagged selected documents.
- Require one clearly labelled declared and one accepted quantity (`Declared
  quantity`, `Quantità dichiarata`, `Accepted quantity`, `Quantità accettata`).
  Both must be nonnegative bounded whole-unit counts; `units`, `pieces`, `pcs`,
  `unità` and `pezzi` represent whole units. No decimal, grouped, signed,
  approximate or incompatible units; no conversion or inferred quantity.
  Counted and ordered quantities are not substituted for the accepted quantity.
- Require both the reference and the corresponding quantity in each cited
  original chunk. Repeated quantity labels, even if equal, are ambiguous
  (they may describe separate lines); no summation, deduplication guesses or
  reconstructed evidence. If both documents contain a single product code,
  the codes must match; multiple product codes within a document are rejected.
- Missing units = `max(declared - accepted, 0)`. If acceptance exceeds the
  declaration, report zero missing plus the excess. Preserve both original
  citations in declaration/receipt order, including identifiers, pages and
  text. A score of `0.0` is a neutral compatibility value for exact selection,
  not a measured cosine similarity or a confidence estimate.

## Scope

This intentionally narrow operation reports what the selected documents state.
It is not proof of actual arrival, authenticity or correct inventory. A DDT
number is not a globally unique business identifier; supplier, order, lot,
line-item and version reconciliation, conversions, partial receipts and
human-approved inventory transactions belong in the future inventory workflow.
Unsupported layouts or split/repeated fields (including overlapping chunks)
may therefore return insufficient information. Other unrecognized free-form
questions may still use the generative RAG path. This feature is not a general
calculator or a write-capable business operation; no new permissions, tables,
stock movements or external calls are introduced.

## Verification

Unit tests exercise alternative references, ambiguous documents, exact integer
arithmetic including zero and excess, malformed values, document markers,
product mismatch, citation integrity, complete-index selection and no model
fallback. Two known benchmark PDF cases are included as regression tests with
real PDF text extraction and an in-memory vector store built with test vectors.
The original benchmark is now regression evidence, not an independent holdout.
Rerun the full benchmark to check live application integration before extending
the independent evaluation corpus.
