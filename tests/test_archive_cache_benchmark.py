import pytest

from scripts.archive_cache_benchmark import compare, digest_json, measure


def sample(build=1, documents=1):
    return {
        "index_builds": build,
        "verified_reads": documents,
        "authorization_calls": documents * (documents + 3),
        "generation_probes": 1,
    }


def run(samples, *, cached=False, documents=1, ticks=(0, 10, 10, 30, 30, 70)):
    rows = iter(samples)
    return measure(
        lambda: next(rows),
        repetitions=3,
        cached=cached,
        documents=documents,
        clock=iter(ticks).__next__,
    )


@pytest.mark.parametrize("documents", [1, 2])
@pytest.mark.parametrize("cached", [False, True])
def test_valid_samples(documents, cached):
    output, signature = run(
        [(sample(int(i == 0 or not cached), documents), "same") for i in range(3)],
        cached=cached,
        documents=documents,
    )
    assert signature == "same"
    assert output["repeat_median_ms"] == pytest.approx(30 / 1_000_000)
    assert sum(row["index_builds"] for row in output["runs"]) == (1 if cached else 3)


@pytest.mark.parametrize(
    "field,value",
    [
        ("index_builds", 0),
        ("index_builds", 2),
        ("verified_reads", 0),
        ("verified_reads", 2),
        ("authorization_calls", 3),
        ("authorization_calls", 5),
        ("generation_probes", 0),
        ("generation_probes", 2),
    ],
)
def test_missing_or_unexpected_work_rejected(field, value):
    counts = sample()
    counts[field] = value
    with pytest.raises(RuntimeError, match="work counts"):
        run([(counts, "same")] * 3)


def test_cache_must_actually_hit():
    with pytest.raises(RuntimeError, match="work counts"):
        run([(sample(), "same")] * 3, cached=True)


def test_changed_result_rejected():
    with pytest.raises(RuntimeError, match="changed"):
        run([(sample(), "same"), (sample(), "different")])


def test_missing_signature_rejected():
    with pytest.raises(RuntimeError, match="changed"):
        run([(sample(), None)])


@pytest.mark.parametrize("repetitions", [True, 1, 6])
def test_invalid_repetition_count(repetitions):
    with pytest.raises(ValueError):
        measure(lambda: None, repetitions=repetitions, cached=False, documents=1)


@pytest.mark.parametrize("documents", [0, 3, True])
def test_invalid_document_count(documents):
    with pytest.raises(ValueError):
        measure(lambda: None, repetitions=3, cached=False, documents=documents)


def test_invalid_clock_rejected():
    with pytest.raises(RuntimeError, match="timing"):
        run([(sample(), "same")], ticks=(10, 10))


def test_comparison_reports_speedup_and_reduction():
    output = compare({"repeat_median_ms": 100}, {"repeat_median_ms": 20})
    assert output["repeat_speedup"] == 5
    assert output["repeat_reduction_percent"] == 80


def test_comparison_does_not_hide_slowdown():
    output = compare({"repeat_median_ms": 100}, {"repeat_median_ms": 120})
    assert output["repeat_speedup"] < 1
    assert output["repeat_reduction_percent"] == -20


@pytest.mark.parametrize("baseline,cached", [(0, 1), (1, 0), (-1, 1)])
def test_comparison_rejects_invalid_medians(baseline, cached):
    with pytest.raises(ValueError):
        compare({"repeat_median_ms": baseline}, {"repeat_median_ms": cached})


def test_stable_digest():
    assert digest_json({"a": 1, "b": 2}) == digest_json({"b": 2, "a": 1})
    assert digest_json({"a": 1}) != digest_json({"a": 2})
