"""Private, disposable Keycloak browser test. Run from the repository root."""

import base64
import hashlib
import io
import json
import os
import secrets
import signal
import socket
import ssl
import subprocess
import sys
import tarfile
import time
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from cryptography import x509
from cryptography.hazmat.primitives import serialization

from backend.app.db.models import (
    Company,
    Membership,
    Role,
    RoleAssignment,
    RolePermission,
    User,
)
from backend.app.db.runtime import grant_runtime_reads

IMAGE = "quay.io/keycloak/keycloak:26.8.3"
PROVIDER = "https://127.0.0.1:18443"
ISSUER = PROVIDER + "/realms/eporedia-lab"
BASE = ISSUER + "/protocol/openid-connect"
APP = "https://localhost:3443"
CALLBACK = APP + "/api/auth/callback"
CLIENT = "eporedia-lab"
AUTH = "http://127.0.0.1:18001"
BUSINESS = "http://127.0.0.1:18002"
STATE = Path.home() / ".local/share/eporedia/dev-postgres"


class LabError(Exception):
    """Only raise with a safe, fixed diagnostic."""


def info(message):
    print(message, flush=True)


def certificate(folder, label, san):
    """Generate a distinct temporary self-signed development leaf."""
    key = folder / (label + ".key")
    cert = folder / (label + ".crt")
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=" + label,
            "-addext",
            "subjectAltName=" + san,
            "-addext",
            "basicConstraints=critical,CA:FALSE",
            "-addext",
            "extendedKeyUsage=serverAuth",
            "-keyout",
            str(key),
            "-out",
            str(cert),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=30,
    )
    public = x509.load_pem_x509_certificate(cert.read_bytes()).public_key()
    der = public.public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return base64.b64encode(hashlib.sha256(der).digest()).decode("ascii")


def realm(subject, secret, passwords):
    users = []
    for name, password in passwords.items():
        users.append(
            {
                "id": subject if name == "marta" else str(uuid4()),
                "username": name,
                "enabled": True,
                "firstName": name.title(),
                "lastName": "Demo",
                "email": name + "@example.invalid",
                "emailVerified": True,
                "requiredActions": [],
                "credentials": [
                    {"type": "password", "value": password, "temporary": False}
                ],
            }
        )
    return {
        "realm": "eporedia-lab",
        "enabled": True,
        "sslRequired": "all",
        "registrationAllowed": False,
        "resetPasswordAllowed": False,
        "defaultSignatureAlgorithm": "RS256",
        "accessTokenLifespan": 300,
        "clients": [
            {
                "clientId": CLIENT,
                "enabled": True,
                "protocol": "openid-connect",
                "publicClient": False,
                "clientAuthenticatorType": "client-secret",
                "secret": secret,
                "redirectUris": [CALLBACK],
                "standardFlowEnabled": True,
                "implicitFlowEnabled": False,
                "directAccessGrantsEnabled": False,
                "serviceAccountsEnabled": False,
                "attributes": {
                    "pkce.code.challenge.method": "S256",
                    "exclude.issuer.from.auth.response": "false",
                    "id.token.signed.response.alg": "RS256",
                },
            }
        ],
        "users": users,
    }


def container_files(folder, settings):
    """Send only provider material to the temporary container via stdin."""
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w") as archive:
        for name, value in [
            ("data", None),
            ("data/import", None),
            ("data/import/eporedia-lab-realm.json", json.dumps(settings).encode()),
            ("lab.key", (folder / "provider.key").read_bytes()),
            ("lab.crt", (folder / "provider.crt").read_bytes()),
        ]:
            entry = tarfile.TarInfo(name)
            entry.uid, entry.gid = 1000, 0
            if value is None:
                entry.type, entry.mode = tarfile.DIRTYPE, 0o750
                archive.addfile(entry)
            else:
                entry.size, entry.mode = len(value), 0o440
                archive.addfile(entry, io.BytesIO(value))
    return data.getvalue()


def docker(*args, payload=None):
    return (
        subprocess.run(
            ["docker", *args],
            input=payload,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=45,
            check=True,
        )
        .stdout.decode()
        .strip()
    )


def metadata(folder, container=None):
    context = ssl.create_default_context(cafile=str(folder / "provider.crt"))
    for attempt in range(90):
        conn = HTTPSConnection("127.0.0.1", 18443, context=context, timeout=3)
        try:
            conn.request("GET", "/realms/eporedia-lab/.well-known/openid-configuration")
            response = conn.getresponse()
            if response.status == 200:
                return json.loads(response.read(131072))
        except ssl.SSLCertVerificationError:
            raise LabError("Certificato HTTPS di Keycloak non valido.") from None
        except (OSError, HTTPException):
            pass
        finally:
            conn.close()
        if container and attempt % 3 == 2:
            status = docker("inspect", "--format", "{{.State.Status}}", container)
            if status != "running":
                raise LabError("Keycloak si è fermato durante l'avvio: " + status)
        if attempt in (14, 29, 59):
            info("Avvio del servizio di identità ancora in corso…")
        time.sleep(2)
    raise LabError("Keycloak non ha risposto entro il tempo previsto.")


def check_metadata(data):
    for field, value in {
        "issuer": ISSUER,
        "authorization_endpoint": BASE + "/auth",
        "token_endpoint": BASE + "/token",
        "jwks_uri": BASE + "/certs",
    }.items():
        if data.get(field) != value:
            raise LabError("Endpoint OIDC inatteso: " + field)
    for field, value in {
        "code_challenge_methods_supported": "S256",
        "token_endpoint_auth_methods_supported": "client_secret_basic",
        "id_token_signing_alg_values_supported": "RS256",
        "response_types_supported": "code",
    }.items():
        if value not in data.get(field, []):
            raise LabError("Requisito OIDC mancante: " + field)
    if data.get("authorization_response_iss_parameter_supported") is not True:
        raise LabError("Il provider non conferma il parametro iss nella risposta.")


@contextmanager
def keycloak(folder, settings):
    name = "eporedia-oidc-" + uuid4().hex[:12]
    info("Avvio Keycloak temporaneo " + name)
    try:
        try:
            image = docker("image", "inspect", "--format", "{{.Id}}", IMAGE)
        except subprocess.CalledProcessError:
            raise LabError("Immagine mancante. Esegui docker pull " + IMAGE) from None
        docker(
            "create",
            "--name",
            name,
            "--memory=1536m",
            "--publish",
            "127.0.0.1:18443:8443",
            "--log-driver=none",
            image,
            "start-dev",
            "--hostname=" + PROVIDER,
            "--http-enabled=false",
            "--https-certificate-file=/opt/keycloak/lab.crt",
            "--https-certificate-key-file=/opt/keycloak/lab.key",
            "--import-realm",
        )
    except subprocess.CalledProcessError:
        raise LabError(
            "Creazione del container non riuscita. Controlla Docker."
        ) from None
    try:
        docker(
            "cp",
            "-a",
            "-",
            name + ":/opt/keycloak/",
            payload=container_files(folder, settings),
        )
        docker("start", name)
        check_metadata(metadata(folder, name))
        info("OK — metadati OIDC, HTTPS, PKCE S256 e RS256.")
        yield
    finally:
        docker("rm", "-f", "-v", name)
        info("Container Keycloak rimosso.")


def test_url(role):
    name = "eporedia_test_" + role
    return sa.URL.create(
        "postgresql+psycopg",
        username=name,
        password=(STATE / (name + ".key")).read_text().strip(),
        host="127.0.0.1",
        port=55435,
        database="eporedia_test",
        query={"connect_timeout": "5"},
    )


@contextmanager
def database(subject, *, archive_permissions=False):
    """Reuse the local test cluster; isolate all rows in a fresh schema."""
    schema = "oidc_" + uuid4().hex
    runtime = test_url("runtime")
    owner = sa.create_engine(
        test_url("owner"), hide_parameters=True, poolclass=sa.pool.NullPool
    )
    try:
        with owner.begin() as conn:
            if conn.scalar(sa.text("SELECT current_database()")) != "eporedia_test":
                raise LabError("Database di test inatteso.")
            conn.execute(sa.schema.CreateSchema(schema))
            conn.exec_driver_sql(f'SET LOCAL search_path TO "{schema}"')
            cfg = Config("alembic.ini")
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, "head")
            grant_runtime_reads(conn, schema=schema, role=runtime.username)
            user = conn.scalar(
                sa.insert(User.__table__)
                .values(issuer=ISSUER, subject=subject, name="Marta Demo")
                .returning(User.id)
            )
            for name in ("Alfa Demo", "Beta Demo"):
                company = conn.scalar(
                    sa.insert(Company.__table__).values(name=name).returning(Company.id)
                )
                conn.execute(
                    sa.insert(Membership.__table__).values(
                        company_id=company, user_id=user, status="active"
                    )
                )
                if name == "Alfa Demo":
                    role = conn.scalar(
                        sa.insert(Role.__table__)
                        .values(company_id=company, name="Synthetic operator")
                        .returning(Role.id)
                    )
                    conn.execute(
                        sa.insert(RolePermission.__table__),
                        [
                            {
                                "company_id": company,
                                "role_id": role,
                                "permission_code": code,
                            }
                            for code in (
                                "assistant.generate",
                                "documents.upload",
                                "documents.read",
                                "documents.ask",
                                "audit.read",
                                *(
                                    (
                                        "archive.read",
                                        "archive.upload",
                                        "archive.download",
                                        "archive.ask",
                                    )
                                    if archive_permissions
                                    else ()
                                ),
                            )
                        ],
                    )
                    conn.execute(
                        sa.insert(RoleAssignment.__table__).values(
                            company_id=company,
                            role_id=role,
                            user_id=user,
                            scope="company",
                        )
                    )
        try:
            url = runtime.update_query_dict({"options": "-c search_path=" + schema})
            yield url.render_as_string(hide_password=False)
        finally:
            with owner.begin() as conn:
                conn.execute(sa.schema.DropSchema(schema, cascade=True))
            info("Schema PostgreSQL temporaneo rimosso.")
    finally:
        owner.dispose()


def child_env():
    return {
        key: os.environ[key]
        for key in (
            "PATH",
            "HOME",
            "LANG",
            "PLAYWRIGHT_BROWSERS_PATH",
            "LD_LIBRARY_PATH",
        )
        if key in os.environ
    }


@contextmanager
def backend(folder, runtime_url, secret, *, business=False, archive_env=None):
    if archive_env is not None and not business:
        raise LabError("La configurazione archivio richiede il servizio business.")
    port = 18002 if business else 18001
    target = (
        "backend.app.business_app:create_business_app"
        if archive_env is not None
        else (
            "scripts.oidc_business_lab:create_lab_app"
            if business
            else "backend.app.auth_app:create_auth_app"
        )
    )
    env = {
        **child_env(),
        "SSL_CERT_FILE": str(folder / "provider.crt"),
        "EPOREDIA_RUNTIME_DATABASE_URL": runtime_url,
        "EPOREDIA_AUTH_PUBLIC_ORIGIN": APP,
        "EPOREDIA_OIDC_ISSUER": ISSUER,
        "EPOREDIA_OIDC_AUTHORIZATION_ENDPOINT": BASE + "/auth",
        "EPOREDIA_OIDC_TOKEN_ENDPOINT": BASE + "/token",
        "EPOREDIA_OIDC_JWKS_URI": BASE + "/certs",
        "EPOREDIA_OIDC_REDIRECT_URI": CALLBACK,
        "EPOREDIA_OIDC_CLIENT_ID": CLIENT,
        "EPOREDIA_OIDC_CLIENT_SECRET": secret,
    }
    if archive_env is not None:
        env.update(archive_env)
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            target,
            "--factory",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--no-access-log",
            "--no-proxy-headers",
        ],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(60):
            if process.poll() is not None:
                break
            conn = HTTPConnection("127.0.0.1", port, timeout=2)
            ready = False
            try:
                conn.request("GET", "/health" if business else "/auth/session")
                reply = conn.getresponse()
                ready = (
                    reply.status == 200
                    and reply.getheader("X-Eporedia-Protected") == "1"
                    if business
                    else reply.status == 401
                )
            except (OSError, HTTPException):
                pass
            finally:
                conn.close()
            if ready:
                info(
                    "OK — servizio business protetto."
                    if business
                    else "OK — servizio di autenticazione e sessione anonima."
                )
                yield
                return
            time.sleep(0.5)
        raise LabError("Avvio FastAPI non riuscito.")
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def browser(folder, pins, passwords):
    env = {
        **child_env(),
        "NODE_ENV": "production",
        "NEXT_TELEMETRY_DISABLED": "1",
        "EPOREDIA_AUTH_SERVICE_URL": AUTH,
        "EPOREDIA_BUSINESS_SERVICE_URL": BUSINESS,
        "EPOREDIA_AUTH_PUBLIC_ORIGIN": APP,
        "EPOREDIA_AUTH_AUTHORIZATION_ENDPOINT": BASE + "/auth",
    }
    result = subprocess.run(
        ["node", "scripts/oidc-smoke.mjs"],
        cwd="frontend",
        env=env,
        input=json.dumps({"folder": str(folder), "pins": pins, "passwords": passwords}),
        text=True,
        check=False,
        timeout=240,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    # Do not echo arbitrary server/browser diagnostics, which may contain URLs.
    for line in result.stdout.splitlines():
        if line.startswith("LAB:") and len(line) < 120:
            info(line)
    if (
        result.returncode
        or "LAB: OK — controllo browser completato" not in result.stdout.splitlines()
    ):
        raise LabError("Prova browser interrotta. Segnala l'ultima fase LAB.")


def main():
    if sys.argv[1:] not in ([], ["--provider-only"]):
        raise LabError("Usage: python -m scripts.oidc_smoke [--provider-only]")
    full = not sys.argv[1:]
    if full and not Path("frontend/.next/BUILD_ID").is_file():
        raise LabError("Esegui prima npm run build nella cartella frontend.")
    for port in ([18443, 18001, 18002, 3443] if full else [18443]):
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                raise LabError(f"Porta locale {port} non disponibile.") from None
    os.umask(0o077)
    subject = str(uuid4())
    secret = secrets.token_hex(32)
    passwords = {name: secrets.token_urlsafe(24) for name in ("marta", "ospite")}
    with TemporaryDirectory(prefix="eporedia-oidc-") as temp:
        folder = Path(temp)
        pins = [certificate(folder, "provider", "IP:127.0.0.1")]
        with keycloak(folder, realm(subject, secret, passwords)):
            if full:
                pins.append(certificate(folder, "app", "DNS:localhost"))
                with (
                    database(subject) as url,
                    backend(folder, url, secret),
                    backend(folder, url, secret, business=True),
                ):
                    info("Prova browser in corso…")
                    browser(folder, pins, passwords)
    info("OK — verifica completata.")


def stop(_signum, _frame):
    raise KeyboardInterrupt


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, stop)
    try:
        main()
    except LabError as error:
        sys.exit(str(error))
    except KeyboardInterrupt:
        sys.exit("Verifica interrotta.")
    except Exception as error:  # noqa: BLE001 - suppress sensitive diagnostics
        sys.exit("Verifica non completata: " + type(error).__name__)
