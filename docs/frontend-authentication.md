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
