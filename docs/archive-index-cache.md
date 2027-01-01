# Archive index reuse (6.45B)

The protected archive question route can retain a prepared index and its page
evidence in memory. Questions still read and verify all encrypted originals,
resolve the same authorization decisions, generate a fresh answer and validate
its evidence. Temporary uploads and the unprotected RAG endpoint are unchanged.

## Enable in a private development service

The feature is off by default. Set `EPOREDIA_ARCHIVE_INDEX_CACHE=1` in the
protected business service environment alongside its existing archive AI
configuration, then restart that service. Keep the existing private listeners,
authentication and tenant isolation. Unset the variable and restart to disable
the cache. No database migration or archive file conversion is required.

## Isolation and invalidation

- The cache belongs to one protected application instance. Its key contains
  the session company-selection context, requested site scope, the ordered
  full authorization decisions (user, company, permissions revision,
  document/version, site, content type, size and original SHA-256 digest),
  and the embedding service origin, model tag, model digest and Ollama version.
- Authorization and integrity checks still run before accessing the cache;
  decisions are rechecked before generation and before returning a result.
  A cache hit cannot authorize access or substitute for a verified original.
- Only a successful index and page evidence can be reused. No question,
  answer, token, or original file bytes are cached. Page evidence is copied
  into read-only mappings. The index is used by the existing read-only
  retrieval code.
- Model identity is checked via bounded metadata requests to a literal
  loopback HTTP address, without proxies or redirects for those requests.
  If identity cannot be established at the start, the request uses the
  existing uncached path. If an identity used by the cache changes or cannot
  be verified during the request, the cache is cleared and the reply refused.
  This detects observed changes; it cannot detect arbitrary changes and
  rollbacks between checks. Run a trusted, stable Ollama instance and restart
  the business service after changes to extraction, OCR or embedding setup.

## Limits and retention

Each worker has at most eight entries and a conservative estimated retained
data budget of 16 MiB. Absolute expiry is 180 seconds from insertion; hits
do not extend it. Expired entries cannot be reused, and a 15-second sweep
releases expired references during the application lifespan. Least-recently-used
entries are evicted when the count or estimated budget is exceeded. Shutdown
clears the cache. Larger entries proceed uncached. Concurrent misses may rebuild
the same index independently, within existing request admission limits.

The budget is an estimate for retained cache data, not a bound on process RSS
or in-flight document processing. Clearing Python references is not secure
memory erasure. Extracted text and vectors are sensitive plaintext in process
memory, including until eviction after a permission change. No cache payload
is written to disk by this component. Disk-backed or shared indexes, explicit
purge on revocation, swap and crash-dump controls require separate design.
Only use synthetic documents during development.

## Verification

Run the Python unit and PostgreSQL integration suites. Integration tests verify
repeat hits, fresh generation, corrupt originals, revoked permissions and
sessions, changed site scope and embedding model, unavailable identity and
the default disabled path. The earlier indexing benchmark is a baseline;
measure the actual warm cache path separately before asserting a latency gain.

## Authenticated regression and live model checks (6.45D)

The regular PostgreSQL suite uses real committed, disposable tenant schemas,
separate restricted runtime credentials, encrypted temporary originals and
HTTP requests carrying actual server-side sessions. The cache security tests
use deterministic index and answer substitutes to make failures reproducible
without a model in CI.

The additional opt-in lab uses the same restricted database/session and
storage paths with real synthetic PDF extraction, index creation, embeddings,
retrieval and answer generation. It checks both an invoice with different
Italian and English questions and a two-document DDT comparison, including
expected values, version-bound evidence, fresh generation, repeat cache hits,
verified reads and audit records. After a successful hit it tests obsolete
contexts, cross-company access and revoked sessions. These checks do not
launch a browser or Keycloak; the sessions originate from verified synthetic
identities in the test fixture.

With the configured local Ollama service already running and its models
installed, execute:

```bash
OLLAMA_EMBEDDING_TIMEOUT=300 OLLAMA_TIMEOUT=300 \
  bash scripts/dev_database.sh cache-live
```

Only the dedicated test database, synthetic corpus and temporary encrypted
storage are used for the live checks. The usual development database
initialization and migration verification from the existing script still run.
The live tests are not collected in normal CI and do not activate caching for
any deployed service. A missing model, unexpected answer or missed cache hit
fails the lab rather than silently switching to mocked answers.

### Live validation — 2027-01-01

Both authenticated live checks passed in 80.34 seconds:
invoice analysis and delivery comparison.

On the memory-constrained development machine, Ollama
required OLLAMA_MAX_LOADED_MODELS=1 and OLLAMA_NUM_PARALLEL=1.
No application security controls were weakened.
