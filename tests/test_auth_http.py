"""Authentication HTTP contract with a synthetic service and no database."""

from dataclasses import replace
from http.cookies import SimpleCookie
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.app.auth.admission import AuthAdmission, AuthOperation, OperationLimit
from backend.app.auth.http import (
    LOGIN_COOKIE,
    SESSION_COOKIE,
    AuthUnavailable,
    create_auth_http_app,
)
from backend.app.auth.provider import LoginError, ProviderConfig
from backend.app.auth.sessions import LoginStart, SessionCredential, new_secret

ORIGIN = "https://app.example.invalid"


@pytest.fixture
def config():
    return ProviderConfig(
        issuer="https://identity.example.invalid/realm",
        authorization_endpoint="https://identity.example.invalid/realm/auth",
        token_endpoint="https://identity.example.invalid/realm/token",
        jwks_uri="https://identity.example.invalid/realm/keys",
        redirect_uri=ORIGIN + "/auth/callback",
        client_id="eporedia-test",
        client_secret="disposable-test-secret-only",
    )


class DemoAuthService:
    def __init__(self, config):
        self.target = config.authorization_endpoint + "?state=synthetic"
        self.binding = new_secret()
        self.token = new_secret()
        self.user_id = uuid4()
        self.calls = []
        self.sessions = {}
        self.start_error = None
        self.complete_error = None
        self.identify_error = None
        self.revoke_error = None
        self.revoke_error_token = None

    def start(self):
        self.calls.append(("start",))
        if self.start_error:
            raise self.start_error
        return LoginStart(self.target, self.binding)

    def complete(self, raw_query, browser_binding):
        self.calls.append(("complete", raw_query, browser_binding))
        if self.complete_error:
            raise self.complete_error
        if browser_binding != self.binding or raw_query != "code=demo&state=state":
            raise LoginError("Login failed.")
        self.sessions[self.token] = self.user_id
        return SessionCredential(self.token)

    def identify(self, token):
        self.calls.append(("identify", token))
        if self.identify_error:
            raise self.identify_error
        return self.sessions.get(token)

    def revoke(self, token):
        self.calls.append(("revoke", token))
        if self.revoke_error and (
            self.revoke_error_token is None or token == self.revoke_error_token
        ):
            raise self.revoke_error
        return self.sessions.pop(token, None) is not None


@pytest.fixture
def service(config):
    return DemoAuthService(config)


@pytest.fixture
def client(config, service):
    with TestClient(
        create_auth_http_app(config, service), base_url=ORIGIN, follow_redirects=False
    ) as client:
        yield client


def cookie_header(response, name):
    cookie = SimpleCookie()
    for header in response.headers.get_list("set-cookie"):
        cookie.load(header)
    return cookie[name]


def assert_secure_cookie(cookie, max_age):
    assert cookie["secure"] and cookie["httponly"]
    assert cookie["samesite"].lower() == "lax"
    assert cookie["path"] == "/" and cookie["domain"] == ""
    assert cookie["max-age"] == str(max_age)


def assert_private_response(response):
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["pragma"] == "no-cache"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert "access-control-allow-origin" not in response.headers


def begin(client):
    return client.post("/auth/login", headers={"Origin": ORIGIN})


def successful_callback(client):
    return client.get("/auth/callback?code=demo&state=state")


def test_login_is_post_and_sets_only_private_binding_cookie(client, service):
    response = begin(client)
    assert response.status_code == 303
    assert response.headers["location"] == service.target
    binding = cookie_header(response, LOGIN_COOKIE)
    assert binding.value == service.binding
    assert_secure_cookie(binding, 300)
    assert SESSION_COOKIE not in response.headers.get("set-cookie", "")
    assert service.binding not in response.text
    assert service.binding not in response.headers["location"]
    assert service.calls == [("start",)]
    assert_private_response(response)


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Origin": "null"},
        {"Origin": "http://app.example.invalid"},
        {"Origin": "https://app.example.invalid.evil.invalid"},
        {"Origin": "https://other.example.invalid"},
        {"Origin": ORIGIN, "Sec-Fetch-Site": "cross-site"},
        {"Origin": ORIGIN, "Sec-Fetch-Site": "same-site"},
        {"Referer": ORIGIN + "/it"},
        {
            "Origin": "https://evil.invalid",
            "Host": "evil.invalid",
            "X-Forwarded-Host": "app.example.invalid",
        },
        [("Origin", ORIGIN), ("Origin", "https://evil.invalid")],
    ],
)
@pytest.mark.parametrize("route", ["/auth/login", "/auth/logout"])
def test_state_changes_require_exact_browsers_origin(client, service, headers, route):
    response = client.post(route, headers=headers)
    assert response.status_code == 403
    assert not service.calls
    assert "set-cookie" not in response.headers
    assert_private_response(response)


@pytest.mark.parametrize("route", ["/auth/login", "/auth/logout"])
def test_get_cannot_start_login_or_logout(client, service, route):
    response = client.get(route)
    assert response.status_code == 405
    assert not service.calls
    assert_private_response(response)


@pytest.mark.parametrize("route", ["/auth/login", "/auth/logout", "/auth/session"])
def test_credentials_and_destinations_not_accepted_in_query(client, service, route):
    method = client.get if route.endswith("/session") else client.post
    response = method(
        route + "?token=secret&redirect=https://evil.invalid",
        headers={"Origin": ORIGIN},
    )
    assert response.status_code == 400
    assert not service.calls
    assert_private_response(response)


def test_same_origin_honored_not_request_host_or_forwarded_headers(client, service):
    response = client.post(
        "/auth/login",
        headers={
            "Origin": ORIGIN,
            "Host": "evil.invalid",
            "X-Forwarded-Host": "evil.invalid",
            "X-Forwarded-Proto": "http",
            "Sec-Fetch-Site": "same-origin",
        },
    )
    assert response.status_code == 303
    assert response.headers["location"] == service.target


def test_unexpected_provider_redirect_is_refused(client, service):
    service.target = "https://evil.invalid/?state=synthetic"
    response = begin(client)
    assert response.status_code == 503
    assert "location" not in response.headers
    assert "set-cookie" not in response.headers


def test_callback_rotates_binding_into_private_application_cookie(client, service):
    assert begin(client).status_code == 303
    response = successful_callback(client)
    assert response.status_code == 303
    assert response.headers["location"] == ORIGIN + "/auth/session"
    assert_secure_cookie(cookie_header(response, LOGIN_COOKIE), 0)
    assert_secure_cookie(cookie_header(response, SESSION_COOKIE), 28_800)
    assert cookie_header(response, SESSION_COOKIE).value == service.token
    assert service.token not in response.text
    assert service.token not in response.headers["location"]
    assert service.binding not in response.headers["location"]
    assert service.calls[-1] == ("complete", "code=demo&state=state", service.binding)
    identity = client.get("/auth/session")
    assert identity.status_code == 200
    assert identity.json() == {"authenticated": True, "user_id": str(service.user_id)}
    assert service.token not in identity.text
    assert_private_response(identity)
    assert_private_response(response)


def test_callback_uses_bound_cookie_not_browser_query(client, service):
    response = client.get("/auth/callback?browser_binding=" + service.binding)
    assert response.status_code == 303
    assert response.headers["location"] == ORIGIN + "/auth/failed"
    assert not service.calls
    assert_secure_cookie(cookie_header(response, LOGIN_COOKIE), 0)


def test_failed_callback_preserves_previous_session_cookie(client, service):
    old_token = new_secret()
    service.sessions[old_token] = service.user_id
    client.cookies.set(SESSION_COOKIE, old_token)
    begin(client)
    service.complete_error = LoginError("private-provider-details")
    response = successful_callback(client)
    assert response.status_code == 303
    assert response.headers["location"] == ORIGIN + "/auth/failed"
    assert_secure_cookie(cookie_header(response, LOGIN_COOKIE), 0)
    assert SESSION_COOKIE not in " ".join(response.headers.get_list("set-cookie"))
    assert service.sessions[old_token] == service.user_id
    assert "private-provider-details" not in response.text


def test_callback_failure_redirects_to_generic_clean_url(client, service):
    begin(client)
    service.complete_error = LoginError("private-provider-details")
    response = successful_callback(client)
    assert response.headers["location"] == ORIGIN + "/auth/failed"
    failed = client.get(response.headers["location"])
    assert failed.status_code == 401
    assert failed.json() == {"authenticated": False, "error": "Login failed."}
    assert_private_response(failed)


def test_successful_relogin_revokes_previous_token(client, service):
    old_token = new_secret()
    service.sessions[old_token] = service.user_id
    client.cookies.set(
        SESSION_COOKIE, old_token, domain="app.example.invalid", path="/"
    )
    begin(client)
    response = successful_callback(client)
    assert response.status_code == 303
    assert response.headers["location"] == ORIGIN + "/auth/session"
    assert ("revoke", old_token) in service.calls
    assert old_token not in service.sessions
    assert service.token in service.sessions


def test_failed_old_token_revocation_does_not_deliver_new_token(client, service):
    old_token = new_secret()
    service.sessions[old_token] = service.user_id
    client.cookies.set(
        SESSION_COOKIE, old_token, domain="app.example.invalid", path="/"
    )
    begin(client)
    service.revoke_error = AuthUnavailable("private database detail")
    service.revoke_error_token = old_token
    response = successful_callback(client)
    assert response.status_code == 303
    assert response.headers["location"] == ORIGIN + "/auth/unavailable"
    assert SESSION_COOKIE not in " ".join(response.headers.get_list("set-cookie"))
    assert ("revoke", service.token) in service.calls
    assert service.token not in service.sessions
    assert service.sessions[old_token] == service.user_id
    assert_secure_cookie(cookie_header(response, LOGIN_COOKIE), 0)
    assert client.get("/auth/unavailable").status_code == 503


def test_provider_or_database_unavailable_on_callback_has_clean_redirect(
    client, service
):
    begin(client)
    service.complete_error = AuthUnavailable("sensitive exception")
    response = successful_callback(client)
    assert response.headers["location"] == ORIGIN + "/auth/unavailable"
    assert "sensitive exception" not in response.text
    assert_secure_cookie(cookie_header(response, LOGIN_COOKIE), 0)
    assert client.get("/auth/unavailable").json() == {
        "error": "Authentication unavailable."
    }


def test_session_ignores_arbitrary_bearer_header(client, service):
    response = client.get(
        "/auth/session", headers={"Authorization": f"Bearer {service.token}"}
    )
    assert response.status_code == 401
    assert not service.calls


@pytest.mark.parametrize("value", ["short", '"quoted"', "a" * 44, "x" * 9000])
def test_session_rejects_malformed_cookie(client, service, value):
    response = client.get(
        "/auth/session", headers={"Cookie": f"{SESSION_COOKIE}={value}"}
    )
    assert response.status_code == 401
    assert not service.calls
    assert_secure_cookie(cookie_header(response, SESSION_COOKIE), 0)


def test_duplicate_session_cookie_is_rejected(client, service):
    token = new_secret()
    response = client.get(
        "/auth/session",
        headers=[
            ("Cookie", f"{SESSION_COOKIE}={token}"),
            ("Cookie", f"{SESSION_COOKIE}={token}"),
        ],
    )
    assert response.status_code == 401
    assert not service.calls


def test_duplicate_browser_binding_never_accepts_callback(client, service):
    response = client.get(
        "/auth/callback?code=demo&state=state",
        headers={
            "Cookie": f"{LOGIN_COOKIE}={service.binding}; {LOGIN_COOKIE}={new_secret()}"
        },
    )
    assert response.status_code == 303
    assert response.headers["location"] == ORIGIN + "/auth/failed"
    assert not service.calls


def test_expired_or_revoked_session_clears_cookie(client, service):
    response = client.get(
        "/auth/session", headers={"Cookie": f"{SESSION_COOKIE}={service.token}"}
    )
    assert response.status_code == 401
    assert service.calls == [("identify", service.token)]
    assert_secure_cookie(cookie_header(response, SESSION_COOKIE), 0)


def test_session_failure_keeps_cookie_for_retry(client, service):
    service.identify_error = AuthUnavailable("private database detail")
    response = client.get(
        "/auth/session", headers={"Cookie": f"{SESSION_COOKIE}={service.token}"}
    )
    assert response.status_code == 503
    assert response.json() == {"error": "Authentication unavailable."}
    assert "set-cookie" not in response.headers


def test_logout_invalidates_server_side_session_and_clears_cookies(client, service):
    begin(client)
    successful_callback(client)
    response = client.post("/auth/logout", headers={"Origin": ORIGIN})
    assert response.status_code == 204 and response.content == b""
    assert_secure_cookie(cookie_header(response, SESSION_COOKIE), 0)
    assert_secure_cookie(cookie_header(response, LOGIN_COOKIE), 0)
    assert service.token not in service.sessions
    assert ("revoke", service.token) in service.calls
    assert client.get("/auth/session").status_code == 401
    assert_private_response(response)


def test_logout_is_idempotent_without_cookie(client, service):
    assert client.post("/auth/logout", headers={"Origin": ORIGIN}).status_code == 204
    assert not service.calls


def test_logout_failure_preserves_cookie_and_does_not_claim_success(client, service):
    begin(client)
    successful_callback(client)
    service.revoke_error = AuthUnavailable("private database detail")
    response = client.post("/auth/logout", headers={"Origin": ORIGIN})
    assert response.status_code == 503
    assert response.json() == {"error": "Authentication unavailable."}
    assert "set-cookie" not in response.headers
    assert client.get("/auth/session").status_code == 200


def test_cannot_use_untrusted_callback_location_config(config, service):
    with pytest.raises(ValueError, match="callback path"):
        create_auth_http_app(
            replace(config, redirect_uri=ORIGIN + "/other/callback"), service
        )


def test_proxy_callback_redirect_uses_configured_public_prefix(config, service):
    changed = replace(config, redirect_uri=ORIGIN + "/api/auth/callback")
    with TestClient(
        create_auth_http_app(changed, service), base_url=ORIGIN, follow_redirects=False
    ) as proxy_client:
        begin(proxy_client)
        response = successful_callback(proxy_client)
        assert response.headers["location"] == ORIGIN + "/api/auth/session"


@pytest.mark.parametrize(
    "path",
    [
        "/docs",
        "/redoc",
        "/openapi.json",
        "/generate",
        "/rag/ask",
        "/documents/upload",
        "/auth/login/",
    ],
)
def test_auth_only_surface_has_no_business_docs_or_automatic_slash_redirect(
    client, path
):
    response = client.get(path)
    assert response.status_code == 404
    assert "location" not in response.headers
    assert_private_response(response)


def test_unexpected_service_failure_returns_generic_response(client, service, caplog):
    service.start_error = RuntimeError("actual-secret-should-not-be-logged")
    response = begin(client)
    assert response.status_code == 503
    assert "actual-secret-should-not-be-logged" not in response.text
    assert "actual-secret-should-not-be-logged" not in caplog.text
    assert_private_response(response)


def test_unexpected_callback_error_has_clean_redirect_and_no_secret_log(
    client, service, caplog
):
    begin(client)
    service.complete_error = RuntimeError("actual-code-should-not-be-logged")
    response = successful_callback(client)
    assert response.status_code == 303
    assert response.headers["location"] == ORIGIN + "/auth/unavailable"
    assert_secure_cookie(cookie_header(response, LOGIN_COOKIE), 0)
    assert "actual-code-should-not-be-logged" not in caplog.text
    assert_private_response(response)


@pytest.fixture
def limited_client(config, service):
    limits = {op: OperationLimit(1, 1.0, 1) for op in AuthOperation}
    with TestClient(
        create_auth_http_app(
            config, service, admission=AuthAdmission(limits, clock=lambda: 0.0)
        ),
        base_url=ORIGIN,
        follow_redirects=False,
    ) as client:
        yield client


def test_login_rate_limit_does_not_replace_binding(limited_client, service):
    assert begin(limited_client).status_code == 303
    response = begin(limited_client)
    assert response.status_code == 429
    assert response.headers["retry-after"] == "1"
    assert "set-cookie" not in response.headers
    assert service.calls == [("start",)]
    assert_private_response(response)


def test_forbidden_origin_does_not_consume_login_budget(limited_client):
    assert (
        limited_client.post(
            "/auth/login", headers={"Origin": "https://foreign.invalid"}
        ).status_code
        == 403
    )
    assert begin(limited_client).status_code == 303


def test_callback_rate_limit_has_clean_redirect_and_preserves_session(
    limited_client, service
):
    begin(limited_client)
    assert successful_callback(limited_client).status_code == 303
    response = limited_client.get(
        "/auth/callback?code=demo&state=state",
        headers={
            "Cookie": f"{LOGIN_COOKIE}={service.binding}; {SESSION_COOKIE}={service.token}"
        },
    )
    assert response.status_code == 303
    assert response.headers["location"] == ORIGIN + "/auth/throttled"
    assert response.headers["retry-after"] == "1"
    assert_secure_cookie(cookie_header(response, LOGIN_COOKIE), 0)
    assert SESSION_COOKIE not in response.cookies
    assert service.token in service.sessions
    assert sum(call[0] == "complete" for call in service.calls) == 1
    assert_private_response(response)
    assert limited_client.get("/auth/throttled").status_code == 429


def test_session_rate_limit_does_not_block_logout(limited_client, service):
    begin(limited_client)
    successful_callback(limited_client)
    assert limited_client.get("/auth/session").status_code == 200
    response = limited_client.get("/auth/session")
    assert response.status_code == 429
    assert "set-cookie" not in response.headers
    assert sum(call[0] == "identify" for call in service.calls) == 1
    assert (
        limited_client.post("/auth/logout", headers={"Origin": ORIGIN}).status_code
        == 204
    )
    assert service.token not in service.sessions


def test_logout_rate_limit_preserves_second_session(limited_client, service):
    first, second = new_secret(), new_secret()
    service.sessions.update({first: service.user_id, second: service.user_id})

    def logout(token):
        return limited_client.post(
            "/auth/logout",
            headers={"Origin": ORIGIN, "Cookie": f"{SESSION_COOKIE}={token}"},
        )

    assert logout(first).status_code == 204
    response = logout(second)
    assert response.status_code == 429
    assert "set-cookie" not in response.headers
    assert service.calls == [("revoke", first)]
    assert second in service.sessions


def test_absent_session_does_not_consume_budget(limited_client, service):
    assert limited_client.get("/auth/session").status_code == 401
    begin(limited_client)
    successful_callback(limited_client)
    assert limited_client.get("/auth/session").status_code == 200
