"""Filesystem, key lifecycle and snapshot identity checks for retained copies."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import pytest
from cryptography.exceptions import InvalidTag

from backend.app.archive.storage import ArchiveObject
from backend.app.backup.bundle import (
    BackupError,
    open_database,
    seal_database,
    write_private,
)
from backend.app.backup.retained import Profile, check_inventory

NAME = "backup-" + "a" * 32


@pytest.fixture
def profile():
    with TemporaryDirectory(dir="/tmp") as name:
        current = Profile(Path(name))
        current.prepare(initialize=True)
        yield current


def test_private_initialization(profile):
    assert profile.key.stat().st_mode & 0o777 == 0o600
    for folder in (profile.copies, profile.key.parent):
        assert folder.stat().st_mode & 0o777 == 0o700
    assert not profile.key.is_relative_to(profile.copies)


def test_repeat_init_preserves_key(profile):
    before = profile.key.read_bytes()
    profile.prepare(initialize=True)
    assert len(before) == 32 and profile.key.read_bytes() == before


def test_no_automatic_key_generation(profile):
    profile.key.unlink()
    with pytest.raises(FileNotFoundError):
        profile.prepare()
    assert not profile.key.exists()


def test_never_replace_lost_key_with_existing_copies(profile):
    (profile.copies / NAME).mkdir(mode=0o700)
    profile.key.unlink()
    with pytest.raises(BackupError):
        profile.prepare(initialize=True)
    assert not profile.key.exists()


def test_invalid_secret_is_never_replaced(profile):
    profile.key.write_bytes(b"bad")
    with pytest.raises(BackupError):
        profile.prepare(initialize=True)
    assert profile.key.read_bytes() == b"bad"


def test_reject_git_worktree(profile):
    (profile.home / ".git").touch()
    with pytest.raises(BackupError):
        profile.prepare()


def test_reject_redirected_copies(profile):
    profile.copies.rmdir()
    profile.copies.symlink_to(profile.key.parent)
    with pytest.raises(BackupError):
        profile.prepare()


@pytest.mark.parametrize(
    "name",
    [
        "../" + NAME,
        "/" + NAME,
        "backup-1",
        "backup-" + "A" * 32,
        NAME + "\n",
        ".incomplete-123",
    ],
)
def test_verify_requires_exact_identifier(profile, name):
    with pytest.raises(BackupError):
        profile.lookup(name)


def test_list_excludes_unfinished_copies(profile):
    for name in (NAME, ".incomplete-123", "other"):
        (profile.copies / name).mkdir(mode=0o700)
    assert list(profile.entries()) == [profile.copies / NAME]


def test_no_linked_backup(profile):
    (profile.copies / NAME).symlink_to(profile.key.parent)
    with pytest.raises(BackupError):
        profile.lookup(NAME)


def test_snapshot_identity_is_authenticated(profile):
    folder = profile.copies / NAME
    folder.mkdir(mode=0o700)
    dump = b"PGDMP synthetic development copy"
    seal_database(folder, profile.key, dump, backup_id=NAME)
    assert open_database(folder, profile.key, backup_id=NAME) == dump
    other = "backup-" + uuid4().hex
    moved = folder.rename(profile.copies / other)
    with pytest.raises(InvalidTag):
        open_database(moved, profile.key, backup_id=other)


@pytest.mark.parametrize(
    "field", ["EPOREDIA_ARCHIVE_KEY_FILE", "EPOREDIA_ARCHIVE_ROOT"]
)
def test_partial_archive_settings(profile, field):
    with pytest.raises(BackupError):
        profile.archive_settings({field: str(profile.home)})


def test_database_without_archive_settings(profile):
    assert profile.archive_settings({}) == (None, None)


def test_archive_must_be_separate(profile):
    with pytest.raises(BackupError):
        profile.archive_settings(
            {
                "EPOREDIA_ARCHIVE_KEY_FILE": str(profile.home / "ring"),
                "EPOREDIA_ARCHIVE_ROOT": str(profile.copies),
            }
        )


def test_reject_archive_key_inside_backup(profile):
    with pytest.raises(BackupError):
        profile.check_ring(profile.copies / "ring")


@pytest.fixture
def inventory(profile):
    folder = profile.copies / NAME
    folder.mkdir(mode=0o700)
    write_private(folder / "database.enc", b"fixture")
    ref = ArchiveObject(uuid4(), uuid4())
    company = folder / "objects" / ref.company_id.hex
    (folder / "objects").mkdir(mode=0o700)
    company.mkdir(mode=0o700)
    file = company / (ref.version_id.hex + ".enc")
    write_private(file, b"fixture")
    return folder, [(ref, None)], file


def test_inventory_matches(inventory):
    folder, versions, _ = inventory
    check_inventory(folder, versions)


@pytest.mark.parametrize(
    "change",
    [
        "missing",
        "link",
        "alias",
        "extra",
        "unknown_company",
        "extra_root",
        "missing_company",
    ],
)
def test_inventory_rejects_mismatch(inventory, change):
    folder, versions, file = inventory
    if change == "missing":
        file.unlink()
    elif change == "link":
        file.unlink()
        file.symlink_to(folder / "database.enc")
    elif change == "alias":
        os.link(file, folder.parent / "alias")
    elif change == "extra":
        (file.parent / "extra").touch()
    elif change == "unknown_company":
        (folder / "objects" / uuid4().hex).mkdir()
    elif change == "extra_root":
        (folder / "extra").touch()
    else:
        file.unlink()
        file.parent.rmdir()
    with pytest.raises(BackupError):
        check_inventory(folder, versions)
