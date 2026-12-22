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
New backups require migration 0016 and include both private activity logs.
The lab checks that the original login start and session issuance survive
without bringing back the attempt, the session or any browser credentials.
The four synthetic PDF versions must restore with their four ready events.
The lab also checks that a successful catalog read and a denied download
survive recovery in each company without losing or duplicating events.
A synthetic protected assistant response and denied document question also
survive recovery as minimal activity events for each company.
For an authenticated 0012, 0013, 0014 or 0015 backup, the verifier upgrades only the temporary
restored database to 0016 and provisions its restricted runtime. It leaves the
source database and saved backup untouched and invents no historical events.
See [activity log](activity-log.md) for coverage and limits.

Keep schema migrations, file deletion and key rotation separate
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

## Retained development copies (6.42B)

The separate `scripts.backup_dev` command keeps encrypted copies after exit.
Use only synthetic data and trusted local PostgreSQL tools. Run as the same
non-root user as the development setup, from the project root. The lab above
still runs independently and leaves no copy.

```bash
source .venv/bin/activate
bash scripts/dev_database.sh &&
python -m scripts.backup_dev init &&
backup_id=$(python -m scripts.backup_dev create) &&
python -m scripts.backup_dev verify "$backup_id" &&
python -m scripts.backup_dev list
```

- `init` provisions an independent random database encryption key once at
  `~/.config/eporedia/recovery/database.key`. A second invocation preserves
  it. If copies exist and the key is missing, recover the original key.
  Never print it, commit it or put it in a backup folder.
- `create` connects only to the local development database `eporedia_dev`
  at 127.0.0.1 port 55435 using the development owner credential. The source
  transaction is read-only. The command prints just the new backup ID.
  The setup script above separately runs migrations and database checks.
- With existing archive versions, export both `EPOREDIA_ARCHIVE_ROOT` and
  `EPOREDIA_ARCHIVE_KEY_FILE` as described in [archive storage](archive-storage.md).
  With neither variable present, the same database snapshot must contain
  zero versions. Partial configuration always blocks creation. Only versions
  in the catalog are included. Unreferenced files are outside this scope.
- `list` shows local directory modification times in UTC and candidate IDs.
  It does not authenticate dates, verify contents or choose the latest copy.
  Copy the full ID into `python -m scripts.backup_dev verify BACKUP_ID`.
- `verify` works with the source server stopped. It authenticates the dump
  against its exact folder name, runs a temporary restore, checks restricted
  database access and compares the object inventory with the restored catalog.
  With documents, supply the archive key file including historical keys.
  No original archive directory is needed. The command recovers all versions
  into temporary storage and verifies their bytes before cleanup. A zero
  count means the verified snapshot contained no document versions.

Each backup has a distinct directory under `~/.local/share/eporedia/backups`.
Keep the folder name unchanged. Use private folders on a trusted filesystem
outside Git, with no symlink components. The command never deletes old copies.
Monitor space for retained copies and the temporary database and files used
during verification. An interrupted or failed verification does not establish
recoverability. Keep previously verified copies and investigate the cause.

These manual copies share a host with their keys. Losing the Codespace or
its home directory can lose both. This step provides no automatic scheduling,
independent storage, recovery key escrow, immutability guarantee, live rollback
or automatic retention. Before use beyond development, test recovery from
separate protected media with independently stored recovery keys.

## Daily development backups and retention preview (6.42C)

Use the same private development profile and archive configuration as above.
The following commands run from the project root with the Python environment
active. Start the development database first. Keep using synthetic data.

```bash
python -m scripts.backup_dev daily &&
python -m scripts.backup_dev plan
```

- `daily` makes a retained local backup for the current UTC date and restores
  it into a new temporary cluster to verify it. Repeating the command that day
  verifies the same copy. For a second snapshot after changes, use `create`
  and `verify` manually. There is no attempt to reconstruct missed dates.
- `plan` previews older daily copies for review. It never removes files or
  frees disk space. It requires today's successful verification. At least the
  seven newest successful daily copies are protected, along with any copy
  less than seven full days old. Manual copies, including those from 6.42B,
  and pending attempts are always outside the candidate set. Before returning
  candidates, the command restores all seven protected copies again. If there
  are no candidates, it rechecks the most recent copy only. Any failure stops
  the preview. Eligibility alone cannot establish that all needed historical
  records remain available. No legal retention period is implied.
- `list` still shows all local candidate folders. An entry does not prove a
  successful restore. Use `verify` to check a specific copy.

### Optional automatic execution

```bash
python -m scripts.backup_dev watch
```

This opt-in foreground process runs the daily command immediately, then checks
the date every minute. Leave the process, Codespace and database running for
automatic operation. Stop it with Ctrl+C. Nothing is installed at boot. It
does not run while the machine is stopped. Restart it after a shutdown.
A PostgreSQL connection error triggers a retry after 15 minutes. Other errors
stop the watcher for inspection. Run a single watcher per local profile.

### Safety and recovery

The CLI uses a nonblocking file lock on the private backup directory. Manual
and scheduled commands cannot overlap during a backup or restore. The lock
is released between polling intervals. Each new scheduled run checks for at
least 768 MiB available on the destination and 456 MiB in /tmp, including the
safety margin. The usual size checks still apply. Allow room for both the
backup and the temporary restored files. No low-space condition triggers
deletion. Monitor both filesystems and arrange independent storage.

The private `.daily` directory under the backup root contains authenticated
receipts bound to UTC dates and backup IDs. The receipt key is derived from
the database backup key for this purpose only. Directory timestamps are
ignored. Replacing a key, moving a receipt to another day or moving the clock
backwards can block the schedule. Investigate before retrying. Receipts do
not prevent deletion or rollback by a host administrator.

An interrupted verification leaves a pending entry. Run `daily` again the
same UTC day after correcting the cause. The retry checks the existing ID.
Use `create` and `verify` for an independent replacement if that copy is
damaged. Pending entries from earlier days are never rotated. A crash between
publishing a copy and writing its first receipt can leave an unmanaged copy.
It remains listed and protected from the preview. A missing receipt cannot
prove that a backup never ran.

## Export to a separate filesystem (6.42D)

Run from the repository root in the active Python environment. Keep using
synthetic data. Choose the exact verified ID from the local list. The local
exercise creates a disposable directory in /tmp and removes it on exit.

```bash
python -m scripts.backup_dev list
python -m scripts.backup_dev export-test "$backup_id"
```

For a retained export, first mount the intended trusted device on the Linux
machine running the CLI. Check the mount and device identity yourself. Use
an existing private directory owned by your account with mode 0700, outside
Git and without symlink components. The filesystem must support POSIX modes,
directory fsync and atomic rename without replacement. Replace the example
path below with your actual mounted destination. Keep the same backup ID.

```bash
destination=/mnt/eporedia-media/private
python -m scripts.backup_dev export "$backup_id" "$destination" &&
python -m scripts.backup_dev verify-export "$destination/$backup_id"
```

The device number must differ from the source backup and configured keys.
Different filesystems can still share physical storage. A Codespace can
only use storage visible to its Linux host. The local exercise does not
test your removable disk, mounting, ejection or long-term durability.

The export verifies the source in isolation, checks space, writes only
the encrypted dump and authenticated encrypted versions, then rehearses a
second restore from staging. The new directory keeps the original ID.
Existing destinations are never replaced. No key files, database credentials,
daily receipts or plaintext PDFs are exported. UUIDs and file sizes remain
visible. Keep the destination private. An interruption can leave a hidden
.export- directory. Do not rely on it. If publication or final sync reports
an error, inspect the medium and verify any resulting folder independently.

After remounting, run verify-export again. It requires the same trusted
application and PostgreSQL tools, the original private database key at
~/.config/eporedia/recovery/database.key and, when there are versions, the
independently recovered EPOREDIA_ARCHIVE_KEY_FILE including historical keys.
It works without the source database, local backup folder or original files.
Never initialize a replacement key for recovery. Keep independent protected
key copies on separate storage. Use only trusted backups because a restore
runs SQL. Verification uses a disposable database and never overwrites live
data. There is no automatic export, key escrow or live recovery command.
