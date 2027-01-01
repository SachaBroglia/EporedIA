"""Private, disposable, synthetic EporedIA preview; no deployed data."""

import argparse
import base64
import hashlib
import json
import os
import secrets
import signal
import socket
import stat
import subprocess
import sys
from pathlib import Path
from ssl import PEM_cert_to_DER_cert
from tempfile import TemporaryDirectory
from threading import Timer
from uuid import UUID, uuid4

from scripts.ai_eval import fixture_pdf, load_corpus

DOCUMENTS = (
    ("cal-invoice", "Fattura sintetica - CAL-2027-001", "invoice"),
    ("cal-contract", "Contratto sintetico", "contract"),
    ("eval-delivery", "DDT sintetico - EVA-DDT-08", "other"),
    ("eval-count", "Ricezione fisica sintetica", "receipt"),
    ("eval-parts", "Catalogo ricambi sintetico", "other"),
)
PORTS = (18443, 18001, 18002, 3443)


def demo_documents(corpus):
    """Use only the versioned evaluation fixtures, never arbitrary local files."""
    return tuple(
        {
            "title": title,
            "category": category,
            "filename": corpus["documents"][key]["filename"],
            "content": fixture_pdf(corpus["documents"][key]["pages"]),
        }
        for key, title, category in DOCUMENTS
    )


def archive_configuration(folder):
    """Generate an independent archive key and root in a private directory."""
    if (
        not folder.is_absolute()
        or folder.is_symlink()
        or folder.stat().st_uid != os.geteuid()
        or stat.S_IMODE(folder.stat().st_mode) != 0o700
    ):
        raise ValueError("A private absolute temporary directory is required.")
    root = folder / "objects"
    key_file = folder / "archive-key.json"
    root.mkdir(mode=0o700)
    key = str(uuid4())
    data = {
        "active_key": key,
        "keys": {key: base64.b64encode(secrets.token_bytes(32)).decode("ascii")},
    }
    fd = os.open(key_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        json.dump(data, stream)
    return {
        "EPOREDIA_ARCHIVE_ROOT": str(root),
        "EPOREDIA_ARCHIVE_KEY_FILE": str(key_file),
        "EPOREDIA_ARCHIVE_AI_ENABLED": "1",
        "EPOREDIA_ARCHIVE_INDEX_CACHE": "1",
        "OLLAMA_URL": "http://127.0.0.1:11434",
        "OLLAMA_MODEL": "qwen3:1.7b",
        "OLLAMA_EMBEDDING_MODEL": "qwen3-embedding:0.6b",
        "OLLAMA_TIMEOUT": "120",
        "OLLAMA_EMBEDDING_TIMEOUT": "120",
    }


def validate_runtime_url(url):
    options = url.query.get("options", "")
    if (
        url.database != "eporedia_test"
        or url.username != "eporedia_test_runtime"
        or url.host != "127.0.0.1"
        or url.port != 55435
        or not isinstance(options, str)
        or not options.startswith("-c search_path=oidc_")
        or len(options.removeprefix("-c search_path=oidc_")) != 32
        or any(
            char not in "0123456789abcdef"
            for char in options.removeprefix("-c search_path=oidc_")
        )
    ):
        raise ValueError("The preview requires its disposable runtime schema.")


def seed_archive(runtime_url, subject, configuration):
    # Optional database dependencies are required only for the actual preview.
    import sqlalchemy as sa

    from backend.app.archive.config import load_archive_store
    from backend.app.archive.workflow import UploadMetadata, store_new_document
    from backend.app.auth.oidc import VerifiedIdentity
    from backend.app.db.business_access import company_options, select_company
    from backend.app.db.sessions import issue_session, revoke_session
    from scripts.oidc_smoke import ISSUER

    url = sa.make_url(runtime_url)
    validate_runtime_url(url)
    engine = sa.create_engine(url, hide_parameters=True, pool_size=1, max_overflow=0)
    try:
        # Seed through the actual restricted session and archive workflow.
        store = load_archive_store(configuration)
        credential = issue_session(engine, VerifiedIdentity(ISSUER, subject, None))
        if store is None or credential is None:
            raise RuntimeError("The preview archive could not be initialized.")
        token = credential.token
        try:
            companies = company_options(engine, token)
            if sorted(item["name"] for item in companies) != ["Alfa Demo", "Beta Demo"]:
                raise RuntimeError("Unexpected preview companies.")
            alfa = next(item for item in companies if item["name"] == "Alfa Demo")
            context = select_company(
                engine, token, UUID(alfa["context"]), UUID(alfa["id"])
            )
            manifest = []
            for item in demo_documents(load_corpus()):
                receipt = store_new_document(
                    engine,
                    store,
                    token=token,
                    context=context,
                    request_id=uuid4(),
                    metadata=UploadMetadata(
                        item["title"],
                        item["category"],
                        item["filename"],
                        "application/pdf",
                    ),
                    content=item["content"],
                )
                manifest.append(
                    {
                        "title": item["title"],
                        "document_id": str(receipt.document_id),
                        "version_id": str(receipt.version_id),
                        "sha256": hashlib.sha256(item["content"]).hexdigest(),
                    }
                )
            return manifest
        finally:
            revoke_session(engine, token)
    finally:
        engine.dispose()


def free_ports():
    for port in PORTS:
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", port))


def preview_frontend(folder, pins, password, manifest, *, serve):
    from scripts.oidc_smoke import APP, AUTH, BASE, BUSINESS, child_env, info

    env = {
        **child_env(),
        "NODE_ENV": "production",
        "NEXT_TELEMETRY_DISABLED": "1",
        "EPOREDIA_AUTH_SERVICE_URL": AUTH,
        "EPOREDIA_BUSINESS_SERVICE_URL": BUSINESS,
        "EPOREDIA_AUTH_PUBLIC_ORIGIN": APP,
        "EPOREDIA_AUTH_AUTHORIZATION_ENDPOINT": BASE + "/auth",
    }
    args = ["node", "scripts/private-demo.mjs"]
    payload = json.dumps(
        {
            "folder": str(folder),
            "pins": pins,
            "password": password if not serve else None,
            "documents": manifest,
            "serve": serve,
        }
    )

    def marker(line):
        line = line.strip()
        if line.startswith("PREVIEW:") and len(line) < 160:
            info(line)
            return line
        return None

    if not serve:
        result = subprocess.run(
            args,
            cwd="frontend",
            env=env,
            input=payload,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=240,
            check=False,
        )
        markers = [marker(line) for line in result.stdout.splitlines()]
        if (
            result.returncode
            or "PREVIEW: READY" not in markers
            or "PREVIEW: Controllo browser completato" not in markers
        ):
            raise RuntimeError("The private frontend check failed.")
        return

    process = subprocess.Popen(
        args,
        cwd="frontend",
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    startup = Timer(120, process.terminate)
    startup.daemon = True
    startup.start()
    try:
        assert process.stdin is not None and process.stdout is not None
        process.stdin.write(payload)
        process.stdin.close()
        ready = False
        for line in process.stdout:
            if marker(line) == "PREVIEW: READY":
                if ready:
                    raise RuntimeError("Repeated preview readiness marker.")
                ready = True
                startup.cancel()
                info("Demo privata: " + APP + "/it")
                for label in ("app", "provider"):
                    der = PEM_cert_to_DER_cert((folder / (label + ".crt")).read_text())
                    fingerprint = hashlib.sha256(der).hexdigest()
                    info(f"Certificato {label} SHA-256: {fingerprint}")
                info("Utente fittizio: marta")
                info("Password temporanea: " + password)
                info("Non condividere la password. CTRL+C per terminare.")
        if process.wait(timeout=10) or not ready:
            raise RuntimeError("The private frontend server failed.")
    finally:
        startup.cancel()
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--serve", action="store_true")
    args = parser.parse_args()
    from scripts.oidc_smoke import (
        backend,
        certificate,
        database,
        info,
        keycloak,
        realm,
    )

    if not Path("frontend/.next/BUILD_ID").is_file():
        raise RuntimeError("Build the Next.js frontend first.")
    free_ports()
    os.umask(0o077)
    subject = str(uuid4())
    secret = secrets.token_hex(32)
    passwords = {name: secrets.token_urlsafe(24) for name in ("marta", "ospite")}
    with TemporaryDirectory(prefix="eporedia-preview-") as directory:
        folder = Path(directory)
        pins = [
            certificate(folder, "provider", "IP:127.0.0.1"),
            certificate(folder, "app", "DNS:localhost"),
        ]
        settings = archive_configuration(folder)
        with (
            keycloak(folder, realm(subject, secret, passwords)),
            database(subject, archive_permissions=True) as url,
        ):
            manifest = seed_archive(url, subject, settings)
            info(f"OK — {len(manifest)} documenti sintetici cifrati.")
            with (
                backend(folder, url, secret),
                backend(folder, url, secret, business=True, archive_env=settings),
            ):
                preview_frontend(
                    folder, pins, passwords["marta"], manifest, serve=args.serve
                )
    info("OK — demo temporanea rimossa.")


def stop(_signum, _frame):
    raise KeyboardInterrupt


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, stop)
    try:
        main()
    except KeyboardInterrupt:
        print("Demo interrotta; risorse temporanee rimosse.")
    except Exception as error:  # noqa: BLE001 - never disclose credentials
        sys.exit("Demo non completata: " + type(error).__name__)
