"""Private backup format and failure cases, without a database dependency."""

import os
from types import SimpleNamespace
from uuid import uuid4

import pytest
from cryptography.exceptions import InvalidTag

from backend.app.archive.storage import (
    ArchiveIntegrityError,
    ArchiveNotFound,
    ArchiveObject,
    LocalArchiveStore,
)
from backend.app.backup import bundle

DUMP = b"PGDMP" + b"fictional accounting data" * 10


@pytest.fixture
def key(tmp_path):
    path = tmp_path / "test.key"
    bundle.write_private(path, os.urandom(32))
    return path


def test_sealed_dump_round_trip(tmp_path, key):
    bundle.seal_database(tmp_path, key, DUMP)
    packet = tmp_path / bundle.DATABASE
    assert b"fictional accounting data" not in packet.read_bytes()
    assert packet.stat().st_mode & 0o077 == 0
    assert bundle.open_database(tmp_path, key) == DUMP


def test_dump_cannot_be_overwritten(tmp_path, key):
    bundle.seal_database(tmp_path, key, DUMP)
    with pytest.raises(FileExistsError):
        bundle.seal_database(tmp_path, key, DUMP + b"extra")
    assert bundle.open_database(tmp_path, key) == DUMP


def test_wrong_key_fails(tmp_path, key):
    bundle.seal_database(tmp_path, key, DUMP)
    other = tmp_path / "other.key"
    bundle.write_private(other, os.urandom(32))
    with pytest.raises(InvalidTag):
        bundle.open_database(tmp_path, other)


@pytest.mark.parametrize("index", [0, 15, -1])
def test_changed_packet_fails(tmp_path, key, index):
    bundle.seal_database(tmp_path, key, DUMP)
    path = tmp_path / bundle.DATABASE
    data = bytearray(path.read_bytes())
    data[index] ^= 1
    path.write_bytes(data)
    with pytest.raises(InvalidTag):
        bundle.open_database(tmp_path, key)


def test_incomplete_packet(tmp_path, key):
    bundle.write_private(tmp_path / bundle.DATABASE, b"short")
    with pytest.raises(bundle.BackupError):
        bundle.open_database(tmp_path, key)


@pytest.mark.parametrize("length", [0, 31, 33])
def test_invalid_key_size(tmp_path, key, length):
    key.write_bytes(os.urandom(length))
    with pytest.raises(bundle.BackupError):
        bundle.seal_database(tmp_path, key, DUMP)


def test_shared_key_permissions(tmp_path, key):
    key.chmod(0o640)
    with pytest.raises(bundle.BackupError):
        bundle.seal_database(tmp_path, key, DUMP)


def test_symlink_key(tmp_path, key):
    alias = tmp_path / "alias"
    alias.symlink_to(key)
    with pytest.raises(OSError):
        bundle.seal_database(tmp_path, alias, DUMP)


def test_hardlinked_key(tmp_path, key):
    (tmp_path / "alias").hardlink_to(key)
    with pytest.raises(bundle.BackupError):
        bundle.seal_database(tmp_path, key, DUMP)


def test_reject_sql_text(tmp_path, key):
    with pytest.raises(bundle.BackupError):
        bundle.seal_database(tmp_path, key, b"SELECT 1")


def test_dump_limit(tmp_path, key, monkeypatch):
    monkeypatch.setattr(bundle, "MAX_DUMP", len(DUMP) - 1)
    with pytest.raises(bundle.BackupError):
        bundle.seal_database(tmp_path, key, DUMP)


def test_space_guard(tmp_path, monkeypatch):
    monkeypatch.setattr(
        bundle.shutil,
        "disk_usage",
        lambda path: SimpleNamespace(free=bundle.RESERVE + 10),
    )
    bundle.require_space(tmp_path, 10)
    with pytest.raises(bundle.BackupError):
        bundle.require_space(tmp_path, 11)


def test_reject_shared_destination(tmp_path):
    root = tmp_path / "public"
    root.mkdir()
    root.chmod(0o755)
    with pytest.raises(bundle.BackupError), bundle.staging(root):
        pytest.fail("Unsafe directory accepted")


def test_reject_symlink_destination(tmp_path):
    alias = tmp_path / "link"
    alias.symlink_to(tmp_path)
    with pytest.raises(bundle.BackupError):
        bundle.private_dir(alias)


def test_publish_only_after_completion(tmp_path, key):
    with bundle.staging(tmp_path) as (work, final):
        bundle.seal_database(work, key, DUMP)
        assert not final.exists()
    assert not work.exists()
    assert bundle.open_database(final, key) == DUMP


def test_existing_destination_survives(tmp_path):
    with pytest.raises(bundle.BackupError), bundle.staging(tmp_path) as (_, final):
        final.mkdir()
        (final / "keep").touch()
    assert (final / "keep").exists()


@pytest.fixture
def stored(tmp_path):
    root = tmp_path / "source"
    root.mkdir(mode=0o700)
    identifier = uuid4()
    store = LocalArchiveStore(
        root, keys={identifier: os.urandom(32)}, active_key=identifier
    )
    ref = ArchiveObject(uuid4(), uuid4())
    info = store.put(ref, b"synthetic version")
    path = root / ref.company_id.hex / (ref.version_id.hex + ".enc")
    return store, ref, info, path


def test_copy_preserves_ciphertext(tmp_path, stored):
    store, ref, info, path = stored
    target = tmp_path / "replica"
    bundle.copy_versions(store, [(ref, info)], target)
    replica = target / path.parent.name / path.name
    assert replica.read_bytes() == path.read_bytes()
    assert not replica.samefile(path)


@pytest.mark.parametrize("problem", ["missing", "corrupt", "lost_key"])
def test_failed_copy_is_not_published(tmp_path, stored, problem):
    store, ref, info, path = stored
    error = ArchiveIntegrityError
    if problem == "missing":
        path.unlink()
        error = ArchiveNotFound
    elif problem == "corrupt":
        data = path.read_bytes()
        path.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
    else:
        active = uuid4()
        store = LocalArchiveStore(
            path.parent.parent, keys={active: os.urandom(32)}, active_key=active
        )
    with pytest.raises(error), bundle.staging(tmp_path) as (work, final):
        bundle.copy_versions(store, [(ref, info)], work / "objects")
    assert not final.exists()
    assert not work.exists()
