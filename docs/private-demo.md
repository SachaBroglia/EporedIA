# Disposable private preview (6.46A)

This is a development preview with exclusively fictional companies, identities
and documents. It is not a deployment for customer data. It requires the
existing local PostgreSQL test cluster, Keycloak Docker image, OpenSSL, Python
virtual environment, Node dependencies and a production Next.js build. It
creates no additional Docker images or permanent database volumes.

## Start with the automated browser check

From the repository root:

```bash
source .venv/bin/activate
(cd frontend && npm run build)
node --test frontend/scripts/private-demo-routes.check.mjs
python -m scripts.private_demo --check
```

If the existing development database is stopped, first run
`bash scripts/dev_database.sh`. Install the already-documented Keycloak image
and Playwright Chromium if absent. Stop idle Ollama models to recover RAM if
necessary; this browser check does not invoke Ollama. On a constrained
Codespace, keep Ollama configured for one loaded model and one parallel request.

The check initializes a fresh isolated schema in `eporedia_test`, creates a
temporary identity provider and independent encrypted archive, and seeds five
versioned evaluation PDFs via the restricted application session and normal
archive workflow. Alfa Demo has archive and business grants; Beta Demo has
no business grants. The browser checks sign-in, visible archive records,
verified PDF download, stale and cross-company context rejection, and logout.
The production protected listeners and Next.js proxies are used. No mocked
backend or demo authentication bypass is enabled. The check does not assert
that models can coexist with Keycloak within a particular machine's RAM.

## Interactive local preview

After the browser check passes:

```bash
python -m scripts.private_demo --serve
```

The terminal displays the randomly generated, temporary Marta demo login.
Do not paste the password into chat or logs. Stop with Ctrl+C; the preview also
expires after 90 minutes. All listeners bind to IPv4 loopback; the browser
endpoint is `https://localhost:3443/it` and the identity provider is
`https://127.0.0.1:18443`. A self-signed certificate is generated for each
endpoint. Use only these local preview endpoints and inspect the certificates
against the SHA-256 fingerprints printed in the terminal before accepting development certificate exceptions. Do not disable browser TLS
verification globally or use the preview TLS configuration on a public service.

If the browser runs on another machine, forward **both** 3443 and 18443 to
the same loopback ports on that machine. For GitHub Codespaces with an
authenticated GitHub CLI on the local workstation, for example:

```bash
gh codespace ports forward 3443:3443 18443:18443 -c YOUR_CODESPACE_NAME
```

Reference: https://cli.github.com/manual/gh_codespace_ports_forward

Do not use all-interface forwarding, public Codespaces ports or the
`app.github.dev` HTTPS URL in place of the fixed local origins. Do not expose
18001, 18002, 55435 or 11434. Forwarded ports must remain private.

The preview uses actual local Ollama on port 11434 when a user invokes AI
(qwen3:1.7b and qwen3-embedding:0.6b). It never falls back to a hosted model.
If Ollama is stopped or fails due to resource limits, AI requests fail normally;
the rest of the preview remains available. The archive index cache is enabled
only in this disposable business process. The normal application defaults
are unchanged. This check is not a full live AI load test.

The temporary Keycloak container, schema, certificates, originals, keys and
user session state are removed on normal completion and handled interruption.
The installed images, models, existing dev and test database clusters and
frontend build remain intact. After an abrupt machine stop, use the existing
Keycloak lab cleanup guidance; never delete unrelated schemas or containers.
Do not store real documents or real passwords in the preview.
