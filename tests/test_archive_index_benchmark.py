from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from scripts import archive_index_benchmark as benchmark
from scripts.ai_eval import load_holdout


def test_synthetic_workloads_are_fixed():
    workloads = benchmark.synthetic_workloads(load_holdout())
    assert tuple(workloads) == ("invoice", "delivery_comparison")
    assert [name for name, _ in workloads["invoice"]] == ["saldo.pdf"]
    assert [name for name, _ in workloads["delivery_comparison"]] == [
        "note.pdf",
        "receipt.pdf",
    ]
    assert all(
        data.startswith(b"%PDF-") for files in workloads.values() for _, data in files
    )


@pytest.mark.parametrize("repetitions", [0, 1, 6, True, 2.0, "3"])
def test_invalid_repetition_count(repetitions):
    with pytest.raises(ValueError):
        benchmark.measure([], repetitions=repetitions, extract=Mock(), build=Mock())


def test_measurement_repeats_both_stages_and_excludes_first_from_median():
    files = (("test.pdf", b"fixture"),)
    events = []

    def extract(received):
        assert received == files
        events.append("extract")
        return ["source"], {"test.pdf": {1: "A", 2: "B"}}

    def build(sources):
        assert sources == ["source"]
        events.append("build")
        return SimpleNamespace(size=4, dimension=3)

    clock = iter([0, 100, 700, 1000, 1100, 1300, 2000, 2200, 2800])
    report = benchmark.measure(
        files,
        repetitions=3,
        extract=extract,
        build=build,
        clock=lambda: next(clock) * 1_000_000,
    )
    assert events == ["extract", "build"] * 3
    assert report["runs"][0] == {
        "extraction_ms": 100,
        "index_ms": 600,
        "total_ms": 700,
        "pages": 2,
        "chunks": 4,
        "dimension": 3,
    }
    assert report["repeat_median_ms"] == {
        "extraction_ms": 150,
        "index_ms": 400,
        "total_ms": 550,
    }


def test_extraction_failure_prevents_indexing():
    build = Mock()
    with pytest.raises(ValueError):
        benchmark.measure(
            (),
            repetitions=2,
            extract=Mock(side_effect=ValueError),
            build=build,
        )
    build.assert_not_called()


@pytest.mark.parametrize(
    "tag,expected", [("test", "test:latest"), ("test:v1", "test:v1")]
)
def test_embedding_identity_uses_embedding_model(monkeypatch, tag, expected):
    identity = Mock(return_value={"model": expected})
    monkeypatch.setattr(benchmark, "model_identity", identity)
    client = SimpleNamespace(OLLAMA_URL="http://127.0.0.1:11434", EMBEDDING_MODEL=tag)
    assert benchmark.embedding_identity(client) == {"model": expected}
    identity.assert_called_once_with("http://127.0.0.1:11434/api/generate", expected)


@pytest.mark.parametrize("changed", [False, True])
def test_report_checks_model_identity_at_end(monkeypatch, changed):
    metadata = {"model": "embed:v1", "digest": "one", "ollama_version": "test"}
    finish = {**metadata, "digest": "two" if changed else "one"}
    monkeypatch.setattr(
        benchmark, "embedding_identity", Mock(side_effect=[metadata, finish])
    )
    monkeypatch.setattr(benchmark, "source_digest", lambda: "source")
    fake = Mock(return_value={"runs": []})
    monkeypatch.setattr(benchmark, "measure", fake)
    args = {"client": object(), "extract": Mock(), "build": Mock()}
    if changed:
        with pytest.raises(RuntimeError):
            benchmark.create_report(2, **args)
    else:
        report = benchmark.create_report(2, **args)
        assert report["embedding_digest"] == "one"
        assert set(report["workloads"]) == set(benchmark.WORKLOADS)
    assert fake.call_count == 2
