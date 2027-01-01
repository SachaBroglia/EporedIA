from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from backend.app.archive.index_cache import (
    ArchiveIndexCache,
    EmbeddingIdentity,
    IndexKey,
    _estimated_bytes,
    embedding_identity,
)
from backend.app.archive.storage import ContentInfo
from backend.app.documents.text_chunker import TextChunk
from backend.app.rag.vector_store import InMemoryVectorStore, VectorEntry


@dataclass(frozen=True, slots=True)
class DecisionFixture:
    """Match the immutable key fields without requiring PostgreSQL dependencies."""

    user: UUID
    company: UUID
    revision: UUID
    document: UUID
    version: UUID
    site: UUID | None
    content_type: str
    content: ContentInfo

    @property
    def filename(self):
        return f"document-{self.version}.pdf"


@pytest.fixture
def key():
    decision = DecisionFixture(
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
        "application/pdf",
        ContentInfo(32, b"a" * 32),
    )
    return IndexKey(
        uuid4(),
        None,
        (decision,),
        EmbeddingIdentity("http://127.0.0.1:11434", "embed:v1", "a" * 64, "1"),
    )


@pytest.fixture
def value(key):
    filename = key.decisions[0].filename
    chunk = TextChunk(filename, 1, 1, 0, 4, "test")
    index = InMemoryVectorStore([VectorEntry("digest", chunk, (1.0, 0.0))], "embed:v1")
    return index, {filename: {1: "test"}}


@pytest.mark.parametrize(
    "change",
    [
        "user",
        "company",
        "revision",
        "document",
        "version",
        "site",
        "content",
        "content_type",
        "context",
        "scope",
        "model",
        "model_origin",
        "model_version",
        "model_tag",
        "selection",
    ],
)
def test_key_partitions_every_security_and_processing_field(key, value, change):
    cache = ArchiveIndexCache()
    assert cache.put(key, *value)
    decision = key.decisions[0]
    if change == "content":
        other = replace(
            key, decisions=(replace(decision, content=ContentInfo(32, b"b" * 32)),)
        )
    elif change == "content_type":
        other = replace(key, decisions=(replace(decision, content_type="image/png"),))
    elif change == "context":
        other = replace(key, context=uuid4())
    elif change == "scope":
        other = replace(key, site=uuid4())
    elif change == "model":
        other = replace(key, model=replace(key.model, digest="b" * 64))
    elif change == "model_origin":
        other = replace(key, model=replace(key.model, origin="http://127.0.0.1:9999"))
    elif change == "model_version":
        other = replace(key, model=replace(key.model, version="2"))
    elif change == "model_tag":
        other = replace(key, model=replace(key.model, tag="embed:v2"))
    elif change == "selection":
        other = replace(key, decisions=(decision, replace(decision, version=uuid4())))
    else:
        other = replace(key, decisions=(replace(decision, **{change: uuid4()}),))
    assert cache.get(other) is None
    assert cache.get(key)[0] is value[0]


def test_order_of_documents_is_preserved(key, value):
    pair = replace(
        key, decisions=(key.decisions[0], replace(key.decisions[0], version=uuid4()))
    )
    cache = ArchiveIndexCache()
    cache.put(pair, *value)
    assert cache.get(replace(pair, decisions=pair.decisions[::-1])) is None


def test_ttl_is_absolute_and_hit_does_not_extend_it(key, value):
    now = [0]
    cache = ArchiveIndexCache(ttl=10, clock=lambda: now[0])
    cache.put(key, *value)
    now[0] = 9
    assert cache.get(key) is not None
    now[0] = 10
    assert cache.get(key) is None


def test_prune_removes_expired_entries_without_a_lookup(key, value):
    now = [0]
    cache = ArchiveIndexCache(ttl=10, clock=lambda: now[0])
    cache.put(key, *value)
    now[0] = 10
    cache.prune()
    assert cache._bytes == 0
    assert not cache._items


def test_lru_retains_recently_used_entry(key, value):
    b = replace(key, context=uuid4())
    c = replace(key, context=uuid4())
    cache = ArchiveIndexCache(max_entries=2)
    for k in (key, b):
        cache.put(k, *value)
    cache.get(key)
    cache.put(c, *value)
    assert cache.get(b) is None
    assert cache.get(key) is not None
    assert cache.get(c) is not None


def test_byte_budget_evicts_old_entries(key, value):
    budget = _estimated_bytes(*value)
    cache = ArchiveIndexCache(max_bytes=budget)
    other = replace(key, context=uuid4())
    cache.put(key, *value)
    cache.put(other, *value)
    assert cache.get(key) is None
    assert cache.get(other) is not None
    assert cache._bytes == budget


def test_oversized_index_is_not_retained(key, value):
    cache = ArchiveIndexCache(max_bytes=_estimated_bytes(*value) - 1)
    assert not cache.put(key, *value)
    assert cache.get(key) is None


def test_replacing_entry_does_not_double_count_budget(key, value):
    budget = _estimated_bytes(*value)
    cache = ArchiveIndexCache(max_bytes=budget)
    for _ in range(3):
        assert cache.put(key, *value)
    assert cache._bytes == budget


def test_clear_releases_all_cache_entries(key, value):
    cache = ArchiveIndexCache()
    cache.put(key, *value)
    cache.clear()
    assert cache.get(key) is None and cache._bytes == 0


def test_cached_page_evidence_is_copied_and_read_only(key, value):
    cache = ArchiveIndexCache()
    index, pages = value
    filename = next(iter(pages))
    cache.put(key, index, pages)
    pages[filename][1] = "changed"
    _, cached = cache.get(key)
    assert cached[filename][1] == "test"
    with pytest.raises(TypeError):
        cached[filename][1] = "changed"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"ttl": 0},
        {"max_entries": 0},
        {"max_bytes": 0},
        {"ttl": True},
    ],
)
def test_invalid_cache_limits(kwargs):
    with pytest.raises(ValueError):
        ArchiveIndexCache(**kwargs)


def metadata(origin, path):
    return (
        {"models": [{"name": "embed:latest", "digest": "a" * 64}]}
        if path == "/api/tags"
        else {"version": "0.40.21"}
    )


@pytest.mark.parametrize("origin", ["http://127.0.0.1:11434", "http://[::1]:11434"])
def test_embedding_identity_uses_exact_tag_and_digest(origin):
    client = SimpleNamespace(OLLAMA_URL=origin, EMBEDDING_MODEL="embed")
    assert embedding_identity(client=client, get=metadata) == EmbeddingIdentity(
        origin, "embed:latest", "a" * 64, "0.40.21"
    )


@pytest.mark.parametrize(
    "origin",
    [
        "https://127.0.0.1:11434",
        "http://localhost:11434",
        "http://example.com:11434",
        "http://127.0.0.1:11434/path",
        "http://127.0.0.1:11434?x=1",
        "http://user@127.0.0.1:11434",
        "http://127.0.0.1",
    ],
)
def test_nonliteral_or_invalid_endpoint_is_never_contacted(origin):
    client = SimpleNamespace(OLLAMA_URL=origin, EMBEDDING_MODEL="embed")

    def unexpected(*args):
        pytest.fail("Metadata lookup should not contact this endpoint.")

    assert embedding_identity(client=client, get=unexpected) is None


@pytest.mark.parametrize(
    "models",
    [
        [],
        [{"name": "other", "digest": "a" * 64}],
        [{"name": "embed:latest", "digest": "bad"}],
        [{"name": "embed:latest", "digest": "a" * 64}] * 2,
    ],
)
def test_unknown_or_ambiguous_model_disables_reuse(models):
    client = SimpleNamespace(
        OLLAMA_URL="http://127.0.0.1:11434", EMBEDDING_MODEL="embed"
    )
    assert (
        embedding_identity(
            client=client,
            get=lambda origin, path: (
                {"models": models} if path == "/api/tags" else {"version": "1"}
            ),
        )
        is None
    )


def test_metadata_failure_disables_reuse():
    client = SimpleNamespace(
        OLLAMA_URL="http://127.0.0.1:11434", EMBEDDING_MODEL="embed"
    )

    def unavailable(*args):
        raise TimeoutError

    assert embedding_identity(client=client, get=unavailable) is None


def test_concurrent_cache_operations_keep_budget_consistent(key, value):
    weight = _estimated_bytes(*value)
    cache = ArchiveIndexCache(max_entries=4, max_bytes=4 * weight)
    keys = [replace(key, context=uuid4()) for _ in range(24)]

    def use(item):
        cache.put(item, *value)
        result = cache.get(item)
        assert result is None or result[0] is value[0]

    with ThreadPoolExecutor(max_workers=8) as executor:
        list(executor.map(use, keys))
    assert len(cache._items) == 4
    assert cache._bytes == 4 * weight


def test_cache_instances_do_not_share_data(key, value):
    first, second = ArchiveIndexCache(), ArchiveIndexCache()
    first.put(key, *value)
    assert second.get(key) is None
