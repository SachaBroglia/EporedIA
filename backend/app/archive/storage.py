"""Bounded encrypted local storage for immutable archive objects.

Callers must authenticate and authorize the selected company and version
before invoking this internal adapter. It does not expose a filesystem path
or perform database, retention or HTTP operations.
"""

import hmac
import os
import stat
import sys
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Protocol
from uuid import UUID, uuid4

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAX_ARCHIVE_BYTES = 10 * 1024 * 1024
_MAGIC = b"EPOA\x01"
_KEY_ID_SIZE = 16
_NONCE_SIZE = 12
_TAG_SIZE = 16
_HEADER_SIZE = len(_MAGIC) + _KEY_ID_SIZE + _NONCE_SIZE


class ArchiveStorageError(Exception):
    """Storage is unavailable or cannot safely complete an operation."""


class ArchiveAlreadyExists(ArchiveStorageError):
    """An archive version already has an object; never overwrite it."""


class ArchiveNotFound(ArchiveStorageError):
    """The requested archive object does not exist."""


class ArchiveIntegrityError(ArchiveStorageError):
    """No plaintext can be released because verification failed."""


@dataclass(frozen=True, slots=True)
class ArchiveObject:
    company_id: UUID
    version_id: UUID

    def __post_init__(self):
        if not isinstance(self.company_id, UUID) or not isinstance(
            self.version_id, UUID
        ):
            raise TypeError("Verified archive UUIDs are required.")


@dataclass(frozen=True, slots=True)
class ContentInfo:
    byte_size: int
    sha256_digest: bytes

    def __post_init__(self):
        if (
            type(self.byte_size) is not int
            or not 1 <= self.byte_size <= MAX_ARCHIVE_BYTES
        ):
            raise ValueError("Invalid archive byte size.")
        if not isinstance(self.sha256_digest, bytes) or len(self.sha256_digest) != 32:
            raise ValueError("Invalid archive digest.")


class ArchiveStore(Protocol):
    """Provider-neutral contract: create once and read verified bytes."""

    def put(self, ref: ArchiveObject, content: bytes) -> ContentInfo: ...

    def read(self, ref: ArchiveObject, expected: ContentInfo) -> bytes: ...


def _object_name(ref: ArchiveObject) -> str:
    if not isinstance(ref, ArchiveObject):
        raise TypeError("A verified archive object is required.")
    return ref.version_id.hex + ".enc"


def _private_directory(fd: int) -> os.stat_result:
    info = os.fstat(fd)
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.geteuid()
        or info.st_mode & 0o077
    ):
        raise ArchiveStorageError("Archive directory is not private.")
    return info


class LocalArchiveStore:
    """Linux-only adapter using a private, pre-provisioned storage directory.

    The caller supplies a dedicated secret AES-256 keyring. Key IDs are public
    UUIDs; key material is never written to the object store. The active key
    encrypts new objects; historical keys remain available for verified reads.
    """

    def __init__(
        self,
        root: Path,
        *,
        keys: Mapping[UUID, bytes],
        active_key: UUID,
    ):
        if sys.platform != "linux":
            raise ArchiveStorageError("Local archive requires a Linux backend.")
        self._root = Path(root)
        if not self._root.is_absolute():
            raise ValueError("Archive root must be absolute.")
        if not isinstance(active_key, UUID) or active_key not in keys:
            raise ValueError("Active archive key is unavailable.")
        if any(
            not isinstance(key_id, UUID) or not isinstance(key, bytes) or len(key) != 32
            for key_id, key in keys.items()
        ):
            raise ValueError("Archive keys must be identified AES-256 keys.")
        self._keys = dict(keys)
        self._active_key = active_key
        # The root must already exist and belong to this service account.
        # Pin its identity so an accidental directory replacement fails closed.
        try:
            fd = os.open(self._root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                info = _private_directory(fd)
                self._root_identity = (info.st_dev, info.st_ino)
            finally:
                os.close(fd)
        except OSError:
            raise ArchiveStorageError("Archive root is unavailable.") from None

    @contextmanager
    def _company_directory(self, ref: ArchiveObject, *, create: bool) -> Iterator[int]:
        root_fd = os.open(self._root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            info = _private_directory(root_fd)
            if (info.st_dev, info.st_ino) != self._root_identity:
                raise ArchiveStorageError("Archive root has changed.")
            name = ref.company_id.hex
            if create:
                try:
                    os.mkdir(name, mode=0o700, dir_fd=root_fd)
                except FileExistsError:
                    pass
                # Also covers two concurrent creators of the same directory.
                os.fsync(root_fd)
            try:
                fd = os.open(
                    name,
                    os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                    dir_fd=root_fd,
                )
            except FileNotFoundError:
                raise ArchiveNotFound("Archive object not found.") from None
            try:
                _private_directory(fd)
                yield fd
            finally:
                os.close(fd)
        finally:
            os.close(root_fd)

    @staticmethod
    def _aad(ref: ArchiveObject, header: bytes) -> bytes:
        # A ciphertext moved to another company or version will not decrypt.
        return header + ref.company_id.bytes + ref.version_id.bytes

    def put(self, ref: ArchiveObject, content: bytes) -> ContentInfo:
        name = _object_name(ref)
        if not isinstance(content, bytes):
            raise TypeError("Archive content must be bytes.")
        if not 1 <= len(content) <= MAX_ARCHIVE_BYTES:
            raise ValueError("Invalid archive byte size.")
        info = ContentInfo(len(content), sha256(content).digest())
        nonce = os.urandom(_NONCE_SIZE)
        header = _MAGIC + self._active_key.bytes + nonce
        encrypted = AESGCM(self._keys[self._active_key]).encrypt(
            nonce, content, self._aad(ref, header)
        )
        try:
            with self._company_directory(ref, create=True) as directory:
                self._publish(directory, name, header + encrypted)
        except OSError:
            # Do not expose paths or turn an uncertain write into a success.
            raise ArchiveStorageError("Archive write could not be confirmed.") from None
        return info

    @staticmethod
    def _publish(directory: int, name: str, encrypted: bytes) -> None:
        temporary = ".pending-" + uuid4().hex
        fd = os.open(
            temporary,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600,
            dir_fd=directory,
        )
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(encrypted)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                # A hard link atomically publishes a complete file and fails
                # if the target already exists, including a symlink.
                os.link(
                    temporary,
                    name,
                    src_dir_fd=directory,
                    dst_dir_fd=directory,
                    follow_symlinks=False,
                )
            except FileExistsError:
                raise ArchiveAlreadyExists("Archive version already exists.") from None
        finally:
            os.unlink(temporary, dir_fd=directory)
            # If this fails after publication, the caller must reconcile the
            # uncertain result rather than blindly retrying with a new UUID.
            os.fsync(directory)

    def read(self, ref: ArchiveObject, expected: ContentInfo) -> bytes:
        return self._verified_object(ref, expected)[0]

    def verified_envelope(self, ref: ArchiveObject, expected: ContentInfo) -> bytes:
        """Return the exact encrypted bytes verified against catalog metadata."""
        return self._verified_object(ref, expected)[1]

    def _verified_object(
        self, ref: ArchiveObject, expected: ContentInfo
    ) -> tuple[bytes, bytes]:
        name = _object_name(ref)
        if not isinstance(expected, ContentInfo):
            raise TypeError("Verified archive metadata is required.")
        size = _HEADER_SIZE + expected.byte_size + _TAG_SIZE
        try:
            with self._company_directory(ref, create=False) as directory:
                encrypted = self._read_envelope(directory, name, size)
        except OSError:
            raise ArchiveStorageError("Archive read could not be completed.") from None
        header = encrypted[:_HEADER_SIZE]
        if not header.startswith(_MAGIC):
            raise ArchiveIntegrityError("Archive verification failed.")
        key_id = UUID(bytes=header[len(_MAGIC) : len(_MAGIC) + _KEY_ID_SIZE])
        key = self._keys.get(key_id)
        if key is None:
            raise ArchiveIntegrityError("Archive verification failed.")
        nonce = header[-_NONCE_SIZE:]
        try:
            plaintext = AESGCM(key).decrypt(
                nonce, encrypted[_HEADER_SIZE:], self._aad(ref, header)
            )
        except InvalidTag:
            raise ArchiveIntegrityError("Archive verification failed.") from None
        if len(plaintext) != expected.byte_size or not hmac.compare_digest(
            sha256(plaintext).digest(), expected.sha256_digest
        ):
            raise ArchiveIntegrityError("Archive verification failed.")
        return plaintext, encrypted

    @staticmethod
    def _read_envelope(directory: int, name: str, size: int) -> bytes:
        try:
            fd = os.open(
                name,
                os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                dir_fd=directory,
            )
        except FileNotFoundError:
            raise ArchiveNotFound("Archive object not found.") from None
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.geteuid()
                or info.st_mode & 0o077
                or info.st_size != size
            ):
                raise ArchiveIntegrityError("Archive verification failed.")
            encrypted = stream.read(size + 1)
        if len(encrypted) != size:
            raise ArchiveIntegrityError("Archive verification failed.")
        return encrypted
