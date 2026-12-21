# Encrypted backup and recovery rehearsal

Run from the repository root with the Python environment active.

```bash
python -m pytest -q tests/test_backup_bundle.py
python -m scripts.backup_lab
```

This Linux lab needs the application, development and database dependencies,
PostgreSQL 16 server and client tools, prlimit and memfd. Run as an ordinary
user. The lab checks for at least 456 MiB free in /tmp before initialization.
It starts its own loopback-only cluster with a temporary port, random SCRAM
credentials and a private workspace. It takes no database or archive arguments.
Do not forward the temporary port. The lab deletes its data and keys on normal
exit. After an abrupt termination, check for orphaned lab processes and private
temporary directories before repeating the test.

## What success means

1. Migrations created a new source database. Two fictional companies each
   received two PDF versions encrypted under successive archive keys.
2. The catalog query and pg_dump shared an exported PostgreSQL snapshot.
   The owner exported the public schema, including roles defined by the
   application and row policies. Login attempts and session rows were excluded.
   A later incomplete version in the source was rejected by the catalog check.
3. The custom dump was encrypted with AES-256-GCM using an independent random
   32-byte key. Each immutable file was verified against its company, version,
   byte count and SHA-256 digest before copying the original encrypted bytes.
   The copies were verified again before publishing the directory.
4. The lab authenticated the dump and restored it into a second empty database
   in one transaction. The target supplied the public schema and cluster roles.
   The lab restored the objects to a fresh directory, compared all PDFs byte
   for byte and verified restricted access for each company and without context.
   The previous session failed and both transient authentication tables were empty.

## Scope and limits

The rehearsal leaves **no retained backup**. It provides no live restore,
scheduled export, off-site storage, retention policy or provider recovery.
It exercises the current public schema at migration 0012 and immutable local
objects only. Keep schema migrations, file deletion and key rotation separate
from copies. Any pending or failed version blocks the export for review.
The prototype caps the custom dump at 64 MiB in memory and the catalog at
100,000 versions. The space check estimates object storage plus a 256 MiB
reserve. Concurrent writes or filesystem quotas can still exhaust space.
Incomplete staging directories must never be treated as published backups.

A retained deployment would need independent recovery of the dump key and
the entire archive keyring, including historical keys. Keep protected recovery
copies separate from the backup, Git and the running installation. Losing
an old key can make old versions unreadable. The lab uses disposable keys only.
Directory names expose UUIDs and files expose sizes. Protect the entire bundle.
A valid old bundle can still be stale. Track trusted backup dates separately.
Restore only trusted exports into isolated infrastructure, since PostgreSQL
dumps can contain executable SQL. Review permissions and identity changes
since the backup before allowing users to reconnect.
