# Authentication foundation — Phase 6.39A

This step implements offline, server-side verification of OpenID Connect
ID tokens and exact identity resolution in PostgreSQL. It does not expose
login routes, create sessions, or protect any existing HTTP endpoint yet.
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
PKCE verifier values. The code challenge uses S256. The caller must store
the challenge in a bounded, single-use server-side login attempt and
atomically consume it. Generating values alone does not stop replay.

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

## Next steps before enabling access

- Configure a trusted provider, exact issuer and client, allowlisted
  redirect URI, TLS discovery and token exchange with safe key rotation.
- Store and atomically consume pending login attempts; validate state,
  PKCE and nonce against the same attempt and reject callback replay.
- Add revocable server sessions with opaque high-entropy secrets stored
  as digests, idle and absolute expiry, separately scoped membership
  revision and revalidation on every request.
- Rotate session identifiers on privilege and company changes. Implement
  logout, CSRF defenses, secure HttpOnly cookies, rate limits, recovery
  and audit without logging raw credentials or tokens.
- Replace unprotected AI and document endpoint access with authenticated
  server-side authorization. Validate provider outage, account suspension
  and cross-company denial before any real-data deployment.
- Keep the existing AI prototype private and fictional until all controls
  have passed integration and end-to-end testing.

## Development validation

Install the pinned dependencies from requirements.txt and
requirements-dev.txt. Run:

```bash
python -m pytest -q tests/test_oidc.py
bash scripts/dev_database.sh
```

Unit tests generate disposable signing keys and synthetic signed tokens.
The PostgreSQL suite uses real owner/runtime logins in disposable schemas.
No provider credentials, external provider or production identity data
are needed. Live integration, session attacks and the actual browser
callback must be tested separately in later steps.

## References

- [OpenID Connect Core 1.0, errata set 2](https://openid.net/specs/openid-connect-core-1_0-errata2.html)
- [JWT Best Current Practices — RFC 8725](https://www.rfc-editor.org/rfc/rfc8725)
- [PKCE — RFC 7636](https://www.rfc-editor.org/rfc/rfc7636)
- [PyJWT usage](https://pyjwt.readthedocs.io/en/latest/usage.html)
