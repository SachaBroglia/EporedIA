# Keycloak integration lab (6.39G)

Run these opt-in checks on a private development machine with synthetic
data. They require a local Docker Engine, OpenSSL, the EporedIA virtual
environment and the dependencies in requirements-db.txt. The full check
also requires the development PostgreSQL test cluster, a current Next.js
production build and the Playwright Chromium installation.

From the repository root, activate the project virtual environment and run:

    docker pull quay.io/keycloak/keycloak:26.8.3
    python -m scripts.oidc_smoke --provider-only

The first check creates an isolated Keycloak development container, imports
a temporary realm and checks HTTPS and the OpenID configuration. It checks
issuer and endpoint URLs, PKCE S256, authorization code support, RS256,
client authentication and the response issuer capability. It does not
exercise a complete login. Keycloak may need a few minutes on a small VM.

For the full check, prepare the local development database if it is not
already running and build the frontend if it has changed:

    bash scripts/dev_database.sh
    (cd frontend && npm run build)
    python -m scripts.oidc_smoke

The test starts a new provider on 127.0.0.1:18443, the isolated FastAPI
authentication service on 127.0.0.1:18001 and a local HTTPS frontend
on localhost:3443. All listeners bind to IPv4 loopback. Keep forwarded
ports private. No browser on the developer's desktop is required.
The test frontend limits requests to Account, static assets and auth
routes. It uses the real Next.js production build with a test-only
HTTPS server. It is not a deployment configuration.

The harness uses a 1536 MiB container memory limit and does not need
Ollama. It generates two temporary certificate/key pairs and a new OIDC
client secret. Python trusts the lab provider certificate for this run.
The isolated Chromium process uses exceptions scoped to the two generated
public keys. This does not install machine-wide trust or test the certificate
chain of a public deployment. Do not copy test trust options to production.

The test enrolls only Marta's exact issuer and subject in a randomly
named schema of eporedia_test. Both synthetic accounts exist in Keycloak.
Playwright checks the Italian and English flows with separate browser
contexts, the expected PKCE challenge and callback, cookie flags, session
persistence after a reload and local application logout. The third context
checks rejection of an authenticated provider user without an EporedIA
profile. The browser test does not grant memberships, exercise business
APIs or perform provider-wide logout. No credentials are required from
the user. The normal application settings and GitHub workflow are unchanged.

On normal completion and handled failures, cleanup removes the temporary
container, schema and certificate directory. The downloaded Docker image
and the development PostgreSQL cluster remain. After a sudden machine stop,
inspect leftover containers with docker ps -a --filter name=eporedia-oidc-
and check the test database for leftover oidc_ schemas before manual cleanup.
Never remove unrelated resources. Avoid posting raw logs with credentials
or callback URLs. Report the last LAB marker and the sanitized diagnostic.

These checks are separate from the regular automated test count. A successful
run demonstrates this specific private configuration. A persistent provider,
deployment-specific TLS, recovery, user administration, operational controls
and authorization of the business APIs require separate validation.

References

- https://www.keycloak.org/server/containers
- https://www.keycloak.org/server/importExport
- https://www.keycloak.org/server/enabletls
- https://www.keycloak.org/server/hostname

## Protected company workflow (Phase 6.39H3)

The full lab now starts a second private FastAPI listener on port 18002
and seeds two fictional companies in the disposable test schema. The
enrolled user has active memberships in both companies, with company-wide
assistant and document grants only in Alfa Demo.

The browser checks anonymous API rejection, explicit company selection,
a successful protected assistant response, removal of old answers on
company switch, refusal in Beta Demo, rejection of stale contexts even
after returning to Alfa, authorized document input validation, and
rejection following logout. Both supported interface languages are tested.

The assistant uses a deterministic synthetic model substitute in this lab.
The document test supplies an intentionally invalid PDF to exercise
authorized input validation. These checks cover the actual authentication,
proxy and authorization path. They do not measure actual model accuracy,
successful document retrieval or production deployment readiness.
The lab continues to remove its temporary provider and database schema.


## Company activity log (Phase 6.43F)

The disposable Alfa Demo role also receives company-wide `audit.read`.
Beta Demo still has no grants. The real browser flow records a successful
assistant request and a denied company selection, opens the activity log,
checks that all returned events belong to Alfa, and exercises the localized
outcome filter, identifier search, expanded details, and refresh. The
denied selection never exposes its unverified target identifier.

Switching to Beta while the activity page is open removes the log and menu
entry. The direct page reload is denied, both the previous and Beta contexts
are refused by the API, and a fresh Alfa selection can open the log again.
Anonymous and logged-out reviews are denied. Both languages run these checks.

Use the same full laboratory command described above. These checks are
separate from the standard CI count and use only temporary synthetic data.
