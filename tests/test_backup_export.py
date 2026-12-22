"""Portable encrypted exports, without PostgreSQL in the unit-test job."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock
from uuid import uuid4

import pytest
from cryptography.exceptions import InvalidTag

from backend.app.archive.storage import (
    ArchiveIntegrityError,
    ArchiveObject,
    LocalArchiveStore,
)
from backend.app.backup import export
from backend.app.backup.bundle import (
    BackupError,
    open_database,
    seal_database,
)
from backend.app.backup.retained import Profile, check_inventory

DUMP = b"PGDMP synthetic only"
PDF = b"%PDF-1.7 synthetic invoice"


@pytest.fixture
def sample():
    with TemporaryDirectory(dir="/tmp") as name:
        base = Path(name)
        profile = Profile(base / "home")
        profile.prepare(initialize=True)
        source = profile.copies / ("backup-" + uuid4().hex)
        source.mkdir(mode=0o700)
        medium = base / "medium"
        medium.mkdir(mode=0o700)
        seal_database(source, profile.key, DUMP, backup_id=source.name)
        root = source / "objects"
        root.mkdir(mode=0o700)
        key = uuid4()
        keys = {key: os.urandom(32)}
        store = LocalArchiveStore(root, keys=keys, active_key=key)
        versions = []
        for _ in range(2):
            ref = ArchiveObject(uuid4(), uuid4())
            versions.append((ref, store.put(ref, PDF)))

        def verify(folder, identifier):
            assert open_database(folder, profile.key, backup_id=identifier) == DUMP
            check_inventory(folder, versions)
            replica = LocalArchiveStore(folder / "objects", keys=keys, active_key=key)
            for ref, info in versions:
                assert replica.read(ref, info) == PDF
            return versions

        yield profile, source.name, medium, versions, store, verify


def test_only_authenticated_ciphertext_exported(sample):
    profile, name, medium, _, _, verify = sample
    source = profile.lookup(name)
    result = export.transfer(*sample)
    assert result == medium / name
    assert list(medium.iterdir()) == [result]
    files = [f for f in result.rglob("*") if f.is_file()]
    assert len(files) == 3
    for target in files:
        original = source / target.relative_to(result)
        assert not target.samefile(original)
        assert target.read_bytes() == original.read_bytes()
        assert target.suffix == ".enc"
        assert not target.stat().st_mode & 0o077
        assert PDF not in target.read_bytes() and DUMP not in target.read_bytes()
    source.rename(profile.home / "offline")
    verify(result, name)


def test_empty_catalog(sample):
    profile, name, medium, _, _, _ = sample
    folder = profile.lookup(name)
    (folder / "objects").rename(profile.home / "old")
    (folder / "objects").mkdir(mode=0o700)
    result = export.transfer(
        profile, name, medium, [], None, lambda path, identifier: []
    )
    assert not list((result / "objects").iterdir())


def test_same_device_rejected_for_real_export(sample):
    profile, name, medium, *_ = sample
    with pytest.raises(BackupError):
        export.check_medium(profile, medium, source=profile.lookup(name))


@pytest.mark.parametrize(
    "kind", ["git", "symlink", "shared", "origin", "key", "relative"]
)
def test_unsafe_destination(sample, kind):
    profile, name, medium, *rest = sample
    if kind == "git":
        (medium / ".git").touch()
    elif kind == "symlink":
        alias = medium.parent / "alias"
        alias.symlink_to(medium)
        medium = alias
    elif kind == "shared":
        medium.chmod(0o755)
    elif kind == "origin":
        medium = profile.copies
    elif kind == "key":
        medium = profile.key.parent
    else:
        medium = Path("relative")
    with pytest.raises(BackupError):
        export.transfer(profile, name, medium, *rest)


@pytest.mark.parametrize("name", ["../other", "/tmp/x", "backup-123"])
def test_invalid_id(sample, name):
    with pytest.raises(BackupError):
        export.transfer(sample[0], name, *sample[2:])


@pytest.mark.parametrize("kind", ["empty", "file", "dangling"])
def test_no_overwrite(sample, kind):
    _, name, medium, *_ = sample
    existing = medium / name
    if kind == "empty":
        existing.mkdir()
    elif kind == "file":
        existing.touch()
    else:
        existing.symlink_to(medium / "missing")
    before = existing.lstat()
    with pytest.raises(BackupError):
        export.transfer(*sample)
    assert os.path.samestat(before, existing.lstat())


def test_no_overwrite_during_publication(sample):
    _, name, medium, *_ = sample

    def race(folder, identifier):
        (medium / name).mkdir()
        return sample[-1](folder, identifier)

    with pytest.raises(FileExistsError):
        export.transfer(*sample[:-1], race)
    assert not list((medium / name).iterdir())


def test_wrong_database_key(sample):
    sample[0].key.write_bytes(os.urandom(32))
    with pytest.raises(InvalidTag):
        export.transfer(*sample)
    assert not list(sample[2].iterdir())


def test_corrupt_document(sample):
    profile, name, medium, *_ = sample
    file = next(profile.lookup(name).glob("objects/*/*.enc"))
    file.write_bytes(b"bad")
    with pytest.raises(ArchiveIntegrityError):
        export.transfer(*sample)
    assert not list(medium.iterdir())


def test_unexpected_file_not_copied(sample):
    profile, name, medium, *_ = sample
    (profile.lookup(name) / "secret").touch()
    with pytest.raises(BackupError):
        export.transfer(*sample)
    assert not list(medium.iterdir())


def test_failed_destination_restore(sample):
    with pytest.raises(BackupError):
        export.transfer(*sample[:-1], Mock(side_effect=BackupError))
    assert not list(sample[2].iterdir())


def test_different_catalog(sample):
    with pytest.raises(BackupError):
        export.transfer(*sample[:-1], Mock(return_value=[]))
    assert not list(sample[2].iterdir())


def test_no_space(sample, monkeypatch):
    monkeypatch.setattr(export, "require_space", Mock(side_effect=BackupError))
    with pytest.raises(BackupError):
        export.transfer(*sample)
    assert not list(sample[2].iterdir())


def test_write_failure(sample, monkeypatch):
    monkeypatch.setattr(export, "write_private", Mock(side_effect=OSError))
    with pytest.raises(OSError):
        export.transfer(*sample)
    assert not list(sample[2].iterdir())
