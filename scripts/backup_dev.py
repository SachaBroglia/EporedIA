"""Manual and daily verified local copies for the EporedIA development database."""

import argparse
import os
import re
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import psycopg
import sqlalchemy as sa
from cryptography.exceptions import InvalidTag
from sqlalchemy.orm import Session

from backend.app.archive.storage import ArchiveStorageError
from backend.app.backup import schedule
from backend.app.backup.bundle import (
    BackupError,
    copy_versions,
    open_database,
    private_bytes,
    private_dir,
    require_space,
    write_private,
)
from backend.app.backup.export import check_medium, transfer
from backend.app.backup.postgres import create_backup, store_at, verify_versions
from backend.app.backup.retained import ID, Profile, check_inventory
from backend.app.db.models import ArchiveVersion
from backend.app.db.runtime import verify_runtime
from scripts.backup_lab import (
    HOST,
    OWNER,
    RUNTIME,
    TARGET,
    cluster,
    engine,
    restore_database,
)

DEV_DB = "eporedia_dev"
DEV_PORT = 55435


def create(profile):
    root, ring = profile.archive_settings(os.environ)
    state = profile.home / ".local/share/eporedia/dev-postgres"
    private_dir(state)
    password = private_bytes(state / (OWNER + ".key"), 128).strip()
    if not re.fullmatch(rb"[A-Za-z0-9_-]{32,100}", password):
        raise BackupError("Credenziale di sviluppo non valida.")
    with TemporaryDirectory(prefix="eporedia-export-", dir="/tmp") as temp:
        credentials = Path(temp) / "pgpass"
        write_private(
            credentials,
            f"{HOST}:{DEV_PORT}:{DEV_DB}:{OWNER}:".encode() + password + b"\n",
        )
        with psycopg.connect(
            host=HOST,
            port=DEV_PORT,
            dbname=DEV_DB,
            user=OWNER,
            passfile=str(credentials),
            connect_timeout=5,
            autocommit=True,
        ) as db:
            return create_backup(
                db, root, ring, profile.key, profile.copies, passfile=credentials
            )


def verify(profile, name):
    return len(verify_folder(profile, profile.lookup(name), name))


def verify_folder(profile, folder, name):
    dump = open_database(folder, profile.key, backup_id=name)
    with TemporaryDirectory(prefix="eporedia-verify-", dir="/tmp") as temp:
        work = Path(temp)
        with cluster(work) as pg:
            versions = restore_database(work, pg, dump)
            del dump
            with Session(engine(work, TARGET, RUNTIME)) as session:
                verify_runtime(session)
                if session.scalar(sa.select(ArchiveVersion.id).limit(1)) is not None:
                    raise BackupError("Dati visibili senza azienda selezionata.")
            check_inventory(folder, versions)
            if versions:
                key_name = os.environ.get("EPOREDIA_ARCHIVE_KEY_FILE")
                if not key_name:
                    raise BackupError(
                        "Servono le chiavi di archivio, incluse quelle storiche."
                    )
                ring = Path(key_name)
                profile.check_ring(ring)
                require_space(work, sum(info.byte_size + 8192 for _, info in versions))
                recovered = work / "recovered"
                copy_versions(store_at(folder / "objects", ring), versions, recovered)
                verify_versions(store_at(recovered, ring), versions)
    return versions


def archive_key():
    value = os.environ.get("EPOREDIA_ARCHIVE_KEY_FILE")
    return Path(value) if value else None


def export_copy(profile, name, destination):
    original = destination.stat()
    source = profile.lookup(name)
    versions = verify_folder(profile, source, name)
    store = store_at(source / "objects", archive_key()) if versions else None

    def verify_staged(folder, backup_id):
        return verify_folder(profile, folder, backup_id)

    if not os.path.samestat(original, destination.stat()):
        raise BackupError("Destinazione cambiata.")
    transfer(profile, name, destination, versions, store, verify_staged)
    return len(versions)


def verify_external(profile, folder):
    if not ID.fullmatch(folder.name):
        raise BackupError("Seleziona la cartella backup con il suo nome originale.")
    check_medium(profile, folder, ring=archive_key())
    versions = verify_folder(profile, folder, folder.name)
    print(
        f"OK — ripristino da supporto separato. Versioni verificate: {len(versions)}."
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("init", "create", "list", "daily", "watch", "plan"):
        commands.add_parser(action)
    commands.add_parser("verify").add_argument("backup_id")
    export = commands.add_parser("export")
    export.add_argument("backup_id")
    export.add_argument("destination", type=Path)
    commands.add_parser("export-test").add_argument("backup_id")
    commands.add_parser("verify-export").add_argument("folder", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    for key in tuple(os.environ):
        if key.startswith("PG"):
            del os.environ[key]
    profile = Profile(Path.home())
    if args.action == "verify-export":
        # No local backup directory, source database or source server required.
        verify_external(profile, args.folder)
    elif args.action == "watch":
        print(
            "Backup giornaliero attivo in primo piano. Ctrl+C per fermare.", flush=True
        )
        schedule.watch(lambda: scheduled(profile), retry=(psycopg.OperationalError,))
    elif args.action == "daily":
        print(scheduled(profile))
    else:
        if args.action != "list":
            profile.prepare(initialize=args.action == "init")
        with schedule.exclusive(profile):
            manual(profile, args)


def scheduled(profile):
    profile.prepare()
    with schedule.exclusive(profile):
        return schedule.daily(profile, create, verify, now=int(time.time()))


def manual(profile, args):
    if args.action == "export-test":
        with TemporaryDirectory(dir="/tmp", prefix="eporedia-export-test-") as temp:
            count = export_copy(profile, args.backup_id, Path(temp))
        print(f"OK — esportazione temporanea verificata e rimossa. Versioni: {count}.")
        return
    if args.action == "export":
        check_medium(
            profile,
            args.destination,
            source=profile.lookup(args.backup_id),
            ring=archive_key(),
        )
        count = export_copy(profile, args.backup_id, args.destination)
        print(f"OK — copia esportata e verificata. {args.backup_id} · versioni {count}")
        return
    if args.action == "plan":
        candidates = schedule.review(profile, verify, now=int(time.time()))
        print(
            f"Anteprima — {len(candidates)} copie giornaliere da valutare. Nessuna cancellazione."
        )
        for record in candidates:
            print(record.day, record.name)
        return
    if args.action == "list":
        for folder in profile.entries():
            stamp = datetime.fromtimestamp(folder.stat().st_mtime, tz=UTC)
            print(stamp.isoformat(timespec="seconds"), folder.name)
        return
    if args.action == "init":
        print("OK — cartelle e chiave di sviluppo pronte.")
    elif args.action == "create":
        print(create(profile).name)
    else:
        count = verify(profile, args.backup_id)
        print(f"OK — ripristino isolato completato. Versioni verificate: {count}.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        raise SystemExit("Operazione interrotta.") from None
    except BackupError as exc:
        raise SystemExit(str(exc)) from None
    except InvalidTag:
        raise SystemExit("Copia, identificativo o chiave non validi.") from None
    except ArchiveStorageError:
        raise SystemExit(
            "Verifica archivio fallita. Controlla file e chiavi storiche."
        ) from None
    except FileExistsError:
        raise SystemExit(
            "Destinazione già esistente. Nessuna sovrascrittura."
        ) from None
    except FileNotFoundError:
        raise SystemExit(
            "File o cartella assente. Controlla configurazione, chiavi e ID."
        ) from None
    except (
        OSError,
        ValueError,
        RuntimeError,
        psycopg.Error,
        sa.exc.SQLAlchemyError,
        subprocess.SubprocessError,
    ) as exc:
        raise SystemExit(f"Operazione interrotta ({type(exc).__name__}).") from None
