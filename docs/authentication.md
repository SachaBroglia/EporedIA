# Authentication foundation — Phase 6.39A–E

This step implements offline, server-side verification of OpenID Connect
ID tokens, exact identity resolution, single-use login attempts and
revocable server-side identity sessions in PostgreSQL, and an internal
provider code-flow integration and an isolated authentication-only HTTP
service. It does not protect the existing demo API or integrate the browser
frontend yet.
Use synthetic development data only.

## Deployment direction

Use OpenID Connect Authorization Code Flow with PKCE S256 and a
maintained identity provider. Keycloak is a candidate for deployments where
the identity service must run on a local company network or in a private
cloud. The issuer is explicitly configured, not selected by a browser
parameter. Provider compatibility and the live flow must be tested before
choosing a production configuration. The application does not implement
password storage or password recovery.

For a local installation the provider and core services must be reachable
on the LAN during an internet outage; no promise of offline login is made
for cloud-only deployments. Existing offline authorization and continuity
requirements remain separate from this step.

## Verification primitive

`backend.app.auth.oidc` generates independent server-side state, nonce and
PKCE verifier values. The code challenge uses S256. The callback must use the single-use attempt storage described below.
Generating values alone does not stop replay.

`verify_id_token` is for the ID token from a trusted provider's HTTPS
token endpoint during the authorization-code callback. It is not a
bearer-token validator and must never be exposed as an endpoint that accepts
an arbitrary browser-supplied ID token. The configured HTTPS issuer,
the intended client, trusted JWKS document, and pending nonce are external
trusted inputs. It does not follow key URLs in a token, infer its issuer
from unverified claims, perform network discovery or fetch keys.

PyJWT and cryptography verify RS256 signatures using one matching public RSA
signing key of at least 2048 bits. No other algorithm is accepted. The
verifier requires and checks issuer, exact client audience, subject, issued
time, expiration and nonce; if present the authorized party must match
the client. This initial profile rejects additional audiences, encrypted
tokens and other algorithms. It allows 30 seconds of clock skew, a maximum
five-minute issue age (plus skew) and a maximum ten-minute ID-token
lifetime. These are conservative development defaults to be validated
against the chosen identity service, not a session lifetime.

Provider roles, groups, emails and company claims confer no business access.
Only the issuer and exact case-sensitive subject are used to resolve the
pre-enrolled application profile. Optional authentication time is retained
for later session policy, not proof of MFA. Verification failures do not
include the token or raw claims in their messages.

## Database identity resolution

Migration `0005` adds a narrow `resolve_verified_user(text, text)` SQL
function that returns only the UUID of an active profile for the exact
issuer and subject pair, or NULL. The SQL function runs with a fixed
search path and a schema-bound table reference so it can resolve the
identity before a tenant is selected. PUBLIC execution is revoked.
Development provisioning grants execution only to the dedicated runtime
login, in addition to the existing read-only metadata privileges.

`backend.app.db.identities.resolve_verified_user` accepts a
`VerifiedIdentity` produced by the verification primitive and uses the
restricted runtime connection. The owner connection is rejected.
A typed Python value is not a cryptographic credential; only trusted
server code following successful OIDC verification may call this lookup.
The SQL function accepts two strings and cannot independently verify a
token. Never turn it into a public lookup endpoint, grant it to untrusted
clients, or use its UUID as an authentication secret.

There is no automatic account linking by email or display name; unknown
identities do not create profiles or memberships. An identified user must
still select a company with an active membership and obtain a fresh
operation-specific authorization decision.

## Phase 6.39B — Private login attempts and identity sessions

Migration `0006` adds two private tables and an independent authentication
revision on each user. The database runtime retains read-only metadata
access. Provisioning grants no direct authentication-table access; the
application helper rejects accidental table or column privileges. Five explicitly granted, narrowly
defined SECURITY DEFINER SQL functions handle creation and consumption
of attempts and issuance, validation and revocation of sessions. They bind
schema-qualified relations at migration time, pin their search path, and
revoke PUBLIC execution. They do not authenticate an untrusted caller:
the runtime database login remains a trusted backend credential.

`begin_login` generates state, nonce, PKCE verifier and an independent
256-bit browser binding. Only SHA-256 digests of the state and browser
binding are persisted. The nonce and verifier are short-lived sensitive
server-side values and are stored directly in the private table because
the callback must recover them for verification and token exchange.
Never include them in logs, browser storage, AI prompts or the response
body. The state and PKCE challenge are intended for the authorization
request; the browser binding is intended for a dedicated secure cookie.
The HTTP layer introduced in Phase 6.39D provides these in the separate
authentication-only service.

`consume_login` checks both provided state and browser cookie binding and
deletes the matching unexpired row in one database statement. A wrong
binding does not consume another browser's attempt. The attempt expires
after five minutes. Consumption commits before the future token exchange;
even an exchange failure requires a new attempt. A concurrent replay can
have at most one successful consumption. The caller must pass the nonce
and verifier from that consumed record to the same configured provider
flow and not accept substitutes from the browser.

`issue_session` is internal to the trusted callback after successful
OIDC verification. It generates an independent 256-bit opaque secret,
stores only its SHA-256 digest, and resolves an exact, active identity in
the same statement that inserts the session. A UUID, email, provider
access token, or provider ID token is not an application session secret.
Neither a typed Python identity nor possession of a runtime DB credential
is a substitute for verification of the provider response.

`authenticate_session` rechecks the active user and authentication revision
and touches the stored activity timestamp in a committed statement. The
development policy expires a session after 30 minutes idle or eight hours
absolute, whichever is earlier. The absolute expiry is not extended. The
database clock determines expiry; do not extend a session based on
client-side times. `revoke_session` invalidates the supplied secret on the
server. A newly issued session always has a new secret. A user can have
multiple independent sessions. Disablement and re-enablement rotate the
user authentication revision, so old sessions cannot become valid again.
An authorized owner-side revision rotation invalidates all sessions for
that user. The existing immutable issuer/subject policy remains in force.

A valid session establishes **identity only**, not a company selection or
authorization. It does not cache business permissions. After successful
authentication, `tenant_session` and the action-specific permission
checks must still evaluate the current membership and resource ownership.
A membership suspension denies access to that company but need not log
the person out of another company. Authentication and operation checks
must be performed for each protected request, including result delivery.
A check cannot retroactively cancel an operation already in progress;
sensitive writes will need transaction-specific revocation and concurrency
rules. Provider-side suspension/logout propagation is not implemented.

Expired and revoked rows are denied immediately, even when they remain
stored. Phase 6.39E implements bounded scheduled cleanup and per-process
admission limits. Keep
authentication data, database credentials and backups private and encrypted
according to the deployment model. The raw nonce/verifier are not encrypted
by this migration; no credentials should ever be logged. Limit pending
attempts and avoid session secrets in error reports. No live credentials
or provider tokens are required for these tests.

## Phase 6.39C — Provider configuration and code exchange

The provider client is intentionally limited to one trusted confidential
OIDC client per deployment. It loads these server environment variables:

| Variable | Purpose |
| --- | --- |
| `EPOREDIA_OIDC_ISSUER` | Exact issuer identifier |
| `EPOREDIA_OIDC_AUTHORIZATION_ENDPOINT` | Authorization endpoint |
| `EPOREDIA_OIDC_TOKEN_ENDPOINT` | Token endpoint |
| `EPOREDIA_OIDC_JWKS_URI` | Provider signing-key endpoint |
| `EPOREDIA_OIDC_REDIRECT_URI` | Exact registered application HTTPS callback |
| `EPOREDIA_OIDC_CLIENT_ID` | Confidential client identifier |
| `EPOREDIA_OIDC_CLIENT_SECRET` | Confidential client secret |

All unset means the configuration helper returns None. Any partial,
empty or invalid configuration fails closed. Configure all URLs with
HTTPS, without user information, query parameters or fragments. The
provider endpoints must be distinct and share the issuer HTTPS origin
(host and effective port); the application callback may have its own
origin. This deliberately narrow profile does not perform dynamic provider
discovery. The operator must verify the endpoint metadata and certificate
trust before configuring them. Keep the configuration stable for pending
attempts; purge attempts and review existing sessions when rotating client
or issuer settings. Multiple providers, delegated endpoint hosts, IPv6
literal origins and HTTP development callbacks are not part of this profile.

The authorization request uses the configured exact redirect URI, the
openid scope, response type code, query response mode, a fresh state,
nonce and PKCE S256 challenge. The verifier and client secret are never
sent in the browser authorization request. Do not allow arbitrary return
URLs, client-selected providers, request-derived callback origins,
automatic account creation or provider roles as permission grants.

`backend.app.db.login.start_login` commits the pending attempt and returns
the authorization URL and separate browser binding. The isolated HTTP
layer sets a dedicated protected cookie for that binding. It must not
return the binding through JSON or append it to the authorization URL.

`complete_login` parses the bounded raw callback query, rejects duplicate
parameters and ambiguous code/error responses, and consumes the matching
unexpired attempt using the cookie binding. Successful responses require
the OAuth authorization response issuer parameter (RFC 9207) to match the
configured issuer exactly. Choose and test a provider with that support.
A provider-denied, wrong-issuer or failed token exchange after consumption
requires a new attempt. Invalid state, invalid browser binding or expired
attempt never results in a code exchange. The isolated HTTP route redirects to a fixed clean URL and suppresses
provider error details. Deployment must also disable query-string logging.

The client then posts the code, exact redirect URI and recovered PKCE
verifier to the configured token endpoint using client_secret_basic.
It fetches a fresh public key set only from the configured JWKS URL,
performs the Phase 6.39A ID-token checks with the recovered nonce,
and issues a fresh application session only for the pre-enrolled active
identity. The unused provider access and refresh tokens are not passed
to the browser, persisted or used as EporedIA credentials. A fresh key-set
request handles normal key rotation without a stale fallback.

Outbound transport uses normal certificate and hostname verification,
no redirects, no ambient HTTP proxies, an eight-second socket timeout
and a 128 KiB response bound. Only the expected JSON media types and
unique JSON fields are accepted. Provider error details and bodies are
not returned to the caller. The socket timeout is not a complete request
deadline: before exposing the service, enforce an end-to-end deadline,
concurrency/rate limits and a trusted network/egress policy. Internal
provider hostnames and private trust roots may be appropriate for local
installations; do not disable certificate validation.

The integration tests use locally generated synthetic signed tokens and
real isolated PostgreSQL schemas. Separate loopback HTTPS tests exercise
certificate trust and refusal to re-post a code on redirect. They do not
prove compatibility with a deployed identity provider. The provider has not been selected, installed, or configured. Phase 6.39D
adds private HTTP routes for testing that integration. Login UI, provider-side
logout, authentication dependencies on business routes, resource-level
authorization, full-stack tests and security review remain necessary.

## Phase 6.39D — Isolated authentication HTTP service

The new ASGI factory `backend.app.auth_app:create_auth_app` deliberately
does not mount authentication beside the existing unsecured demonstration
API. It exposes only these endpoints:

| Method | Internal path | Result |
| --- | --- | --- |
| POST | /auth/login | Commit login attempt, set binding cookie, 303 to configured provider |
| GET | /auth/callback | Consume attempt, validate exchange, issue session, 303 to fixed clean URL |
| GET | /auth/session | Current authenticated user UUID, or 401 |
| POST | /auth/logout | Revoke application session, clear cookies, 204 |
| GET | /auth/failed | Generic 401 login failure |
| GET | /auth/unavailable | Generic 503 service failure |
| GET | /auth/throttled | Generic 429 retry indication (Phase 6.39E) |

The service refuses to start without complete OIDC settings, a distinct
restricted runtime database credential and a verified current schema/role.
The existing prototype API is unchanged; do not assume business endpoints
are authenticated just because these routes exist. Do not combine them
in a public deployment before operation-specific tenant authorization is
enforced. No AI, document, interactive docs or OpenAPI routes are mounted
in this authentication-only app.

For a private, synthetic integration environment, after configuring the
variables above and running PostgreSQL migrations, the opt-in command is:

```bash
python -m uvicorn backend.app.auth_app:create_auth_app --factory --host 127.0.0.1 --port 8001 --no-access-log
```

This private listener is intended to be reached via a trusted HTTPS
reverse proxy; the browser must see the configured HTTPS origin. It is
not an instruction to expose this port publicly. Install requirements.txt
and requirements-db.txt, and supply EPOREDIA_RUNTIME_DATABASE_URL using
the dedicated runtime credential rather than an owner DSN. No fallback
to EPOREDIA_DATABASE_URL is allowed. Restrict permissions on provider
credentials and avoid command-line secret arguments, source files or logs.

The registered public redirect URI must have either /auth/callback or
/api/auth/callback as its path. The latter is reserved for a future
same-origin frontend proxy that rewrites /api/auth/* to the internal
/auth/* routes. The service derives the allowed browser origin and fixed
post-callback /session, /failed, /unavailable and /throttled destinations from this
operator-configured URI, not Host, Forwarded or user-supplied return URLs.
The successful callback currently lands on the session status endpoint;
a fixed localized frontend landing page will be connected later.

Both credential cookies are host-only (__Host- prefix, Path=/, no Domain),
Secure, HttpOnly and SameSite=Lax. The binding cookie lasts five minutes
and is cleared after the callback. Lax permits the provider's top-level
GET callback and allows an existing session to be revoked upon successful
re-login. The opaque session cookie lasts at most eight hours; the database
also enforces the 30-minute idle limit independent of client cookie expiry.
No cookie value is returned in a JSON body or placed in a URL. Duplicate,
oversized and malformed credential cookies are rejected. The session
endpoint accepts the cookie only, never a query token or Authorization
bearer header. User UUID returned from that endpoint is not a credential
or evidence of business authorization.

Login initiation and logout require POST and an exact Origin header
matching the configured public HTTPS origin. Missing, null, foreign or
ambiguous origins are rejected. If Sec-Fetch-Site is present, it must be
same-origin. There is no Referer fallback and no permissive CORS.
The callback is the intentional cross-origin top-level GET exception:
its existing state, exact issuer, nonce, PKCE and browser-cookie binding
checks provide the transaction-specific protection. SameSite alone is
not assumed sufficient for state-changing requests.

Successful re-login issues a fresh session and invalidates the previously
presented session before replacing its cookie. Failed callback attempts
clear the binding without destroying a previously valid session. If the
old session cannot be revoked, the service delivers no new cookie and
attempts to revoke the undisclosed new session. Logout is local application
logout only; it is idempotent and reports failure instead of claiming
success when the revocation database is unavailable. The upstream identity
provider's SSO session is not logged out by this step.

Responses include no-store, no-referrer, nosniff and framing restrictions;
known and unexpected errors return generic messages without exception
details. Callback outcomes redirect away from the raw query. A production
reverse proxy and telemetry pipeline must still avoid logging callback
queries or Cookie/Set-Cookie/Authorization headers, terminate trusted TLS,
enforce request size/deadline limits, restrict egress, and preserve the
original Origin and cookie headers while preventing public access to the
private service. Ingress rate limiting, provider-side logout and audit
remain prerequisites for exposing login to untrusted users.
Real-provider browser cookie semantics, proxy behavior and interactive
login have not yet been validated. Tests exercise HTTP contracts with a
synthetic service, plus real PostgreSQL and locally signed provider
responses through the opt-in factory.

## Phase 6.39E — Bounded authentication maintenance and admission

Migration 0007 adds the no-argument, schema-bound and search-path-pinned
SECURITY DEFINER function `auth_purge_expired()`. It returns only deletion
counts. The runtime can execute it but cannot directly read or write the
private credential tables. Each invocation deletes at most 200 expired
login attempts and 200 terminal sessions (revoked, absolute or idle
expired, inactive identity, or stale authentication revision). It skips
locked rows, preserving concurrent operations; subsequent batches retry.
Valid attempts and sessions are not removed. The 30-minute idle limit
matches the existing session authentication procedure.

The authentication-only service runs one batch at startup and another
every 60 seconds. A single background task waits between batches, logs
only a generic warning on failure and is awaited on graceful shutdown.
Database execution and lock timeouts of five seconds and one second
apply within the cleanup transaction. They do not bound connection
establishment, pool checkout or the entire HTTP request. Re-run runtime
privilege provisioning after migration so the new procedure is granted.
Deletion is not secure erasure of database pages, WAL or historical
backups. Backup retention, audit evidence and lifecycle controls remain
separate deployment requirements.

The fixed per-process admission policy uses independent, thread-safe
token buckets and in-flight work caps:

| Operation | Burst | Refill per second | Max admitted concurrent calls |
| --- | ---: | ---: | ---: |
| Login | 20 | 0.5 | 4 |
| Callback | 20 | 0.5 | 4 |
| Session | 60 | 5 | 6 |
| Logout | 20 | 1 | 4 |

Requests exceeding a budget receive a generic 429 with Retry-After.
A rejected callback instead redirects to the fixed, clean /auth/throttled
destination and clears the login binding, preserving any existing session.
A new login is required after that rejection. Rejected normal operations
do not modify cookies or call the underlying service. Invalid requests
rejected before expensive work need not consume an operation budget.

These are initial development defaults, not measured production capacity
or per-user limits. Multiple workers have independent budgets; one caller
can exhaust a shared operation budget. A trusted ingress must enforce
request-size/concurrency/deadline limits and appropriate per-client and
distributed rate limits, without trusting arbitrary forwarded addresses.
The application limits supplement, not replace, such controls. Test
real-provider compatibility, capacity and availability before deployment.

## Next steps before enabling access

- Select and provision a trusted provider with a confidential client,
  exact registered redirect, RFC 9207 issuer support, RS256 and PKCE S256.
  Verify provider metadata, credentials, certificate trust and key rotation.
- Configure a trusted HTTPS same-origin proxy and connect the isolated
  auth routes to the frontend, then exercise the real provider and cookies.
- Add ingress per-client/distributed admission controls, provider-side
  revocation/logout, recovery and audit. Rotate session identifiers at future privilege/context
  transitions. Validate full-stack CSRF protections and HTTP deadlines.
- Connect every authenticated request to live session validation and
  separately scoped membership revision checks. Do not log raw credentials
  or tokens.
- Replace unprotected AI and document endpoint access with authenticated
  server-side authorization. Validate provider outage, account suspension
  and cross-company denial before any real-data deployment.
- Keep the existing AI prototype private and fictional until all controls
  have passed integration and end-to-end testing.

## Development validation

Install the pinned dependencies from requirements.txt and
requirements-dev.txt. Run:

```bash
python -m pytest -q tests/test_oidc.py tests/test_auth_sessions.py tests/test_oidc_provider.py tests/test_auth_http.py tests/test_auth_admission.py tests/test_auth_maintenance.py
bash scripts/dev_database.sh
```

Unit tests generate disposable signing keys and synthetic signed tokens.
The PostgreSQL suite uses real owner/runtime logins in disposable schemas.
No provider credentials, external provider or production identity data
are needed. The suite now checks concurrent consumption, idle and absolute
expiry, revocation, disabled/reactivated users, denied credential-table
access and live membership checks. The code-flow tests also exercise authentic signatures, bound callback
consumption, provider failure, and local TLS. Browser callback and cookie
security, live provider compatibility and full-stack authorization still
require tests.

## References

- [OpenID Connect Core 1.0, errata set 2](https://openid.net/specs/openid-connect-core-1_0-errata2.html)
- [JWT Best Current Practices — RFC 8725](https://www.rfc-editor.org/rfc/rfc8725)
- [PKCE — RFC 7636](https://www.rfc-editor.org/rfc/rfc7636)
- [PyJWT usage](https://pyjwt.readthedocs.io/en/latest/usage.html)
- [OWASP Session Management Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html)
- [PostgreSQL CREATE FUNCTION security guidance](https://www.postgresql.org/docs/16/sql-createfunction.html)
- [OAuth 2.0 Security Best Current Practice — RFC 9700](https://www.rfc-editor.org/rfc/rfc9700.html)
- [OAuth Authorization Server Issuer Identification — RFC 9207](https://www.rfc-editor.org/rfc/rfc9207)
- [OWASP Cross-Site Request Forgery Prevention Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html)
- [MDN secure cookie configuration](https://developer.mozilla.org/en-US/docs/Web/Security/Practical_implementation_guides/Cookies)
