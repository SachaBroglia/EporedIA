"""Small, authenticated database exports and immutable archive replicas on Linux."""

import os
import shutil
import stat
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from backend.app.archive.storage import LocalArchiveStore

MAX_DUMP = 64 * 1024**2
RESERVE = 256 * 1024**2
FORMAT = b"EporedIA/pg16/custom/v1"
DATABASE = "database.enc"


class BackupError(Exception):
    """Report a fixed diagnostic without exposing database or document data."""


def private_dir(path: Path):
    if not path.is_absolute() or path.resolve(strict=True) != path:
        raise BackupError("Use an absolute physical directory.")
    info = path.lstat()
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.geteuid()
        or info.st_mode & 0o077
    ):
        raise BackupError("Expected a private owner-only directory.")


def private_bytes(path: Path, limit: int):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.geteuid()
            or info.st_mode & 0o077
            or info.st_nlink != 1
            or info.st_size > limit
        ):
            raise BackupError("Invalid private input.")
        data = stream.read(limit + 1)
        if len(data) != info.st_size:
            raise BackupError("Private input changed.")
        return data


def write_private(path: Path, content: bytes):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())


def sync_directory(path: Path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def require_space(path: Path, needed: int):
    if needed < 0 or shutil.disk_usage(path).free < needed + RESERVE:
        raise BackupError("Insufficient free space for the backup and safety margin.")


def _key(path: Path):
    key = private_bytes(path, 32)
    if len(key) != 32:
        raise BackupError("A separate 32-byte backup key is required.")
    return key


def seal_database(folder: Path, key_file: Path, dump: bytes, *, backup_id: str = ""):
    if not dump.startswith(b"PGDMP") or len(dump) > MAX_DUMP:
        raise BackupError("Expected a bounded custom PostgreSQL dump.")
    nonce = os.urandom(12)
    encrypted = AESGCM(_key(key_file)).encrypt(
        nonce, dump, FORMAT + backup_id.encode("ascii")
    )
    write_private(folder / DATABASE, nonce + encrypted)


def open_database(folder: Path, key_file: Path, *, backup_id: str = "") -> bytes:
    return authenticated_dump(folder, key_file, backup_id=backup_id)[0]


def authenticated_dump(
    folder: Path, key_file: Path, *, backup_id: str
) -> tuple[bytes, bytes]:
    """Return the exact packet authenticated here, without a second file read."""
    private_dir(folder)
    packet = private_bytes(folder / DATABASE, MAX_DUMP + 28)
    if len(packet) < 33:
        raise BackupError("Incomplete backup.")
    data = AESGCM(_key(key_file)).decrypt(
        packet[:12], packet[12:], FORMAT + backup_id.encode("ascii")
    )
    if not data.startswith(b"PGDMP"):
        raise BackupError("Invalid dump format.")
    return data, packet


def copy_versions(store: LocalArchiveStore | None, versions, target: Path):
    target.mkdir(mode=0o700)
    companies = set()
    for ref, content in versions:
        if store is None:
            raise BackupError("Archive storage is required.")
        company = target / ref.company_id.hex
        if company not in companies:
            company.mkdir(mode=0o700)
            companies.add(company)
        encrypted = store.verified_envelope(ref, content)
        require_space(target, len(encrypted))
        write_private(company / (ref.version_id.hex + ".enc"), encrypted)
    for company in companies:
        sync_directory(company)
    sync_directory(target)


@contextmanager
def staging(destination: Path):
    """Publish a unique folder only after all writes and checks succeed."""
    private_dir(destination)
    final = destination / ("backup-" + uuid4().hex)
    with TemporaryDirectory(dir=destination, prefix=".incomplete-") as name:
        work = Path(name)
        yield work, final
        sync_directory(work)
        if final.exists() or final.is_symlink():
            raise BackupError("Destination exists.")
        work.rename(final)
        sync_directory(destination)
