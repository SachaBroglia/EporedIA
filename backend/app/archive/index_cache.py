"""Small, process-local cache of authorized archive indexes and page evidence."""

from __future__ import annotations

import json
import re
from collections import OrderedDict
from dataclasses import dataclass
from threading import Lock
from time import monotonic
from types import MappingProxyType
from typing import TYPE_CHECKING
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import UUID

if TYPE_CHECKING:
    from backend.app.archive.download import DownloadDecision

MAX_METADATA = 1024 * 1024


@dataclass(frozen=True, slots=True)
class EmbeddingIdentity:
    origin: str
    tag: str
    digest: str
    version: str


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _metadata(origin, path):
    opener = build_opener(ProxyHandler({}), _NoRedirect())
    with opener.open(
        Request(origin + path, headers={"Accept": "application/json"}), timeout=3
    ) as response:
        payload = response.read(MAX_METADATA + 1)
    if len(payload) > MAX_METADATA:
        raise ValueError("Oversized embedding metadata.")
    result = json.loads(payload)
    if not isinstance(result, dict):
        raise TypeError("Invalid embedding metadata.")
    return result


def embedding_identity(*, client=None, get=_metadata):
    """Reuse only an identified model served by a literal loopback address."""
    if client is None:
        from backend.app.ai import embedding_client as client

    try:
        origin = client.OLLAMA_URL
        model = client.EMBEDDING_MODEL
        url = urlsplit(origin)
        if (
            url.scheme != "http"
            or url.hostname not in ("127.0.0.1", "::1")
            or url.port is None
            or origin != f"http://{url.netloc}"
            or url.username is not None
            or url.password is not None
            or not isinstance(model, str)
            or not 1 <= len(model) <= 256
        ):
            return None
        tag = model if ":" in model.rsplit("/", 1)[-1] else model + ":latest"
        models = get(origin, "/api/tags").get("models")
        version = get(origin, "/api/version").get("version")
        if (
            not isinstance(models, list)
            or not isinstance(version, str)
            or not 1 <= len(version) <= 64
        ):
            return None
        matches = [
            item
            for item in models
            if isinstance(item, dict) and item.get("name") == tag
        ]
        if len(matches) != 1:
            return None
        digest = matches[0].get("digest")
        if not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None:
            return None
        return EmbeddingIdentity(origin, tag, digest, version)
    except (OSError, ValueError, TypeError, AttributeError, RecursionError):
        return None


@dataclass(frozen=True, slots=True)
class IndexKey:
    context: UUID
    site: UUID | None
    decisions: tuple[DownloadDecision, ...]
    model: EmbeddingIdentity


@dataclass(slots=True)
class _Cached:
    expires: float
    weight: int
    value: tuple


def _estimated_bytes(index, pages):
    # Budget both original and normalized vectors (Python floats and tuples),
    # chunk text, full page evidence, and a per-object overhead allowance.
    weight = 4096
    for entry in index.entries:
        weight += (
            1024
            + 80 * len(entry.embedding)
            + 4
            * (
                len(entry.chunk.text)
                + len(entry.chunk.filename)
                + len(entry.document_id)
            )
        )
    for filename, items in pages.items():
        weight += 512 + 4 * len(filename)
        weight += sum(256 + 4 * len(text) for text in items.values())
    return weight


class ArchiveIndexCache:
    """Absolute TTL and LRU eviction. Never hold the lock during model work."""

    def __init__(
        self, *, max_entries=8, max_bytes=16 * 1024 * 1024, ttl=180, clock=monotonic
    ):
        if (
            type(max_entries) is not int
            or type(max_bytes) is not int
            or type(ttl) is not int
            or min(max_entries, max_bytes, ttl) < 1
        ):
            raise ValueError("Invalid archive index cache limits.")
        self._max_entries = max_entries
        self._max_bytes = max_bytes
        self._ttl = ttl
        self._clock = clock
        self._lock = Lock()
        self._items = OrderedDict()
        self._bytes = 0

    def _remove(self, key):
        self._bytes -= self._items.pop(key).weight

    def _prune(self, now):
        for key in tuple(self._items):
            if self._items[key].expires <= now:
                self._remove(key)

    def prune(self):
        with self._lock:
            self._prune(self._clock())

    def clear(self):
        with self._lock:
            self._items.clear()
            self._bytes = 0

    def get(self, key):
        with self._lock:
            self._prune(self._clock())
            entry = self._items.get(key)
            if entry is None:
                return None
            self._items.move_to_end(key)
            return entry.value

    def put(self, key, index, pages):
        weight = _estimated_bytes(index, pages)
        if weight > self._max_bytes:
            return False
        # Page evidence is read-only on a cache hit.
        frozen = MappingProxyType(
            {
                filename: MappingProxyType(dict(items))
                for filename, items in pages.items()
            }
        )
        with self._lock:
            now = self._clock()
            self._prune(now)
            if key in self._items:
                self._remove(key)
            while (
                len(self._items) >= self._max_entries
                or self._bytes + weight > self._max_bytes
            ):
                self._remove(next(iter(self._items)))
            self._items[key] = _Cached(now + self._ttl, weight, (index, frozen))
            self._bytes += weight
        return True
