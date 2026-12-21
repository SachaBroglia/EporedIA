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
