"""Measure repeated archive index construction on fixed synthetic PDFs."""

import argparse
import hashlib
import json
from pathlib import Path
from statistics import median
from time import perf_counter_ns

from scripts.ai_benchmark import model_identity, source_digest
from scripts.ai_eval import HOLDOUT, fixture_pdf, load_holdout

WORKLOADS = {
    "invoice": ("saldo",),
    "delivery_comparison": ("note", "receipt"),
}


def synthetic_workloads(corpus):
    """Use only the versioned benchmark documents, not uploaded files."""
    return {
        label: tuple(
            (
                corpus["documents"][key]["filename"],
                fixture_pdf(corpus["documents"][key]["pages"]),
            )
            for key in keys
        )
        for label, keys in WORKLOADS.items()
    }


def measure(files, *, repetitions, extract, build, clock=perf_counter_ns):
    """Exercise the same extraction and index construction on each iteration."""
    if type(repetitions) is not int or not 2 <= repetitions <= 5:
        raise ValueError("Choose between two and five repetitions.")
    rows = []
    for _ in range(repetitions):
        start = clock()
        sources, pages = extract(files)
        extracted = clock()
        index = build(sources)
        indexed = clock()
        rows.append(
            {
                "extraction_ms": (extracted - start) / 1_000_000,
                "index_ms": (indexed - extracted) / 1_000_000,
                "total_ms": (indexed - start) / 1_000_000,
                "pages": sum(len(items) for items in pages.values()),
                "chunks": index.size,
                "dimension": index.dimension,
            }
        )
        del sources, pages, index
    return {
        "runs": rows,
        "repeat_median_ms": {
            field: median(row[field] for row in rows[1:])
            for field in ("extraction_ms", "index_ms", "total_ms")
        },
    }


def embedding_identity(client):
    model = client.EMBEDDING_MODEL
    tag = model if ":" in model.rsplit("/", 1)[-1] else model + ":latest"
    # The existing helper reads only version/tags from an explicit loopback URL.
    return model_identity(client.OLLAMA_URL + "/api/generate", tag)


def create_report(repetitions, *, client, extract, build):
    before = embedding_identity(client)
    corpus_digest = hashlib.sha256(HOLDOUT.read_bytes()).hexdigest()
    code_digest = source_digest()
    workloads = synthetic_workloads(load_holdout())
    results = {
        label: measure(files, repetitions=repetitions, extract=extract, build=build)
        for label, files in workloads.items()
    }
    if (
        embedding_identity(client) != before
        or hashlib.sha256(HOLDOUT.read_bytes()).hexdigest() != corpus_digest
        or source_digest() != code_digest
    ):
        raise RuntimeError("The model, source or corpus changed during measurement.")
    return {
        "schema": 1,
        "embedding_model": before["model"],
        "embedding_digest": before["digest"],
        "ollama_version": before["ollama_version"],
        "corpus_sha256": corpus_digest,
        "source_sha256": code_digest,
        "benchmark_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "repetitions": repetitions,
        "workloads": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repetitions", type=int, default=3, choices=range(2, 6))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        print("Report already exists. Choose a fresh path.")
        return 2

    from fastapi import HTTPException

    from backend.app.ai import embedding_client
    from backend.app.archive.ask import _extract
    from backend.app.rag.document_indexer import build_document_index

    try:
        report = create_report(
            args.repetitions,
            client=embedding_client,
            extract=_extract,
            build=build_document_index,
        )
        with args.output.open("x", encoding="utf-8") as stream:
            json.dump(report, stream, indent=2, allow_nan=False)
            stream.write("\n")
    except (RuntimeError, ValueError, OSError, HTTPException):
        print("Index measurement failed. No successful report was produced.")
        return 1

    print(json.dumps(report, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
