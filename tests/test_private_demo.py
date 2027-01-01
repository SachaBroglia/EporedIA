import base64
import json
import stat
from types import SimpleNamespace
from uuid import UUID

import pytest

from scripts.ai_eval import load_corpus
from scripts.private_demo import (
    DOCUMENTS,
    archive_configuration,
    demo_documents,
    validate_runtime_url,
)


def test_preview_documents_are_fixed_synthetic_pdfs():
    docs = demo_documents(load_corpus())
    assert len(docs) == len(DOCUMENTS) == 5
    assert len({doc["filename"] for doc in docs}) == len(docs)
    assert all(
        doc["content"].startswith(b"%PDF-")
        and doc["content"].rstrip().endswith(b"%%EOF")
        for doc in docs
    )
    assert docs == demo_documents(load_corpus())
    assert not any("hostile" in doc["filename"] for doc in docs)


def test_archive_configuration_uses_private_ephemeral_key(tmp_path):
    folder = tmp_path / "preview"
    folder.mkdir(mode=0o700)
    env = archive_configuration(folder)
    key_file = folder / "archive-key.json"
    assert stat.S_IMODE(key_file.stat().st_mode) == 0o600
    assert stat.S_IMODE((folder / "objects").stat().st_mode) == 0o700
    data = json.loads(key_file.read_text())
    key = data["active_key"]
    assert str(UUID(key)) == key
    assert len(base64.b64decode(data["keys"][key], validate=True)) == 32
    assert env["EPOREDIA_ARCHIVE_KEY_FILE"] == str(key_file)
    assert env["EPOREDIA_ARCHIVE_ROOT"] == str(folder / "objects")
    assert env["OLLAMA_URL"] == "http://127.0.0.1:11434"
    assert env["EPOREDIA_ARCHIVE_AI_ENABLED"] == "1"
    assert env["EPOREDIA_ARCHIVE_INDEX_CACHE"] == "1"


def test_preview_keys_are_independent(tmp_path):
    keys = []
    for name in ("first", "second"):
        folder = tmp_path / name
        folder.mkdir(mode=0o700)
        archive_configuration(folder)
        keys.append(json.loads((folder / "archive-key.json").read_text()))
    assert keys[0] != keys[1]


def test_preview_never_overwrites_existing_archive(tmp_path):
    folder = tmp_path / "preview"
    folder.mkdir(mode=0o700)
    archive_configuration(folder)
    original = (folder / "archive-key.json").read_bytes()
    with pytest.raises(FileExistsError):
        archive_configuration(folder)
    assert (folder / "archive-key.json").read_bytes() == original


@pytest.mark.parametrize("kind", ["relative", "public", "symlink"])
def test_preview_requires_private_absolute_directory(tmp_path, monkeypatch, kind):
    folder = tmp_path / "preview"
    folder.mkdir(mode=0o700)
    if kind == "relative":
        monkeypatch.chdir(tmp_path)
        from pathlib import Path

        folder = Path("preview")
    elif kind == "public":
        folder.chmod(0o755)
    else:
        link = tmp_path / "link"
        link.symlink_to(folder, target_is_directory=True)
        folder = link
    with pytest.raises(ValueError):
        archive_configuration(folder)


def runtime(**overrides):
    args = {
        "database": "eporedia_test",
        "username": "eporedia_test_runtime",
        "host": "127.0.0.1",
        "port": 55435,
        "query": {"options": "-c search_path=oidc_" + "a" * 32},
    }
    args.update(overrides)
    return SimpleNamespace(**args)


def test_preview_accepts_disposable_runtime():
    validate_runtime_url(runtime())


@pytest.mark.parametrize(
    "overrides",
    [
        {"database": "eporedia_dev"},
        {"username": "eporedia_test_owner"},
        {"host": "localhost"},
        {"port": 5432},
        {"query": {}},
        {"query": {"options": "-c search_path=public"}},
        {"query": {"options": "-c search_path=oidc_extra"}},
        {"query": {"options": "-c search_path=oidc_" + "z" * 32}},
        {"query": {"options": ("-c search_path=oidc_" + "a" * 32,)}},
        {"query": {"options": "-c search_path=oidc_" + "a" * 32 + ",public"}},
    ],
)
def test_preview_rejects_non_disposable_runtime(overrides):
    with pytest.raises(ValueError, match="disposable"):
        validate_runtime_url(runtime(**overrides))
