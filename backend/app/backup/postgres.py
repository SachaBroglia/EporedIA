"""PostgreSQL 16 developer snapshots. No HTTP entry point or live restore."""

import os
import shutil
import subprocess
from pathlib import Path

import psycopg

from backend.app.archive.config import load_archive_store
from backend.app.archive.storage import ArchiveObject, ContentInfo
from backend.app.backup.bundle import (
    MAX_DUMP,
    BackupError,
    copy_versions,
    open_database,
    private_dir,
    require_space,
    seal_database,
    staging,
)

MAX_VERSIONS = 100000


def binaries():
    pg = Path("/usr/lib/postgresql/16/bin")
    if not (pg / "pg_dump").is_file():
        binary = shutil.which("pg_dump")
        if not binary:
            raise BackupError("PostgreSQL 16 utilities are missing.")
        pg = Path(binary).parent
    version = subprocess.check_output([pg / "pg_dump", "--version"], timeout=10)
    if b"PostgreSQL) 16." not in version:
        raise BackupError("The development lab requires PostgreSQL 16.")
    return pg


def catalog(db):
    if db.execute("SELECT version_num FROM public.alembic_version").fetchall() != [
        ("0014",)
    ]:
        raise BackupError("Expected EporedIA migration 0014.")
    rows = db.execute("""
        SELECT company_id, id, byte_size, sha256_digest, storage_state
        FROM public.archive_versions ORDER BY company_id, id LIMIT 100001
    """).fetchall()
    if len(rows) > MAX_VERSIONS:
        raise BackupError("Too many versions for this development tool.")
    if any(row[-1] != "ready" for row in rows):
        raise BackupError("Resolve incomplete or failed versions before backup.")
    return [
        (ArchiveObject(company, version), ContentInfo(size, bytes(digest)))
        for company, version, size, digest, _ in rows
    ]


def _dump(pg, connection, snapshot, passfile):
    program = shutil.which("prlimit")
    if not program or not hasattr(os, "memfd_create"):
        raise BackupError("Linux memfd and prlimit are required.")
    # Keep the plaintext custom dump off the project filesystem. Enforce
    # a hard output limit even if the free-space estimate is too small.
    args = [
        program,
        f"--fsize={MAX_DUMP}",
        "--",
        pg / "pg_dump",
        "--format=custom",
        "--no-password",
        "--schema=public",
        "--exclude-table-data=public.auth_sessions",
        "--exclude-table-data=public.auth_login_attempts",
        "--lock-wait-timeout=5s",
        "--snapshot",
        snapshot,
    ]
    with os.fdopen(os.memfd_create("eporedia-dump"), "w+b") as output:
        subprocess.run(
            args,
            env={
                "PGHOST": connection.info.host,
                "PGPORT": str(connection.info.port),
                "PGUSER": connection.info.user,
                "PGDATABASE": connection.info.dbname,
                "PGPASSFILE": str(passfile) if passfile else "/dev/null",
                "PGCONNECT_TIMEOUT": "5",
                "LC_ALL": "C",
            },
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=120,
        )
        output.seek(0)
        return output.read(MAX_DUMP + 1)


def create_backup(
    db,
    root: Path | None,
    keyring: Path | None,
    key_file: Path,
    destination: Path,
    *,
    passfile=None,
):
    """Caller supplies a fresh, idle psycopg connection as the DB owner."""
    pg = binaries()
    private_dir(destination)
    if (root is None) != (keyring is None):
        raise BackupError("Incomplete archive configuration.")
    folders = [destination]
    if root is not None:
        private_dir(root)
        if root.is_relative_to(destination) or destination.is_relative_to(root):
            raise BackupError("Separate backup and archive directories are required.")
        folders.append(root)
    for path in (key_file, keyring):
        if path is not None and (
            not path.is_absolute()
            or path.resolve(strict=True) != path
            or any(path.is_relative_to(folder) for folder in folders)
        ):
            raise BackupError("Keep keys outside archive and backup directories.")
    if keyring is not None and key_file.samefile(keyring):
        raise BackupError("Use a separate backup key.")
    source = store_at(root, keyring) if root is not None else None
    if db.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
        raise BackupError("Expected an idle owner connection.")
    with db.transaction():
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        db.execute("SET LOCAL statement_timeout = '15s'")
        db.execute("SET LOCAL row_security = off")
        if db.info.server_version // 10000 != 16:
            raise BackupError("PostgreSQL 16 required.")
        snapshot = db.execute("SELECT pg_export_snapshot()").fetchone()[0]
        versions = catalog(db)
        if source is None and versions:
            raise BackupError(
                "Archivio presente. Configura directory e chiavi prima della copia."
            )
        require_space(
            destination, MAX_DUMP + sum(c.byte_size + 8192 for _, c in versions)
        )
        dump = _dump(pg, db, snapshot, passfile)
    with staging(destination) as (work, final):
        seal_database(work, key_file, dump, backup_id=final.name)
        if open_database(work, key_file, backup_id=final.name) != dump:
            raise BackupError("Database verification failed.")
        del dump
        replica = work / "objects"
        copy_versions(source, versions, replica)
        if keyring is not None:
            verify_versions(store_at(replica, keyring), versions)
    return final


def store_at(root, keyring):
    private_dir(root)
    store = load_archive_store(
        {
            "EPOREDIA_ARCHIVE_ROOT": str(root),
            "EPOREDIA_ARCHIVE_KEY_FILE": str(keyring),
        }
    )
    if store is None:
        raise BackupError("Missing archive configuration.")
    return store


def verify_versions(store, versions):
    for ref, content in versions:
        store.read(ref, content)
