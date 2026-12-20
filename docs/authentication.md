# Authentication foundation — Phase 6.39A–C

This step implements offline, server-side verification of OpenID Connect
ID tokens, exact identity resolution, single-use login attempts and
revocable server-side identity sessions in PostgreSQL, and an internal
provider code-flow integration. It does not expose login routes, deliver
browser cookies, or protect existing HTTP endpoints yet.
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
No cookie or actual redirect is implemented here.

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
stored. Before enabling login routes, implement bounded scheduled deletion
of expired attempts and terminal sessions, plus rate limiting. Keep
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
the authorization URL and separate browser binding. The upcoming HTTP
layer must set a dedicated protected cookie for that binding. It must not
return the binding through JSON or append it to the authorization URL.

`complete_login` parses the bounded raw callback query, rejects duplicate
parameters and ambiguous code/error responses, and consumes the matching
unexpired attempt using the cookie binding. Successful responses require
the OAuth authorization response issuer parameter (RFC 9207) to match the
configured issuer exactly. Choose and test a provider with that support.
A provider-denied, wrong-issuer or failed token exchange after consumption
requires a new attempt. Invalid state, invalid browser binding or expired
attempt never results in a code exchange. The actual HTTP route must avoid
query-string logging, URL leakage, and exposing provider error details.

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
prove compatibility with a deployed identity provider. The provider has
not been selected, installed, or configured; no login endpoints have been
mounted. Cookie handling, login UI, provider-side logout, authentication
dependencies, resource-level authorization, full-stack tests and security
review remain necessary before using real business data.

## Next steps before enabling access

- Select and provision a trusted provider with a confidential client,
  exact registered redirect, RFC 9207 issuer support, RS256 and PKCE S256.
  Verify provider metadata, credentials, certificate trust and key rotation.
- Mount the opt-in HTTP login and callback routes, connect them to the
  committed attempt and real provider integration, and deliver secure
  browser cookies without exposing session credentials.
- Add secure cookie transport, logout, CSRF defenses, bounded expiry cleanup,
  rate limits, provider-side revocation, recovery and audit. Rotate session
  identifiers at authentication and future privilege/context transitions.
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
python -m pytest -q tests/test_oidc.py tests/test_auth_sessions.py tests/test_oidc_provider.py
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
