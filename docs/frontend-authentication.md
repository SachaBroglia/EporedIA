# Web authentication integration — Phase 6.39F

The Account navigation item opens /it/account or /en/account. The page
checks the current session on load and on explicit refresh. It provides
a native POST sign-in form, localized callback messages and a POST
sign-out action. An unsuccessful sign-out is not presented as success.
Session status is informational and is not business authorization.

The Node.js route handler /api/auth/[operation] allows only login,
callback, session and logout with the required methods. It forwards only
the two authentication cookies and, for POST, the actual verified browser
Origin and Fetch Metadata header (when present). It does not forward
arbitrary headers, bodies, tokens, or host-selected URLs. Provider and
callback redirects are manually checked against configured destinations.
Callback navigation lands on a clean localized Account URL, not a page
containing an authorization code. A five-minute secure non-credential
language cookie preserves the selected UI language through the callback.
Cookie values are not exposed in JavaScript or JSON; the session response
returns only a boolean. Independent Set-Cookie headers retain Secure,
HttpOnly, host-only scope and the server's defined lifetimes.

## Private development setup and boundaries

The new route is disabled without all three server-only environment
variables below (illustrative values, not a working identity provider):

    EPOREDIA_AUTH_SERVICE_URL=http://127.0.0.1:8001
    EPOREDIA_AUTH_PUBLIC_ORIGIN=https://app.example.invalid
    EPOREDIA_AUTH_AUTHORIZATION_ENDPOINT=https://identity.example.invalid/authorize

Configure the isolated FastAPI service separately (see authentication.md).
Its configured callback must be exactly the public origin plus
/api/auth/callback, and its authorization endpoint must match the
frontend's trusted endpoint. Do not send secrets to the frontend. The
identity service's client secret belongs only to the backend.

The initial transport allows only a configured HTTP IPv4 loopback
listener and a trusted HTTPS browser origin. Local installations and
cloud deployments with different private service networking will require
explicit deployment configuration and validation. HTTPS, a trusted
reverse proxy and the real identity provider must still be configured
and exercised. Disable callback query, cookies and credential logging
across the entire proxy, Next.js runtime and identity infrastructure.
Set ingress request size, concurrency and timeout controls. The 25-second
transport timeout is a development default, not an availability guarantee.

Existing assistant and document prototype routes are **not protected by
this change**. Keep the system private and use synthetic data until
authentication, live company membership and resource permissions are
enforced at each protected operation. Do not interpret visiting the
Account page, seeing its authenticated indicator or a browser cookie as
authorization to access company data. No user registration, provider-side
logout or offline identity synchronization is implemented here.

## Test

From frontend/:

    npm run lint
    npm test
    npm run build
    npm run test:e2e

The proxy tests use controlled upstream responses, and the Account
component tests simulate authentication responses in both languages.
Real HTTPS/browser/provider integration is a separate next milestone.

## Phase 6.39H2 — Company workspace

The Next.js assistant and document pages require a server-issued company
context by default. After sign-in, choose an eligible company in either
page. The selection applies to the session. A change discards the old
component state and aborts its pending browser request. Other tabs receive
a same-origin BroadcastChannel notification where available and recheck
on visibility changes. Context IDs, prompts and uploads are not persisted
in browser storage. The server independently revalidates every request.

Set `EPOREDIA_BUSINESS_SERVICE_URL` to the exact private HTTP loopback
listener for `backend.app.business_app:create_business_app`.
Set `EPOREDIA_AUTH_PUBLIC_ORIGIN` to the exact trusted HTTPS browser
origin in both services, and keep the existing authentication settings.
Use the same restricted runtime database for authentication and business
services. Do not expose the original demo FastAPI listener.

The same-origin company proxy forwards only the session cookie, origin,
and allowed context headers. Before reading a prompt or multipart form,
the Next.js API checks the requested permission via a bodyless request to
`/business/check`. The business service repeats the full check before
processing and before returning a result. A failed or unmarked check
never falls back to the original API.

For isolated development using **fictional data only**, set
`EPOREDIA_SYNTHETIC_DEMO=1` on the Next.js server and use the original
prototype backend on loopback. Demo mode is disabled when any auth,
OIDC or business configuration is present. Existing mocked Playwright
tests use this explicit mode via `npm run test:e2e`.
Never enable it on a deployment handling real data.

The full protected browser flow still requires validation against the
disposable provider and PostgreSQL. Document storage is still temporary.
Persistent access controls, public ingress hardening and production
deployment remain separate work.

## Phase 6.40 — Shared company navigation

The company selector is shared by the dashboard and active business modules.
The selected company's current company-wide permission codes accompany the
session's context snapshot. Unselected companies never include grants.
The restricted runtime retrieves the codes under tenant isolation, using
the same access revision as the selected context. Site-only grants do not
count as company-wide grants.

The sidebar, dashboard cards and direct module pages use the same snapshot.
The assistant needs `assistant.generate`; the current temporary document
workspace needs `documents.upload`, `documents.read` and `documents.ask`.
A read-only document archive is a separate future module. Account remains
accessible independently of company selection. A switch, invalidated
context or logout removes the previous private workspace and navigation.
The explicit synthetic demo retains the existing mock interfaces.

Menu visibility is not an authorization boundary. Protected backend
operations continue to verify the live session, revision and complete
permission set before processing and returning results. Changes elsewhere
are rechecked on visibility changes, on explicit refresh and on subsequent
protected requests. This does not implement persistent document storage or
production deployment.
