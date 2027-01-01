"""Measure archive index reuse on synthetic encrypted PDFs; no database required."""

import argparse
import hashlib
import json
import secrets
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from scripts.ai_benchmark import source_digest
from scripts.ai_eval import HOLDOUT, load_holdout
from scripts.archive_index_benchmark import synthetic_workloads


def measure(invoke, *, repetitions, cached, documents, clock=perf_counter_ns):
    """Require actual rebuilds/hits and the same verified result in every run."""
    if type(repetitions) is not int or not 2 <= repetitions <= 5:
        raise ValueError("Choose between two and five repetitions.")
    if type(documents) is not int or documents not in (1, 2):
        raise ValueError("Choose one or two synthetic documents.")

    runs = []
    reference = None
    for iteration in range(repetitions):
        start = clock()
        counts, signature = invoke()
        elapsed = clock() - start
        expected = {
            "index_builds": int(not cached or iteration == 0),
            "verified_reads": documents,
            "authorization_calls": documents * (documents + 3),
            "generation_probes": 1,
        }
        if counts != expected:
            raise RuntimeError("Unexpected archive work counts.")
        if not signature or (reference is not None and signature != reference):
            raise RuntimeError("Archive index or projected response changed.")
        if elapsed <= 0:
            raise RuntimeError("Invalid benchmark timing.")
        reference = signature
        runs.append({"elapsed_ms": elapsed / 1_000_000, **counts})

    return {
        "runs": runs,
        "repeat_median_ms": median(row["elapsed_ms"] for row in runs[1:]),
    }, reference


def compare(disabled, enabled):
    baseline = disabled["repeat_median_ms"]
    cached = enabled["repeat_median_ms"]
    if baseline <= 0 or cached <= 0:
        raise ValueError("Invalid benchmark medians.")
    return {
        "disabled": disabled,
        "enabled": enabled,
        "repeat_speedup": baseline / cached,
        "repeat_reduction_percent": 100 * (baseline - cached) / baseline,
    }


def digest_json(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def measure_workload(files, repetitions, *, identity):
    # Database dependencies are optional in the unit-test environment.
    from backend.app.archive import ask
    from backend.app.archive.download import DownloadDecision
    from backend.app.archive.index_cache import ArchiveIndexCache
    from backend.app.archive.storage import ArchiveObject, LocalArchiveStore

    company, user, revision, context, site, key_id = (uuid4() for _ in range(6))
    engine, token = object(), object()
    with TemporaryDirectory(prefix="eporedia-cache-") as directory:
        store = LocalArchiveStore(
            Path(directory), keys={key_id: secrets.token_bytes(32)}, active_key=key_id
        )
        decisions = {}
        for _, content in files:
            document, version = uuid4(), uuid4()
            info = store.put(ArchiveObject(company, version), content)
            decisions[document, version] = DownloadDecision(
                user=user,
                company=company,
                revision=revision,
                document=document,
                version=version,
                site=site,
                content_type="application/pdf",
                content=info,
            )
        question = ask.ArchiveQuestion("Synthetic cache probe", "en", tuple(decisions))
        original_index = ask._index
        original_read = ask.verified_bytes
        counts = {}
        signatures = []

        def authorize(db, session, ctx, location, doc, ver, *, for_question):
            if (
                db is not engine
                or session is not token
                or ctx != context
                or location != site
                or not for_question
            ):
                raise RuntimeError("Unexpected synthetic authorization context.")
            counts["authorization_calls"] += 1
            return decisions[doc, ver]

        def index(items):
            counts["index_builds"] += 1
            return original_index(items)

        def read(storage, decision):
            counts["verified_reads"] += 1
            return original_read(storage, decision)

        def probe(vector_store, request):
            if request != question:
                raise RuntimeError("Unexpected synthetic question.")
            counts["generation_probes"] += 1
            entries = vector_store.entries
            signatures.append(
                digest_json(
                    [
                        vector_store.embedding_model,
                        vector_store.dimension,
                        [
                            [
                                item.document_id,
                                item.chunk.filename,
                                item.chunk.page_number,
                                item.chunk.chunk_index,
                                item.chunk.text,
                            ]
                            for item in entries
                        ],
                    ]
                )
            )
            # Exercise the real citation projection without calling the LLM.
            first = entries[0].chunk
            return SimpleNamespace(
                answer="Synthetic probe",
                insufficient_information=False,
                citations=[
                    SimpleNamespace(
                        filename=first.filename,
                        page_number=first.page_number,
                        source_id="S1",
                        text=first.text,
                    )
                ],
            )

        def run(cache):
            def invoke():
                counts.clear()
                counts.update(
                    index_builds=0,
                    verified_reads=0,
                    authorization_calls=0,
                    generation_probes=0,
                )
                signatures.clear()
                reply = ask.ask_archive(
                    engine, store, token, context, site, question, cache=cache
                )
                if len(signatures) != 1:
                    raise RuntimeError("Missing or repeated generation probe.")
                return dict(counts), (signatures[0], digest_json(reply))

            result = measure(
                invoke,
                repetitions=repetitions,
                cached=cache is not None,
                documents=len(files),
            )
            if ask.embedding_identity() != identity:
                raise RuntimeError("Embedding identity changed during measurement.")
            return result

        # Patches exist only in this isolated CLI process. No real session or DB.
        with (
            patch.object(ask, "version_decision", authorize),
            patch.object(ask, "verified_bytes", read),
            patch.object(ask, "_index", index),
            patch.object(ask, "_generate", probe),
        ):
            disabled, baseline_signature = run(None)
            cached = ArchiveIndexCache()
            try:
                enabled, cached_signature = run(cached)
            finally:
                cached.clear()
        if baseline_signature != cached_signature:
            raise RuntimeError("Cached and uncached results differ.")
        return compare(disabled, enabled)


def create_report(repetitions):
    from backend.app.archive.index_cache import embedding_identity

    identity = embedding_identity()
    if identity is None:
        raise RuntimeError("A verified local embedding identity is required.")
    corpus_digest = hashlib.sha256(HOLDOUT.read_bytes()).hexdigest()
    code_digest = source_digest()
    workloads = synthetic_workloads(load_holdout())
    results = {
        label: measure_workload(files, repetitions, identity=identity)
        for label, files in workloads.items()
    }
    if (
        embedding_identity() != identity
        or hashlib.sha256(HOLDOUT.read_bytes()).hexdigest() != corpus_digest
        or source_digest() != code_digest
    ):
        raise RuntimeError("Model, source or corpus changed during measurement.")
    return {
        "schema": 1,
        "scope": "real encrypted reads and index construction; simulated authorization and generation",
        "embedding_model": identity.tag,
        "embedding_digest": identity.digest,
        "ollama_version": identity.version,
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

    from backend.app.archive.ingress import UploadInputError
    from backend.app.archive.storage import ArchiveStorageError

    try:
        report = create_report(args.repetitions)
        serialized = json.dumps(report, indent=2, allow_nan=False)
        with args.output.open("x", encoding="utf-8") as stream:
            stream.write(serialized + "\n")
    except (RuntimeError, ValueError, OSError, UploadInputError, ArchiveStorageError):
        print("Cache measurement failed. No successful report was produced.")
        return 1
    print(serialized)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
