"""Rehearse recovery of fictional data only. No live database parameters."""

import base64
import json
import os
import re
import secrets
import socket
import subprocess
import sys
from contextlib import contextmanager
from datetime import date
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import psycopg
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from psycopg import sql
from pypdf import PdfWriter
from sqlalchemy.orm import Session

from backend.app.archive.storage import ArchiveObject, LocalArchiveStore
from backend.app.auth.oidc import VerifiedIdentity
from backend.app.backup.bundle import (
    BackupError,
    copy_versions,
    open_database,
    require_space,
    write_private,
)
from backend.app.backup.postgres import (
    binaries,
    catalog,
    create_backup,
    store_at,
    verify_versions,
)
from backend.app.db.models import (
    ArchiveDocument,
    ArchiveVersion,
    Company,
    Membership,
    Role,
    RoleAssignment,
    RolePermission,
    User,
)
from backend.app.db.runtime import grant_runtime_reads, tenant_session, verify_runtime
from backend.app.db.sessions import authenticate_session, begin_login, issue_session

OWNER = "eporedia_dev_owner"
RUNTIME = "eporedia_dev_runtime"
SOURCE = "lab_source"
TARGET = "lab_recovery"
HOST = "127.0.0.1"
IDENTITY = VerifiedIdentity("https://lab.invalid", "marta", None)


def check(condition):
    if not condition:
        raise BackupError("Verifica del laboratorio non superata.")


def run(*args, data=None, passfile="/dev/null"):
    subprocess.run(
        args,
        input=data,
        stdin=None if data is not None else subprocess.DEVNULL,
        env={"PATH": os.environ["PATH"], "LC_ALL": "C", "PGPASSFILE": str(passfile)},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=120,
        check=True,
    )


def port(work):
    return int((work / "port").read_text())


def connect(work, database, user=OWNER):
    return psycopg.connect(
        host=HOST,
        port=port(work),
        passfile=str(work / "pgpass"),
        user=user,
        dbname=database,
        connect_timeout=5,
        autocommit=True,
    )


def engine(work, database, user):
    url = sa.URL.create(
        "postgresql+psycopg",
        username=user,
        database=database,
        query={"host": HOST, "port": str(port(work)), "passfile": str(work / "pgpass")},
    )
    return sa.create_engine(url, poolclass=sa.pool.NullPool, hide_parameters=True)


@contextmanager
def cluster(work):
    pg = binaries()
    data = work / "cluster"
    require_space(work, 200 * 1024**2)
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        number = sock.getsockname()[1]
    write_private(work / "port", str(number).encode())
    passwords = {
        role: secrets.token_urlsafe(32) for role in ("bootstrap", OWNER, RUNTIME)
    }
    write_private(work / "initial", passwords["bootstrap"].encode())
    write_private(
        work / "pgpass",
        "".join(
            f"{HOST}:{number}:*:{user}:{pwd}\n" for user, pwd in passwords.items()
        ).encode(),
    )
    run(
        pg / "initdb",
        "-D",
        data,
        "-U",
        "bootstrap",
        "--auth=scram-sha-256",
        "--pwfile",
        work / "initial",
        "--locale=C",
        "--encoding=UTF8",
    )
    ctl = (pg / "pg_ctl", "-D", data, "-w")
    try:
        options = (
            f"-c listen_addresses={HOST} -c unix_socket_directories='' -p {number}"
        )
        run(*ctl, "-l", work / "postgres.log", "-o", options, "start")
        with connect(work, "postgres", "bootstrap") as db:
            check(db.execute("SHOW listen_addresses").fetchone() == (HOST,))
            check(db.execute("SHOW data_directory").fetchone() == (str(data),))
            db.execute("CREATE ROLE eporedia_dev_owner LOGIN")
            db.execute("CREATE ROLE eporedia_dev_runtime LOGIN NOINHERIT")
            for role in (OWNER, RUNTIME):
                db.execute(
                    sql.SQL("ALTER ROLE {} PASSWORD {}").format(
                        sql.Identifier(role), sql.Literal(passwords[role])
                    )
                )
            for name in (SOURCE, TARGET):
                for template in (
                    "CREATE DATABASE {} OWNER eporedia_dev_owner TEMPLATE template0",
                    "REVOKE ALL ON DATABASE {} FROM PUBLIC",
                    "GRANT CONNECT ON DATABASE {} TO eporedia_dev_runtime",
                ):
                    db.execute(sql.SQL(template).format(sql.Identifier(name)))
        yield pg
    finally:
        if (data / "postmaster.pid").exists():
            run(*ctl, "-m", "fast", "stop")


def seed(work, root, keys):
    owner = engine(work, SOURCE, OWNER)
    with owner.begin() as conn:
        cfg = Config("alembic.ini")
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")
        grant_runtime_reads(conn, schema="public", role=RUNTIME)
    expected = {}
    with Session(owner) as s, s.begin():
        user = User(name="Marta Lab", issuer=IDENTITY.issuer, subject=IDENTITY.subject)
        s.add(user)
        s.flush()
        user_id = user.id
        for label in ("A", "B"):
            company = Company(name="Lab " + label)
            s.add(company)
            s.flush()
            cid = company.id
            role = Role(company_id=cid, name="Read archive")
            s.add_all(
                [role, Membership(company_id=cid, user_id=user_id, status="active")]
            )
            s.flush()
            doc = ArchiveDocument(
                company_id=cid,
                created_by=user_id,
                title="Invoice " + label,
                category="invoice",
                document_date=date(2020, 1, 1),
            )
            s.add_all(
                [
                    doc,
                    RolePermission(
                        company_id=cid, role_id=role.id, permission_code="archive.read"
                    ),
                    RolePermission(
                        company_id=cid,
                        role_id=role.id,
                        permission_code="assistant.generate",
                    ),
                    RoleAssignment(
                        company_id=cid,
                        role_id=role.id,
                        user_id=user_id,
                        scope="company",
                    ),
                ]
            )
            s.flush()
            for number, key in enumerate(keys, 1):
                writer = PdfWriter()
                writer.add_blank_page(width=400, height=600)
                writer.add_metadata({"/Title": f"Lab {label} v{number}"})
                pdf = BytesIO()
                writer.write(pdf)
                ref = ArchiveObject(cid, uuid4())
                expected[ref] = pdf.getvalue()
                store = LocalArchiveStore(root, keys=keys, active_key=key)
                info = store.put(ref, expected[ref])
                s.add(
                    ArchiveVersion(
                        id=ref.version_id,
                        company_id=cid,
                        document_id=doc.id,
                        created_by=user_id,
                        version_number=number,
                        original_filename="lab.pdf",
                        content_type="application/pdf",
                        byte_size=info.byte_size,
                        sha256_digest=info.sha256_digest,
                        storage_state="ready",
                    )
                )
    runtime = engine(work, SOURCE, RUNTIME)
    begin_login(runtime)
    credential = issue_session(runtime, IDENTITY)
    check(
        credential is not None
        and authenticate_session(runtime, credential.token) == user_id
    )
    exercise_archive_access(runtime, store, credential.token)
    return user_id, credential.token, expected


def exercise_archive_access(runtime, store, token):
    # Keep test-only dependencies out of the retained backup commands.
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from backend.app.auth.http import SESSION_COOKIE
    from backend.app.business_app import protect_business_api
    from backend.app.db.business_access import company_options

    origin = "https://lab.invalid"
    api = FastAPI()

    @api.post("/generate")
    def synthetic_answer():
        return {"answer": "Synthetic recovery test"}

    app = protect_business_api(api, runtime, origin, archive_store=store)
    with TestClient(app, base_url=origin) as client:
        client.headers.update({"Origin": origin, "Cookie": f"{SESSION_COOKIE}={token}"})
        companies = company_options(runtime, token)
        check(len(companies) == 2)
        context = companies[0]["context"]
        for company in companies:
            selected = client.post(
                "/business/select",
                headers={
                    "X-Eporedia-Context": context,
                    "X-Eporedia-Company": company["id"],
                },
            )
            check(selected.status_code == 200)
            context = selected.json()["context"]
            headers = {"X-Eporedia-Context": context}
            page = client.post("/archive/list", headers=headers, json={})
            check(
                page.status_code == 200 and page.json()["company_id"] == company["id"]
            )
            reply = client.post("/generate", headers=headers, json={})
            check(
                reply.status_code == 200
                and reply.json()["answer"] == "Synthetic recovery test"
            )
            refused = client.post("/rag/ask", headers=headers, json={})
            check(refused.status_code == 403)
            (doc,) = page.json()["documents"]
            denied = client.post(
                "/archive/download",
                headers={
                    **headers,
                    "X-Eporedia-Document": doc["document_id"],
                    "X-Eporedia-Version": doc["version_id"],
                },
            )
            check(
                denied.status_code == 403
                and "content-disposition" not in denied.headers
            )


def check_access(work, user_id, token, expected):
    runtime = engine(work, TARGET, RUNTIME)
    check(authenticate_session(runtime, token) is None)
    with Session(runtime) as s:
        verify_runtime(s)
        check(s.scalar(sa.select(ArchiveVersion.id)) is None)
    for cid in {ref.company_id for ref in expected}:
        with tenant_session(runtime, user_id=user_id, company_id=cid) as s:
            visible = set(s.scalars(sa.select(ArchiveVersion.id)))
            check(
                visible == {ref.version_id for ref in expected if ref.company_id == cid}
            )


def restore_database(work, pg, dump):
    """Rebuild the authenticated dump only inside the new temporary cluster."""
    # Template0 already supplies public. Retain the ACLs, data and policies
    # without issuing any DROP or requiring an existing database to be cleaned.

    toc = subprocess.check_output(
        [pg / "pg_restore", "--list"],
        input=dump,
        timeout=30,
        env={"LC_ALL": "C"},
        stderr=subprocess.DEVNULL,
    )
    selection = work / "restore.list"
    write_private(
        selection,
        b"".join(
            line
            for line in toc.splitlines(keepends=True)
            if not re.match(rb"^\d+;\s+\d+\s+\d+\s+SCHEMA - public\s", line)
        ),
    )
    run(
        pg / "pg_restore",
        "--no-owner",
        "--single-transaction",
        "--exit-on-error",
        "--no-password",
        "--use-list",
        selection,
        "-h",
        HOST,
        "-p",
        str(port(work)),
        "-U",
        OWNER,
        "--dbname",
        TARGET,
        data=dump,
        passfile=work / "pgpass",
    )
    # Upgrade legacy snapshots only inside this disposable recovery database.
    with engine(work, TARGET, OWNER).begin() as conn:
        versions = conn.scalars(
            sa.text("SELECT version_num FROM public.alembic_version")
        ).all()
        if versions in (["0012"], ["0013"], ["0014"], ["0015"]):
            cfg = Config("alembic.ini")
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, "0016")
            grant_runtime_reads(conn, schema="public", role=RUNTIME)
    with connect(work, TARGET) as db:
        check(db.execute("SELECT count(*) FROM auth_sessions").fetchone() == (0,))
        check(db.execute("SELECT count(*) FROM auth_login_attempts").fetchone() == (0,))
        return catalog(db)


def rehearse(work, pg):
    source = work / "originals"
    destination = work / "copies"
    source.mkdir(mode=0o700)
    destination.mkdir(mode=0o700)
    keys = {uuid4(): os.urandom(32) for _ in range(2)}
    ring = json.dumps(
        {
            "active_key": str(next(reversed(keys))),
            "keys": {
                str(k): base64.b64encode(v).decode("ascii") for k, v in keys.items()
            },
        }
    ).encode()
    secret = os.urandom(32)
    for name in ("source", "recovery"):
        write_private(work / (name + ".json"), ring)
        write_private(work / (name + ".key"), secret)
    user_id, token, expected = seed(work, source, keys)
    print("OK — 2 aziende fittizie, 4 versioni PDF e 2 chiavi di archivio.")
    auth_counts = "SELECT (SELECT count(*) FROM auth_sessions), (SELECT count(*) FROM auth_login_attempts)"
    with connect(work, SOURCE) as db:
        check(db.execute(auth_counts).fetchone() == (1, 1))
        backup = create_backup(
            db,
            source,
            work / "source.json",
            work / "source.key",
            destination,
            passfile=work / "pgpass",
        )
        # Simulate a later incomplete upload only in the disposable source.
        # Recovery must still reflect the previously completed snapshot.
        db.execute(
            "UPDATE archive_versions SET storage_state='pending' WHERE id=%s",
            (next(iter(expected)).version_id,),
        )
        try:
            catalog(db)
        except BackupError:
            pass
        else:
            raise BackupError("Versione incompleta accettata.")
    print("OK — copia cifrata verificata e catalogo incompleto rifiutato.")
    dump = open_database(backup, work / "recovery.key", backup_id=backup.name)
    versions = restore_database(work, pg, dump)
    with connect(work, TARGET) as db:
        check(db.execute("SELECT count(*) FROM archive_documents").fetchone() == (2,))
        check({ref for ref, _ in versions} == set(expected))
    with connect(work, TARGET) as db:
        events = db.execute(
            "SELECT action, user_id FROM auth_events ORDER BY action"
        ).fetchall()
        check(events == [("login.started", None), ("session.issued", user_id)])
        print(
            "OK — eventi di autenticazione recuperati senza ripristinare le sessioni."
        )
        rows = db.execute(
            "SELECT company_id, resource_id, user_id FROM audit_events "
            "WHERE action='archive.ready' AND outcome='success'"
        ).fetchall()
        check(len(rows) == len(expected))
        check(
            set(rows) == {(ref.company_id, ref.version_id, user_id) for ref in expected}
        )
        access = db.execute(
            "SELECT company_id, action, outcome, user_id, resource_id, site_id "
            "FROM audit_events WHERE action IN ('archive.list','archive.download')"
        ).fetchall()
        check(len(access) == 4)
        check(
            set(access)
            == {
                (cid, action, outcome, user_id, cid, None)
                for cid in {ref.company_id for ref in expected}
                for action, outcome in (
                    ("archive.list", "success"),
                    ("archive.download", "denied"),
                )
            }
        )
        business = db.execute(
            "SELECT company_id, action, outcome, user_id, resource_id, site_id "
            "FROM audit_events WHERE action IN ('assistant.generate','documents.ask')"
        ).fetchall()
        check(len(business) == 4)
        check(
            set(business)
            == {
                (cid, action, outcome, user_id, cid, None)
                for cid in {ref.company_id for ref in expected}
                for action, outcome in (
                    ("assistant.generate", "success"),
                    ("documents.ask", "denied"),
                )
            }
        )
    print("OK — operazioni business e rifiuti recuperati per entrambe le aziende.")
    print("OK — registro recuperato senza duplicare gli eventi di archivio.")
    print(
        "OK — letture del catalogo e download negati verificati per entrambe le aziende."
    )
    restored = work / "restored"
    recovery = work / "recovery.json"
    copy_versions(store_at(backup / "objects", recovery), versions, restored)
    store = store_at(restored, recovery)
    verify_versions(store, versions)
    for ref, info in versions:
        check(store.read(ref, info) == expected[ref])
    print(
        "OK — ripristino in un database vuoto e confronto di tutti i PDF byte per byte."
    )
    check_access(work, user_id, token, expected)
    print("OK — isolamento tra aziende, sessioni e tentativi di accesso esclusi.")


def main():
    if len(sys.argv) != 1:
        raise SystemExit("Uso: python -m scripts.backup_lab")
    os.umask(0o077)
    for name in tuple(os.environ):
        if name.startswith("PG"):
            del os.environ[name]
    with TemporaryDirectory(prefix="eporedia-lab-", dir="/tmp") as name:
        work = Path(name)
        with cluster(work) as pg:
            rehearse(work, pg)
    print("OK — laboratorio temporaneo rimosso.")


if __name__ == "__main__":
    try:
        main()
    except BackupError as exc:
        raise SystemExit(str(exc)) from None
    except subprocess.SubprocessError as exc:
        utility = Path(exc.cmd[0]).name
        raise SystemExit(f"Errore del laboratorio durante {utility}.") from None
    except (OSError, RuntimeError, psycopg.Error, sa.exc.SQLAlchemyError) as exc:
        raise SystemExit(f"Laboratorio interrotto ({type(exc).__name__}).") from None
