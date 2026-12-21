"""Exercise the real encrypted archive adapter using private temporary files."""

import os
import sys
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from backend.app.archive.storage import (
    MAX_ARCHIVE_BYTES,
    ArchiveAlreadyExists,
    ArchiveIntegrityError,
    ArchiveNotFound,
    ArchiveObject,
    ArchiveStorageError,
    ContentInfo,
    LocalArchiveStore,
)

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux archive adapter")

CONTENT = b"EporedIA synthetic invoice -- never a real document"


@pytest.fixture
def root(tmp_path):
    directory = tmp_path / "archive"
    directory.mkdir(mode=0o700)
    return directory


@pytest.fixture
def keyring():
    key_id = uuid4()
    return {key_id: AESGCM.generate_key(bit_length=256)}, key_id


@pytest.fixture
def store(root, keyring):
    keys, active = keyring
    return LocalArchiveStore(root, keys=keys, active_key=active)


@pytest.fixture
def ref():
    return ArchiveObject(uuid4(), uuid4())


def object_path(root, ref):
    return root / ref.company_id.hex / (ref.version_id.hex + ".enc")


def content_info(data=CONTENT):
    return ContentInfo(len(data), sha256(data).digest())


def test_round_trip_encrypts_content_and_uses_private_opaque_names(
    root, store, ref, keyring
):
    info = store.put(ref, CONTENT)
    path = object_path(root, ref)
    envelope = path.read_bytes()
    assert info == content_info()
    assert store.read(ref, info) == CONTENT
    assert CONTENT not in envelope
    assert keyring[0][keyring[1]] not in envelope
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.parent.stat().st_mode & 0o777 == 0o700
    assert list(path.parent.iterdir()) == [path]


def test_company_and_version_namespaces_are_independent(root, store, ref):
    other = ArchiveObject(uuid4(), ref.version_id)
    next_version = ArchiveObject(ref.company_id, uuid4())
    info = store.put(ref, CONTENT)
    second = store.put(other, CONTENT)
    third = store.put(next_version, CONTENT)
    assert info == second == third
    objects = [
        object_path(root, item).read_bytes() for item in (ref, other, next_version)
    ]
    assert len(set(objects)) == 3
    assert all(store.read(item, info) == CONTENT for item in (ref, other, next_version))


def test_never_overwrites_an_existing_version(root, store, ref):
    info = store.put(ref, CONTENT)
    path = object_path(root, ref)
    before = path.read_bytes()
    with pytest.raises(ArchiveAlreadyExists):
        store.put(ref, b"different synthetic document")
    assert path.read_bytes() == before
    assert store.read(ref, info) == CONTENT
    assert list(path.parent.iterdir()) == [path]


def test_concurrent_publication_has_one_winner(root, store, ref):
    barrier = Barrier(2)

    def publish(data):
        barrier.wait(timeout=5)
        try:
            return store.put(ref, data), data
        except ArchiveAlreadyExists:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(publish, CONTENT)
        second = pool.submit(publish, b"Another fictional invoice")
        winners = [
            result for job in (first, second) if (result := job.result(timeout=10))
        ]
    assert len(winners) == 1
    info, data = winners[0]
    assert store.read(ref, info) == data
    path = object_path(root, ref)
    assert list(path.parent.iterdir()) == [path]


@pytest.mark.parametrize("index", [0, 5, 21, 33, -1])
def test_tampering_with_header_nonce_ciphertext_or_tag_is_detected(
    root, store, ref, index
):
    info = store.put(ref, CONTENT)
    path = object_path(root, ref)
    data = bytearray(path.read_bytes())
    data[index] ^= 1
    path.write_bytes(data)
    with pytest.raises(ArchiveIntegrityError):
        store.read(ref, info)


@pytest.mark.parametrize("change", ["truncate", "append"])
def test_envelope_length_must_match_metadata(root, store, ref, change):
    info = store.put(ref, CONTENT)
    path = object_path(root, ref)
    data = path.read_bytes()
    path.write_bytes(data[:-1] if change == "truncate" else data + b"x")
    with pytest.raises(ArchiveIntegrityError):
        store.read(ref, info)


@pytest.mark.parametrize("scope", ["company", "version"])
def test_copying_encrypted_object_to_another_identity_is_rejected(
    root, store, ref, scope
):
    info = store.put(ref, CONTENT)
    target = (
        ArchiveObject(uuid4(), ref.version_id)
        if scope == "company"
        else ArchiveObject(ref.company_id, uuid4())
    )
    path = object_path(root, target)
    path.parent.mkdir(mode=0o700, exist_ok=True)
    path.write_bytes(object_path(root, ref).read_bytes())
    path.chmod(0o600)
    with pytest.raises(ArchiveIntegrityError):
        store.read(target, info)


def test_archive_read_requires_matching_database_digest_and_size(store, ref):
    info = store.put(ref, CONTENT)
    with pytest.raises(ArchiveIntegrityError):
        store.read(ref, ContentInfo(info.byte_size, b"\x00" * 32))
    with pytest.raises(ArchiveIntegrityError):
        store.read(ref, ContentInfo(info.byte_size + 1, info.sha256_digest))
    with pytest.raises(TypeError):
        store.read(
            ref, {"byte_size": info.byte_size, "sha256_digest": info.sha256_digest}
        )


def test_retains_old_key_for_read_after_rotation(root, store, ref, keyring):
    old_info = store.put(ref, CONTENT)
    keys, old_id = keyring
    new_id = uuid4()
    rotated = {**keys, new_id: AESGCM.generate_key(bit_length=256)}
    new_store = LocalArchiveStore(root, keys=rotated, active_key=new_id)
    new_ref = ArchiveObject(ref.company_id, uuid4())
    new_info = new_store.put(new_ref, CONTENT)
    assert new_store.read(ref, old_info) == CONTENT
    assert new_store.read(new_ref, new_info) == CONTENT
    assert old_id.bytes in object_path(root, ref).read_bytes()
    assert new_id.bytes in object_path(root, new_ref).read_bytes()
    with pytest.raises(ArchiveIntegrityError):
        store.read(new_ref, new_info)
    without_old = LocalArchiveStore(
        root, keys={new_id: rotated[new_id]}, active_key=new_id
    )
    with pytest.raises(ArchiveIntegrityError):
        without_old.read(ref, old_info)


def test_wrong_key_under_same_identifier_does_not_read(root, store, ref, keyring):
    info = store.put(ref, CONTENT)
    key_id = keyring[1]
    wrong = LocalArchiveStore(
        root, keys={key_id: AESGCM.generate_key(bit_length=256)}, active_key=key_id
    )
    with pytest.raises(ArchiveIntegrityError):
        wrong.read(ref, info)


@pytest.mark.parametrize(
    "value", [b"", b"x" * (MAX_ARCHIVE_BYTES + 1), "text", bytearray(b"x")]
)
def test_invalid_content_creates_no_files(root, store, ref, value):
    with pytest.raises((TypeError, ValueError)):
        store.put(ref, value)
    assert list(root.iterdir()) == []


def test_maximum_sized_file_round_trip(store, ref):
    data = b"x" * MAX_ARCHIVE_BYTES
    info = store.put(ref, data)
    assert info.byte_size == MAX_ARCHIVE_BYTES
    assert store.read(ref, info) == data


@pytest.mark.parametrize(
    "size,digest",
    [
        (True, b"x" * 32),
        (0, b"x" * 32),
        (MAX_ARCHIVE_BYTES + 1, b"x" * 32),
        (100, b"x" * 31),
        (100, "x" * 32),
    ],
)
def test_invalid_content_metadata_is_rejected(size, digest):
    with pytest.raises(ValueError):
        ContentInfo(size, digest)


def test_archive_identity_is_not_a_path(root, store):
    with pytest.raises(TypeError):
        ArchiveObject("../private", uuid4())
    with pytest.raises(TypeError):
        ArchiveObject(uuid4(), "/etc/passwd")
    with pytest.raises(TypeError):
        store.put("foreign/path", CONTENT)
    assert list(root.iterdir()) == []


def test_missing_objects_do_not_create_directories(root, store, ref):
    with pytest.raises(ArchiveNotFound):
        store.read(ref, content_info())
    assert list(root.iterdir()) == []
    (root / ref.company_id.hex).mkdir(mode=0o700)
    with pytest.raises(ArchiveNotFound):
        store.read(ref, content_info())


@pytest.mark.parametrize("failure", ["relative", "missing", "public", "symlink"])
def test_unsafe_root_is_refused(root, keyring, failure, tmp_path):
    keys, active = keyring
    path = root
    if failure == "relative":
        path = Path("archive")
    elif failure == "missing":
        path = tmp_path / "missing"
    elif failure == "public":
        root.chmod(0o755)
    elif failure == "symlink":
        path = tmp_path / "link"
        path.symlink_to(root, target_is_directory=True)
    with pytest.raises((ArchiveStorageError, ValueError)):
        LocalArchiveStore(path, keys=keys, active_key=active)


def test_root_replacement_is_refused(root, store, ref):
    root.rename(root.with_name("previous"))
    root.mkdir(mode=0o700)
    with pytest.raises(ArchiveStorageError, match="root has changed"):
        store.put(ref, CONTENT)


@pytest.mark.parametrize("failure", ["symlink", "public"])
def test_unsafe_company_directory_is_refused(root, store, ref, failure, tmp_path):
    company = root / ref.company_id.hex
    outside = tmp_path / "outside"
    outside.mkdir(mode=0o700)
    if failure == "symlink":
        company.symlink_to(outside, target_is_directory=True)
    else:
        company.mkdir(mode=0o755)
    with pytest.raises(ArchiveStorageError):
        store.put(ref, CONTENT)
    with pytest.raises(ArchiveStorageError):
        store.read(ref, content_info())
    assert list(outside.iterdir()) == []


def test_file_symlink_is_not_followed_or_replaced(root, store, ref, tmp_path):
    outside = tmp_path / "outside.enc"
    outside.write_bytes(b"synthetic outside data")
    path = object_path(root, ref)
    path.parent.mkdir(mode=0o700)
    path.symlink_to(outside)
    with pytest.raises(ArchiveAlreadyExists):
        store.put(ref, CONTENT)
    with pytest.raises(ArchiveStorageError):
        store.read(ref, content_info())
    assert path.is_symlink()
    assert outside.read_bytes() == b"synthetic outside data"


def test_public_object_permissions_are_refused(root, store, ref):
    info = store.put(ref, CONTENT)
    object_path(root, ref).chmod(0o644)
    with pytest.raises(ArchiveIntegrityError):
        store.read(ref, info)


def test_nonregular_object_does_not_block_read(root, store, ref):
    path = object_path(root, ref)
    path.parent.mkdir(mode=0o700)
    os.mkfifo(path, mode=0o600)
    with pytest.raises(ArchiveIntegrityError):
        store.read(ref, content_info())


@pytest.mark.parametrize("bad_key", [b"x" * 16, b"x" * 31, "x" * 32])
def test_invalid_keys_are_refused(root, bad_key):
    key_id = uuid4()
    with pytest.raises(ValueError):
        LocalArchiveStore(root, keys={key_id: bad_key}, active_key=key_id)


def test_active_key_must_exist(root, keyring):
    with pytest.raises(ValueError):
        LocalArchiveStore(root, keys=keyring[0], active_key=uuid4())


def test_failed_publication_removes_temporary_file(root, store, ref, monkeypatch):
    def fail(*args, **kwargs):
        raise OSError("Private failure detail")

    monkeypatch.setattr(os, "link", fail)
    with pytest.raises(ArchiveStorageError, match="could not be confirmed") as exc:
        store.put(ref, CONTENT)
    assert "Private failure detail" not in str(exc.value)
    assert list(object_path(root, ref).parent.iterdir()) == []


def test_post_publication_sync_failure_is_not_reported_as_success(
    root, store, ref, monkeypatch
):
    original = os.fsync
    calls = 0

    def fail_last(fd):
        nonlocal calls
        calls += 1
        if calls == 3:
            raise OSError("Simulated directory sync failure")
        return original(fd)

    with monkeypatch.context() as patched:
        patched.setattr(os, "fsync", fail_last)
        with pytest.raises(ArchiveStorageError, match="could not be confirmed"):
            store.put(ref, CONTENT)
    # A complete object may exist despite a failed durability confirmation.
    assert object_path(root, ref).is_file()
    assert store.read(ref, content_info()) == CONTENT
    with pytest.raises(ArchiveAlreadyExists):
        store.put(ref, CONTENT)
