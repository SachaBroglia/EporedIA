# Archive index cache benchmark

Run from the repository root in an isolated Linux development environment, with
the database Python dependencies installed and the configured local Ollama
embedding service available. No database connection or real company is needed.

```bash
report_dir="$(mktemp -d "$HOME/eporedia-cache.XXXXXX")"
OLLAMA_EMBEDDING_TIMEOUT=300 python -m scripts.archive_cache_benchmark \
  --repetitions 3 --output "$report_dir/results.json"
```

This benchmark uses the same fixed invoice and delivery comparison PDFs as
the index baseline benchmark. It creates a private temporary encrypted archive
with an ephemeral key and artificial company, session and document identifiers.
The temporary archive is removed when the workload finishes.

Each workload runs first with caching disabled, then with a fresh cache using
the production limits. Both paths use the actual archive question service,
local encrypted storage, verification of original bytes, extraction,
embedding and index construction whenever a rebuild is necessary. Cache
identity checks are real. Authorization is deliberately simulated, and the
generation stage is replaced by a deterministic citation probe: the benchmark
does not measure PostgreSQL, retrieval/query embedding, LLM generation,
HTTP or browser latency. Do not compare the absolute elapsed times directly
with the extraction-only/index-only baseline.

The report records every request, verified reads, authorization calls,
index builds and generation probe executions. It rejects missing reads,
unexpected rebuilds, differing chunk metadata/text or projected responses,
and changed embedding identity. It does not assert numerical equality of
floating-point embeddings across separate model calls.

The first request of each mode is reported but excluded from the repeat
median. Compare the remaining requests, the speedup ratio and percentage
reduction, including negative reductions if cache reuse is slower. These
are small sequential synthetic workloads, not a concurrency or production
capacity test. Model warmup, CPU load and system scheduling may affect timing.

No real document text, credentials, or archive keys are written to the
report. The production cache remains disabled by default regardless of
the result of this measurement.

## Measured results — 2027-01-01

Local Qwen3 embedding 0.6B, Ollama 0.40.21.
Three repetitions per mode, excluding the first from repeat medians.

| Workload | Disabled | Enabled | Speedup | Reduction |
|---|---:|---:|---:|---:|
| Invoice | 1877.39 ms | 141.70 ms | 13.25x | 92.45% |
| Delivery comparison | 1296.37 ms | 133.33 ms | 9.72x | 89.72% |

All expected index builds, verified reads and simulated
authorization and generation checks passed.
