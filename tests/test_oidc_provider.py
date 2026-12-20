"""OIDC configuration, transport and code exchange without live credentials."""

import ssl
import time
from base64 import b64decode
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from email.message import Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import ip_address
from threading import Thread
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import HTTPSHandler, ProxyHandler, Request

import jwt
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from backend.app.auth import provider
from backend.app.auth.oidc import IdentityVerificationError, new_login_challenge
from backend.app.auth.provider import (
    LoginError,
    ProviderConfig,
    ProviderError,
    authorization_url,
    exchange_and_verify,
    load_provider_config,
    parse_callback,
)
from backend.app.auth.sessions import new_secret


@pytest.fixture
def config():
    return ProviderConfig(
        issuer="https://identity.example.invalid/realm",
        authorization_endpoint="https://identity.example.invalid/realm/auth",
        token_endpoint="https://identity.example.invalid/realm/token",
        jwks_uri="https://identity.example.invalid/realm/keys",
        redirect_uri="https://app.example.invalid/api/auth/callback",
        client_id="eporedia:demo",
        client_secret="disposable+secret:for/test",
    )


@pytest.fixture
def clear_environment(monkeypatch):
    for name in provider._ENV_FIELDS.values():
        monkeypatch.delenv(name, raising=False)


def test_absent_environment_disables_provider(clear_environment):
    assert load_provider_config() is None


def test_partial_environment_fails_closed(clear_environment, monkeypatch):
    monkeypatch.setenv("EPOREDIA_OIDC_ISSUER", "https://identity.example.invalid")
    with pytest.raises(ValueError, match="Incomplete"):
        load_provider_config()


def test_complete_environment_loads_exact_configuration(
    clear_environment, monkeypatch, config
):
    for field, name in provider._ENV_FIELDS.items():
        monkeypatch.setenv(name, getattr(config, field))
    assert load_provider_config() == config
    assert config.client_secret not in repr(config)


@pytest.mark.parametrize(
    "field,value",
    [
        ("issuer", "http://identity.example.invalid/realm"),
        ("issuer", "https://identity.example.invalid/realm?x=1"),
        ("issuer", "https://identity.example.invalid/realm#fragment"),
        ("issuer", "https://user:pass@identity.example.invalid/realm"),
        ("issuer", "https://identity.example.invalid:99999/realm"),
        ("issuer", "https://identity.example.invalid:0/realm"),
        ("issuer", "https://identity.example.invalid\\realm"),
        ("issuer", "https://identity.example.invalid\n/realm"),
        ("token_endpoint", "https://attacker.example.invalid/token"),
        ("token_endpoint", "https://identity.example.invalid:444/token"),
        ("jwks_uri", "http://identity.example.invalid/keys"),
        ("authorization_endpoint", "https://identity.example.invalid/realm/token"),
        ("redirect_uri", "http://app.example.invalid/callback"),
        ("redirect_uri", "https://app.example.invalid/callback?next=evil"),
        ("redirect_uri", "https://app.example.invalid/callback#fragment"),
        ("client_id", ""),
        ("client_secret", "short"),
        ("client_secret", "x" * 4097),
    ],
)
def test_unsafe_or_incompatible_configuration_rejected(config, field, value):
    with pytest.raises(ValueError, match="OIDC"):
        replace(config, **{field: value})


def test_issuer_may_be_at_root_and_redirect_uri_on_application_origin(config):
    changed = replace(config, issuer="https://identity.example.invalid")
    assert changed.redirect_uri == config.redirect_uri


def test_authorization_url_contains_only_fixed_flow_parameters(config):
    challenge = new_login_challenge()
    url = authorization_url(config, challenge)
    assert url.startswith(config.authorization_endpoint + "?")
    assert parse_qs(urlsplit(url).query) == {
        "response_type": ["code"],
        "response_mode": ["query"],
        "client_id": [config.client_id],
        "redirect_uri": [config.redirect_uri],
        "scope": ["openid"],
        "state": [challenge.state],
        "nonce": [challenge.nonce],
        "code_challenge": [challenge.code_challenge],
        "code_challenge_method": ["S256"],
    }
    assert challenge.code_verifier not in url
    assert config.client_secret not in url


def test_callback_parses_code_and_issuer_with_optional_extension(config):
    state = new_secret()
    callback = parse_callback(
        urlencode(
            {
                "state": state,
                "code": "demo-code+123",
                "iss": config.issuer,
                "session_state": "extension",
            }
        )
    )
    assert callback.state == state
    assert callback.code == "demo-code+123"
    assert callback.issuer == config.issuer
    assert callback.code not in repr(callback)


def test_error_callback_does_not_expose_provider_error_description():
    state = new_secret()
    callback = parse_callback(
        urlencode(
            {"state": state, "error": "access_denied", "error_description": "private"}
        )
    )
    assert callback.state == state and callback.code is None
    assert "private" not in repr(callback)


@pytest.mark.parametrize(
    "fragment",
    [
        "",
        "&code=x",
        "&code=&iss=https%3A%2F%2Fexample.invalid",
        "&error=",
        "&code=x&error=access_denied",
        "&state=duplicate&code=x&iss=https%3A%2F%2Fexample.invalid",
        "&code=x&code=y&iss=https%3A%2F%2Fexample.invalid",
        "&code=x&iss=a&iss=b",
        "&code=%GG&iss=https%3A%2F%2Fexample.invalid",
        "&code=%FF&iss=https%3A%2F%2Fexample.invalid",
        "&code=%00&iss=https%3A%2F%2Fexample.invalid",
        "&code=x&iss=https%3A%2F%2Fexample.invalid&"
        + "&".join(f"a{i}=x" for i in range(16)),
        "&code=" + "a" * 16_384,
    ],
)
def test_malformed_callback_rejected(fragment):
    with pytest.raises(LoginError, match="Login failed"):
        parse_callback("state=" + new_secret() + fragment)


@pytest.mark.parametrize(
    "query", [None, 42, "", "code=x&iss=y", "state=short&error=denied"]
)
def test_callback_requires_valid_state(query):
    with pytest.raises(LoginError):
        parse_callback(query)


class FakeResponse:
    def __init__(
        self, body, *, status=200, content_type="application/json", encoding=None
    ):
        self.body = body
        self.status = status
        self.headers = Message()
        if content_type is not None:
            self.headers["Content-Type"] = content_type
        if encoding is not None:
            self.headers["Content-Encoding"] = encoding
        self.read_limit = None

    def getcode(self):
        return self.status

    def read(self, limit):
        self.read_limit = limit
        return self.body[:limit]

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        pass


def fake_opener(monkeypatch, response=None, error=None):
    seen = {}

    class Opener:
        def open(self, request, timeout):
            seen.update(request=request, timeout=timeout)
            if error is not None:
                raise error
            return response

    def build(*handlers):
        seen["handlers"] = handlers
        return Opener()

    monkeypatch.setattr(provider, "build_opener", build)
    return seen


def test_transport_uses_verified_tls_no_proxies_or_redirects(monkeypatch):
    response = FakeResponse(b'{"keys":[]}')
    seen = fake_opener(monkeypatch, response)
    request = Request("https://identity.example.invalid/keys")
    assert provider._request_json(request, media_types=("application/json",)) == {
        "keys": []
    }
    assert response.read_limit == provider.MAX_RESPONSE_BYTES + 1
    assert seen["timeout"] == provider.SOCKET_TIMEOUT_SECONDS
    proxy, redirect, tls = seen["handlers"]
    assert isinstance(proxy, ProxyHandler) and proxy.proxies == {}
    assert (
        redirect.redirect_request(
            request, None, 307, "Redirect", None, "https://other.invalid"
        )
        is None
    )
    assert isinstance(tls, HTTPSHandler)
    assert tls._context.verify_mode == ssl.CERT_REQUIRED and tls._context.check_hostname


@pytest.mark.parametrize(
    "response",
    [
        FakeResponse(b'{"ok":true}', status=201),
        FakeResponse(b'{"ok":true}', content_type="text/html"),
        FakeResponse(b'{"ok":true}', content_type=None),
        FakeResponse(b'{"ok":true}', encoding="gzip"),
        FakeResponse(b"x" * (provider.MAX_RESPONSE_BYTES + 1)),
        FakeResponse(b'{"a":1,"a":2}'),
        FakeResponse(b'{"value":NaN}'),
        FakeResponse(b"[]"),
        FakeResponse(b"not-json"),
        FakeResponse(b"\xff"),
    ],
)
def test_transport_rejects_bad_provider_responses(monkeypatch, response):
    fake_opener(monkeypatch, response)
    with pytest.raises(ProviderError, match="Identity provider request failed"):
        provider._request_json(
            Request("https://identity.example.invalid/token"),
            media_types=("application/json",),
        )


@pytest.mark.parametrize(
    "error",
    [
        URLError("private-provider-error"),
        TimeoutError("private-provider-error"),
        HTTPError(
            "https://identity.example.invalid/token",
            307,
            "private-provider-error",
            {},
            None,
        ),
    ],
)
def test_transport_errors_are_sanitized(monkeypatch, error):
    fake_opener(monkeypatch, error=error)
    with pytest.raises(ProviderError, match="Identity provider request failed") as exc:
        provider._request_json(
            Request("https://identity.example.invalid/token"),
            media_types=("application/json",),
        )
    assert "private-provider-error" not in str(exc.value)
    assert exc.value.__suppress_context__


@pytest.fixture(scope="module")
def signing_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def signed_exchange(monkeypatch, config, challenge, signing_key, *, overrides=None):
    now = int(time.time())
    claims = {
        "iss": config.issuer,
        "sub": "Marta",
        "aud": config.client_id,
        "iat": now,
        "exp": now + 300,
        "nonce": challenge.nonce,
    } | (overrides or {})
    key = jwt.algorithms.RSAAlgorithm.to_jwk(signing_key.public_key(), as_dict=True)
    key.update(kid="demo-key", alg="RS256", use="sig")
    token = jwt.encode(
        claims, signing_key, algorithm="RS256", headers={"kid": "demo-key"}
    )
    calls = []

    def request_json(request, *, media_types):
        calls.append(request)
        if request.full_url == config.token_endpoint:
            return {
                "id_token": token,
                "access_token": "unused-access",
                "refresh_token": "unused-refresh",
                "token_type": "Bearer",
            }
        assert request.full_url == config.jwks_uri
        return {"keys": [key]}

    monkeypatch.setattr(provider, "_request_json", request_json)
    return calls


def test_successful_code_exchange_sends_exact_form_and_verifies_identity(
    monkeypatch, config, signing_key
):
    challenge = new_login_challenge()
    calls = signed_exchange(monkeypatch, config, challenge, signing_key)
    identity = exchange_and_verify(config, code="one-use-code", challenge=challenge)
    assert (identity.issuer, identity.subject) == (config.issuer, "Marta")
    assert len(calls) == 2
    token_request, keys_request = calls
    assert token_request.get_method() == "POST"
    assert parse_qs(token_request.data.decode("ascii")) == {
        "grant_type": ["authorization_code"],
        "code": ["one-use-code"],
        "redirect_uri": [config.redirect_uri],
        "code_verifier": [challenge.code_verifier],
    }
    assert b64decode(token_request.get_header("Authorization").split()[1]).decode() == (
        "eporedia%3Ademo:disposable%2Bsecret%3Afor%2Ftest"
    )
    assert keys_request.get_method() == "GET"
    assert keys_request.data is None
    assert keys_request.get_header("Authorization") is None
    assert not hasattr(identity, "access_token")
    assert not hasattr(identity, "refresh_token")


@pytest.mark.parametrize(
    "overrides",
    [
        {"nonce": "wrong"},
        {"iss": "https://other.example.invalid"},
        {"aud": "wrong-client"},
        {"exp": 1},
    ],
)
def test_provider_response_requires_verified_identity(
    monkeypatch, config, signing_key, overrides
):
    challenge = new_login_challenge()
    signed_exchange(monkeypatch, config, challenge, signing_key, overrides=overrides)
    with pytest.raises(IdentityVerificationError):
        exchange_and_verify(config, code="one-use-code", challenge=challenge)


@pytest.mark.parametrize(
    "response",
    [
        {},
        {"error": "invalid_grant"},
        {"id_token": "x", "token_type": "Bearer"},
        {"id_token": "x", "access_token": "x", "token_type": "Other"},
        {"id_token": 123, "access_token": "x", "token_type": "Bearer"},
    ],
)
def test_invalid_token_response_does_not_fetch_keys(monkeypatch, config, response):
    calls = []

    def request_json(request, *, media_types):
        calls.append(request.full_url)
        return response

    monkeypatch.setattr(provider, "_request_json", request_json)
    with pytest.raises(ProviderError):
        exchange_and_verify(
            config, code="one-use-code", challenge=new_login_challenge()
        )
    assert calls == [config.token_endpoint]


@pytest.fixture
def loopback_provider(tmp_path, signing_key):
    """Real disposable HTTPS endpoint; no external service or real secrets."""
    now = datetime.now(UTC)
    issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "EporedIA test CA")])
    ca = (
        x509.CertificateBuilder()
        .subject_name(issuer)
        .issuer_name(issuer)
        .public_key(signing_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(minutes=10))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=False,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(signing_key.public_key()),
            critical=False,
        )
        .sign(signing_key, hashes.SHA256())
    )
    leaf_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    leaf = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")]))
        .issuer_name(issuer)
        .public_key(leaf_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(minutes=10))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=True,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False
        )
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ip_address("127.0.0.1"))]),
            critical=False,
        )
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(leaf_key.public_key()),
            critical=False,
        )
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(
                signing_key.public_key()
            ),
            critical=False,
        )
        .sign(signing_key, hashes.SHA256())
    )
    ca_path = tmp_path / "synthetic-ca.pem"
    cert_path = tmp_path / "synthetic-cert.pem"
    key_path = tmp_path / "synthetic-key.pem"
    ca_path.write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    cert_path.write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        leaf_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    received = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            received.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"keys":[]}')

        def do_POST(self):
            received.append(self.path)
            self.rfile.read(int(self.headers.get("Content-Length", "0")))
            if self.path == "/redirect":
                self.send_response(307)
                self.send_header("Location", "/target")
                self.end_headers()
            else:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"ok":true}')

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert_path, key_path)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"https://127.0.0.1:{server.server_port}", ca_path, received
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()


def test_real_https_transport_accepts_explicitly_trusted_certificate(
    loopback_provider, monkeypatch
):
    url, cert_path, received = loopback_provider
    monkeypatch.setenv("SSL_CERT_FILE", str(cert_path))
    original = ssl.create_default_context

    def strict_context():
        context = original()
        context.verify_flags |= ssl.VERIFY_X509_STRICT
        return context

    monkeypatch.setattr(provider.ssl, "create_default_context", strict_context)
    result = provider._request_json(
        Request(url + "/jwks"), media_types=("application/json",)
    )
    assert result == {"keys": []}
    assert received == ["/jwks"]


def test_real_https_transport_rejects_untrusted_certificate(
    loopback_provider, monkeypatch
):
    url, _, received = loopback_provider
    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    monkeypatch.delenv("SSL_CERT_DIR", raising=False)
    with pytest.raises(ProviderError, match="Identity provider request failed"):
        provider._request_json(
            Request(url + "/jwks"), media_types=("application/json",)
        )
    assert not received


def test_real_https_transport_never_reposts_code_on_redirect(
    loopback_provider, monkeypatch
):
    url, cert_path, received = loopback_provider
    monkeypatch.setenv("SSL_CERT_FILE", str(cert_path))
    with pytest.raises(ProviderError, match="Identity provider request failed"):
        provider._request_json(
            Request(
                url + "/redirect",
                data=b"code=synthetic-code",
                headers={"Authorization": "Basic c3ludGhldGlj"},
            ),
            media_types=("application/json",),
        )
    assert received == ["/redirect"]
