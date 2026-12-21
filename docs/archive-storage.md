# Archive storage — Phase 6.41B1

This milestone adds an **internal, local encrypted object store**.
The existing catalog (migration 0009) is unchanged. No endpoint, upload
workflow, external provider, key provisioning or file download is enabled
yet. Do not put real documents into the development environment.

## Provider contract

`backend.app.archive.storage.ArchiveStore` defines two operations:

- `put(ArchiveObject, bytes) -> ContentInfo`: create exactly one version,
  with a verified byte count and SHA-256 digest returned to the caller.
- `read(ArchiveObject, ContentInfo) -> bytes`: authenticate the object and
  compare the plaintext against the expected database size and digest
  before returning any bytes.

The object identity is a server-verified company UUID and version UUID.
The original uploaded filename, title and category are catalog metadata,
never filesystem paths. The current limit is 10 MiB per object. Both
operations use bounded in-memory byte buffers; there is no streaming path
and no automatic deletion, overwrite or cross-company deduplication.

A future cloud adapter must preserve the same create-only semantics,
tenant-bound object identity, authenticated encryption and byte verification.
Cloud networking, credentials, offline synchronization and provider choice
are separate work. There are no cloud requests in this implementation.

## Local deployment prerequisites

The current adapter targets a Linux backend and a private filesystem that
supports directory file descriptors, atomic hard links and file/directory
fsync. This can later run on a local company server, including a container
on a supported host. It is not a native Windows filesystem adapter.

An operator must provision an absolute root directory, owned by a
dedicated, unprivileged service account, with no group/other access (0700).
Its parents must be controlled by trusted administrators. Never use a web
server's public/static directory or a user-controlled upload directory.
The adapter verifies the root's identity and permissions, rejects symlink
components at the root and company/object boundary, and creates private
company directories and files. Only UUID-derived names are used below
the configured root. No filename can select a storage path.

The runtime constructor receives a server-side keyring of UUID key IDs and
32-byte secret keys, and an active key ID. This is an internal API, not a
request parameter. The deployment configuration and a secure key-loading
mechanism are intentionally not implemented in this milestone. Use a
dedicated archive keyring; never reuse an identity-provider secret or a
database password. Do not commit keys, put them beside the encrypted
objects, log them or pass them to an external AI provider.

## Object format and durability

Each object contains a versioned magic header, key identifier, random
96-bit nonce and AES-256-GCM ciphertext with its full authentication tag.
The header and company/version identity are authenticated as associated
data. A file copied to a different object identity, modified ciphertext,
unknown key, wrong metadata digest or wrong size results in a failed
read, not partial plaintext. See the [cryptography AEAD documentation](https://cryptography.io/en/latest/hazmat/primitives/aead/) for nonce and
key requirements.

New writes encrypt in memory, write only the encrypted envelope to a
private temporary file, fsync it, publish via an atomic create-only hard
link and fsync the company directory after cleanup. Directory provisioning
also synchronizes the parent. Unsupported or failed filesystem operations
raise an error; no unsafe overwrite fallback is used. A crash or error
after publication may leave an encrypted object or pending temporary file
whose durable state has not been confirmed. The future database workflow
must reconcile against the original version UUID and content metadata,
not create another version automatically. Normal handled failures remove
temporary files where possible. Crash recovery and orphan reconciliation
are not implemented here.

The active key encrypts new objects; a keyring containing historical keys
can still decrypt old objects after a change of active key ID. Encryption
nonces are generated independently with the OS CSPRNG. Production key
management must ensure unique key IDs, no key reuse across separate
deployments, conservative per-key encryption limits and planned rotation.
This adapter does not track those operational limits or reencrypt existing
files.

## Security boundary and recovery

Encryption protects the stored bytes against reading without the secret
key. It does not conceal filenames or other catalog fields in PostgreSQL,
object sizes, directory identity or access from a compromised service
process that holds the keys. It is not a replacement for authorization,
database security, malware/content validation or ingress limits. SHA-256
is an integrity identifier, not an electronic signature.

Archive file access must only be invoked after live session, permission,
tenant and resource authorization. No HTTP routes or tool call are added
here. Never expose the storage directory as a public file server. Before
production use implement a scoped write workflow, separate download
permission, storage verification, audit events, granular document access,
quota and input controls and independent restore testing.

Back up the catalog and encrypted files consistently, with the historical
keys backed up separately under strictly restricted access. Losing old keys
can make old documents permanently unreadable. A missing or corrupt object
must fail closed; this milestone does not restore lost data or implement
retention/legal preservation. Use the existing synthetic-data restrictions.

## Tests

From the repository root:

    python -m pytest -q tests/test_archive_storage.py

The suite uses real encryption and private temporary directories to test
round trips, immutable object identity, concurrent publication, tampering,
metadata mismatches, key rotation, file size limits and unsafe filesystem
paths. It checks I/O failures and a simulated uncertain publication.
No real invoices or secrets are needed.

## Phase 6.41B2 — Reservation, storage and confirmation

The internal function `backend.app.archive.workflow.store_new_document`
connects the encrypted adapter to a restricted PostgreSQL runtime.
The caller supplies the original server-authenticated session context,
a stable UUID identifying this logical upload, validated display metadata
and bounded content bytes. At this stage the declared media types are
PDF, JPEG and PNG. The function does not parse the files or prove that
their contents match the declared type. The future ingress must validate
actual content, enforce request limits and provide safe scanning controls.
No HTTP button, endpoint or production key-loading mechanism is added.

1. Reserve the logical document and its first version in one short
   authenticated transaction. The state starts as `pending`. The ID and
   company are generated/selected by the server, not from a file path.
2. Commit before any storage I/O. Encrypt, atomically publish and read back
   the same version object. Compare the authenticated plaintext size and
   digest against the reservation. No PostgreSQL transaction spans I/O.
3. Recheck the live session, original context, membership revision and
   both scoped permissions in a fresh transaction. Only then change
   that exact reservation to `ready` and return its receipt.

A user-wide upload-request UUID is reserved only once. An exact retry by
the same authorized user, with the same company, site, metadata and content,
uses the same document and version IDs. Conflicting metadata or a request
ID previously used in a different company is denied without file I/O.
A different user cannot take over an existing user's request. The
database unique constraint backs up the serialized reservation.

An interrupted or uncertain write leaves a `pending` catalog record.
An explicit retry with the original request UUID rechecks authorization.
If an encrypted object already exists, it is verified in place. It is
never overwritten. A ready retry also verifies the existing object; a
missing or corrupt historical object requires incident recovery, not
silent recreation. An authorization change during file I/O may leave
an encrypted pending object, but the operation cannot confirm it as
ready under the revoked/stale context. Do not retry automatically into
another company. When access has been legitimately restored, an explicit
retry can recover the same reservation in the original company.

The adapter and database are not a distributed atomic transaction.
Durable-but-unconfirmed writes, abandoned pending objects and temporary
crash debris require future reconciliation and retention procedures.
Do not implement automatic deletion until those procedures are designed.
Version history is supported by the catalog, but this workflow only
creates a first version; appending revisions is separate work. There is
also no external content download, AI indexing, production audit stream,
quota enforcement or category/document ACL yet. The user must have
appropriate archive access before using the future interface with real
data.

## Phase 6.41B3 — Private upload ingress

The **protected business listener only** now accepts `POST /archive/upload`
when an archive store is explicitly configured. The original prototype
listener and public browser proxy do not expose this operation. Existing
temporary document analysis remains independent of the persistent archive.

- Use the existing HTTPS origin and session cookie, the exact selected
  `X-Eporedia-Context` UUID and a new `X-Eporedia-Request` UUID for each
  logical upload. Optional `X-Eporedia-Site` specifies the actual site scope.
  Do not send a company or user identifier; the verified session determines
  company and identity. The runtime checks both archive permissions before
  reading the body, even for site-scoped access. The workflow rechecks
  authorization at reservation and confirmation.
- Use `Content-Type: application/json` (UTF-8). The JSON object contains
  `title`, `category`, `original_filename`, `content_type`, `content`
  (standard padded base64) and optional ISO `document_date`. Reject
  duplicate and unknown fields. No file names or document content in URLs
  or headers. The server caps decoded bytes at 10 MiB and the entire
  envelope at the corresponding base64 length plus 16 KiB, including
  requests without Content-Length. A 30-second body deadline and the
  existing two-in-flight per-process business admission limit bound ingress.
- PDF, JPEG and PNG extensions and format checks must agree. A separate
  short-lived process checks PDF structure (unencrypted, 1–200 pages)
  or verifies and decodes a single image (at most 20 million pixels).
  It has bounded memory, CPU and wall time, and discards parser output.
  The original validated bytes are encrypted without a plaintext multipart
  spool. Format checks are not antivirus, content disarm or an OS sandbox.
  No OCR, preview, AI processing or download is initiated at upload.
- A successful response contains the confirmed document, version, company
  and request IDs, byte size and `ready` state. An exact authorized retry
  returns the same receipt. Errors are generic and non-cacheable; the
  browser must not retry a request automatically after switching companies.

### Configuration (private development deployment)

Two environment variables must both be absent (archive disabled) or point
to pre-provisioned absolute paths:

- `EPOREDIA_ARCHIVE_ROOT`: existing object directory, owner service account,
  mode 0700, outside repository and web root.
- `EPOREDIA_ARCHIVE_KEY_FILE`: separate regular file owned by the service
  account, mode 0600, outside the object store and the repository. Use a
  trusted private parent directory. The file is not a symlink or hard link.

The secret JSON file contains exactly `active_key` (canonical UUID) and
`keys` (object mapping canonical UUIDs to standard padded base64-encoded
32-byte randomly generated AES keys). Provision secrets separately from
application source, deliver them via the deployment's secret management,
and retain historical keys to read historical objects. Do not copy real
keys into terminal output, Git, screenshots or chat. Invalid or partial
configuration fails startup; it does not generate replacement keys or
fall back to plaintext. Backup and restore of both catalog and ciphertext,
plus independently protected recovery keys, must be designed and tested
before production. The automated lab uses disposable synthetic keys.

The endpoint is not yet a user-facing upload feature. Security review,
isolated malware scanning, ingress limits across workers, disk quotas,
reconciliation, auditing, a protected read API, backup/restore drills
and legal retention procedures remain pending. Use synthetic data only.

## Phase 6.41C — Authenticated archive upload interface

The private listener accepts a bodyless `POST /archive/check`, using the
same verified context and optional site scope as the upload. A successful
204 is an early check only: the upload still independently authorizes
before reading and at reservation and confirmation.

Next.js exposes `POST /api/archive/upload` through the same-origin
protected business proxy, never through the synthetic demo or the
prototype backend. The proxy uses a fixed loopback destination, forwards
only the session cookie and explicitly permitted headers, checks the
archive permission before reading input, and imposes the same wire-size
limit, a 30-second input deadline and two concurrent upload slots per
process. It validates the marked upstream receipt and never forwards
upstream exception details or cookies. Distributed admission and production
ingress limits are still required.

The localized archive page currently supports company-wide upload
permissions only: both `archive.read` and `archive.upload` are required for
the navigation entry, dashboard card and direct page. Site-scoped uploads
remain supported by the private API but have no site selector in this
initial interface. Changing company, logging out or losing access
unmounts the old form and aborts in-flight browser requests. An aborted
browser request may nevertheless already have committed on the backend.
No automatic retry, local browser storage, or offline upload queue is used.

The form locks one logical upload after submission; an uncertain result
permits an explicit retry with the same request ID, metadata and file.
Starting a different upload after an uncertain result requires confirmation.
Success is shown only for a ready receipt that matches the original request,
company and file size. The archive is disabled unless the protected
listener has its private storage and keys configured. Use synthetic data;
listing, protected retrieval, scanning, recovery and retention are pending.

## Phase 6.41D1 — Read-only document catalog

The configured private business listener exposes two additional POST
operations. `/archive/read-check` performs a bodyless authorization check;
`/archive/list` repeats that check before reading search input and checks
the live selected context and grant again inside the catalog transaction,
before returning any results. Both require the existing HTTPS origin,
session cookie and `X-Eporedia-Context`. The user must have `archive.read`
but does not need `archive.upload`. An optional `X-Eporedia-Site` UUID limits
the query to an authorized active site; without it a company-wide read
grant is required. Neither endpoint accepts a caller-claimed company or
user. Both are disabled if archive storage is not configured.

Send a UTF-8 JSON object (maximum 4 KiB, 10-second input deadline) to
`/archive/list`. Optional fields:

- `search`: literal, case-insensitive substring of the document title or
  latest ready filename, maximum 120 characters. SQL wildcard characters
  are treated literally.
- `category`: exact category code (e.g. `invoice`).
- `date_from`, `date_to`: inclusive ISO dates, in chronological order.
  A date filter excludes undated documents.
- `limit`: integer from 1 to 50, default 25.
- `before`: the previous page's `next_cursor`, or null for the first page.

The catalog orders by document date descending, undated documents last,
and document UUID descending as a stable tie breaker. It returns
`company_id`, `documents` and `next_cursor` (null when no more rows).
A document appears only if it has a ready version. The returned metadata
describe its latest ready version; newer pending or failed versions do
not displace it. The returned fields are document ID, title, category,
document date, site ID, version ID/number, original filename, media type
and byte size. Neither the file bytes nor its digest, storage path, key,
creator identity or internal request ID are exposed. The operation
uses the restricted runtime and row-level security, with a five-second
SQL statement limit for the catalog transaction. It does not read or
decrypt any archived object, and ready metadata are not proof that the
object is still available or intact.

Pagination is a fresh authorized query on every page, not a long-lived
snapshot. Changing filters or the selected business context starts a
new search. There is no global count across unauthorized records.
The Next.js proxy and catalog view will be added next; no public
search or download route is added here. Protected byte retrieval,
integrity checks at retrieval, version-history UI, scanning, recovery
and retention remain separate work.

## Phase 6.41D2 — Browser catalog

The new Next.js POST route `/api/archive/list` uses only the configured
private loopback business listener. It performs the bodyless read check
before consuming the 4 KiB search body, preserves the exact context and
optional authorized site, and projects a strictly validated bounded
metadata page (maximum 50 rows, 256 KiB upstream response). Wrong or
duplicate identifiers, unexpected metadata fields, invalid cursors and
unmarked responses fail closed. It shares the archive proxy's two
per-process in-flight slots and never falls back to the synthetic demo.

The Italian and English archive interface now offers a readable table,
title/filename search, category and date-range filters, and previous/next
page navigation. The initial page size is 25. Search is explicit; changing
the applied filters restarts pagination. A response must belong to the
original company and current query; pending requests are cancelled when
the query or workspace changes. The interface does not persist search
terms or metadata in local storage.

Company-wide `archive.read` alone now grants access to the menu, dashboard
entry and catalog. Only a user with both `archive.read` and
`archive.upload` sees the separate upload form. Confirmed uploads refresh
the first catalog page. The site-scoped API remains available, but this
initial browser view does not yet expose site selection or site names.
No download, file preview, historical version access, scanning or
production readiness is implied. Continue to use synthetic documents.

## Phase 6.41E — Verified original download

The protected, bodyless POST `/archive/download` requires the existing
session, exact HTTPS origin and selected company context, together with
canonical document and version UUID headers. No URL, filename or storage
path is supplied by the caller. A site-qualified request must match an
authorized site and the document's own site. Migration 0011 introduces
`archive.download`, ungranted by default. Both `archive.read` and
`archive.download` must match the requested scope. Upload rights are
not required. Catalog-only users cannot download originals.

The backend resolves a ready version under tenant isolation, retrieves
the encrypted object outside the database transaction, verifies its
complete length and digest and reevaluates the exact authorization and
metadata decision before sending any bytes. Missing, mismatched, corrupt
or unauthorized objects produce generic errors without attachment data.
The listener sends only an octet-stream attachment, a fixed UUID-based
filename and opaque company/document/version IDs. Range requests are not
supported. There is no public file URL or inline preview.

The Next.js proxy validates the private response and buffers at most
10 MiB before release; it shares the archive admission limit. The Italian
and English catalog exposes the action only with both grants. It requires
an explicit download click and checks the returned company, version and
length against the selected row. Pending
downloads are cancelled when the row/workspace is replaced. The browser
uses a temporary object URL, revokes it shortly after the click, and keeps
a safe original filename when possible. Downloads are not saved to local
storage, although a user may keep the downloaded file on their device.

This is not a guarantee of production security: malware scanning,
persistent audit logging, backup/restore, retention and legal preservation
remain separate work. The UI currently accesses the latest ready version;
a dedicated historical version browser is still pending. Use only
synthetic data until the deployment controls are validated.

## Phase 6.41F — Questions about selected versions

The archive catalog can show an Italian or English question form for one
or two explicit versions on the current page. The client sends document
and version UUIDs, language and question. It never has to download the
original and upload it again. The server builds a temporary index for
each request. This feature does not pre-index the company archive.

### Development configuration

1. Apply migration 0012 and configure the protected business listener and
   encrypted store as above. No existing role automatically gains access.
2. Use synthetic documents. Verify the deployment of the existing RAG
   generator, embedding service and OCR components before enabling access.
   Require local model endpoints, disable external fallback and restrict
   outbound traffic at deployment. The feature flag alone cannot enforce
   network isolation or prevent model-side logging.
3. Set `EPOREDIA_ARCHIVE_AI_ENABLED=1` on the business listener only and
   restart it. Unset the variable and restart to disable requests.
4. Assign `archive.read`, `archive.download`, `archive.ask` and
   `documents.ask` to an authorized test role, then reselect the company.
   Download permission is required because answers may reveal excerpts.
   Upload rights are unnecessary. The catalog form follows the permission
   snapshot. A disabled listener returns an unavailable result even if the
   user still has grants. The UI currently uses company-wide scope.

The browser route is POST `/api/archive/ask`. The protected service accepts
POST `/archive/ask` with the same origin, session and context as the
catalog, plus an optional site UUID. The server enforces the same scope
for every item and permission. JSON is capped at 16 KiB, questions at
2,000 characters, and replies at 256 KiB. Documents are subject to the
archive size limit and existing extraction limits.

All selected versions must be authorized and ready before object access.
The service verifies bytes, rechecks authorization before extraction,
after indexing and after answer generation, and holds no database
connection across these operations. The indexer receives UUID-based
filenames. Citations are bound to selected versions and checked against
extracted page text after whitespace normalization. Unsupported excerpts
fail closed. The UI warns when a comparison cites only one file.
Matching source text cannot certify that an answer is factually correct.
Cancellation discards browser results. In-flight model work may continue.

### Manual acceptance check

Use two distinct synthetic PDFs containing different invoice dates on
page 1. Ask for the date on one invoice and expand the citation, then
compare both. Check that the selected original, version and page match.
Try an unrelated question, cancel during analysis and repeat after a
company switch. Confirm that the old answer is absent and a catalog-only
role cannot query the archive. Automated PostgreSQL tests simulate the
index and model. Validate actual extraction, retrieval and local model
behavior separately before using the feature in a demo.
