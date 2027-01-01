# Archive index performance (6.45A)

Archive questions currently verify the encrypted original and reconstruct an
in-memory index on each request. Extraction, chunking and embedding are
repeated even when the version selection is unchanged.

This step separates extraction from index construction without changing the
authorization, verified byte reads, evidence checks or question workflow.
It does not add a cache or persistent storage yet.

## Repeatable baseline

With the development environment active, the database dependencies installed
and the configured Ollama embedding model running on loopback:

    report_dir="$(mktemp -d "$HOME/eporedia-index.XXXXXX")"
    python -m scripts.archive_index_benchmark --repetitions 3 --output "$report_dir/baseline.json"

The workload uses only existing synthetic text PDFs: a two-page invoice and
a delivery note/receipt pair. Each iteration repeats extraction and index
construction, discarding the index after measurement. The first run of each
workload is reported separately from the median of subsequent repetitions.
The first run is not guaranteed to be cold.

The report records page and chunk counts, vector dimensions, extraction
time, index construction time (including chunking and embeddings), combined
time, embedding model identity and file hashes. It is not a full end-to-end
latency measurement: encrypted storage I/O, authorization, query embedding,
generation, OCR-heavy workloads and concurrent requests are not measured.
No real business files are read or stored. The benchmark is manual and should
not be counted as part of the CI suite.

## Next step

Reuse prepared indexes only after normal authorization and verified reads.
Bind any reuse to the tenant, version, original digest and processing/model
identity; limit memory and expiry, recheck permissions and protect derived
text and vectors as sensitive content. Never reuse generated answers as
document evidence. Persistent encrypted indexes need an explicit lifecycle
and recovery design.


## Baseline results — 2027-01-01

Model: qwen3-embedding:0.6b, Ollama 0.40.21.
Three repetitions per workload.

| Workload | Median extraction | Median indexing | Median total |
|---|---:|---:|---:|
| Invoice | 1.93 ms | 1685.61 ms | 1687.54 ms |
| Delivery comparison | 2.11 ms | 1208.42 ms | 1210.53 ms |

Index construction accounts for approximately 99.8% of the measured time.
These measurements precede the import-formatting correction.
They exclude answer generation and authorization latency.
