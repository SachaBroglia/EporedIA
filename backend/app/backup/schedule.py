"""One retained local backup per UTC day. Rotation is advisory only."""

import base64
import fcntl
import os
import time
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from backend.app.backup.bundle import (
    BackupError,
    private_bytes,
    private_dir,
    require_space,
    sync_directory,
    write_private,
)
from backend.app.backup.retained import ID, Profile

KEEP = 7
DAY = 86400


@contextmanager
def exclusive(profile: Profile):
    """Serialize manual and scheduled operations without stale PID files."""
    private_dir(profile.copies)
    fd = os.open(profile.copies, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise BackupError("Altra operazione di backup in corso.") from None
        yield
    finally:
        os.close(fd)


@dataclass(frozen=True)
class Record:
    started: int
    name: str
    verified: bool

    @property
    def day(self):
        return datetime.fromtimestamp(self.started, UTC).date()


def _cipher(profile):
    key = private_bytes(profile.key, 32)
    if len(key) != 32:
        raise BackupError("Chiave di backup non valida.")
    derived = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=None,
        info=b"EporedIA/backup/daily-receipts/v1",
    ).derive(key)
    return Fernet(base64.urlsafe_b64encode(derived))


def _save(profile, entry):
    """Atomically save a pending or verified receipt next to, never in, the copy."""
    directory = profile.copies / ".daily"
    directory.mkdir(exist_ok=True, mode=0o700)
    private_dir(directory)
    sync_directory(profile.copies)
    path = directory / entry.day.isoformat()
    value = f"{entry.started} {entry.name} {int(entry.verified)}".encode("ascii")
    with TemporaryDirectory(dir=directory, prefix=".write-") as temp:
        work = Path(temp) / "record"
        write_private(work, _cipher(profile).encrypt(value))
        os.replace(work, path)
        sync_directory(directory)


def history(profile, now):
    """Use only authenticated schedule dates, never copy or directory mtimes."""
    directory = profile.copies / ".daily"
    if not directory.exists() and not directory.is_symlink():
        return []
    private_dir(directory)
    cipher = _cipher(profile)
    seen = set()
    entries = []
    for path in directory.iterdir():
        if path.name.startswith(".write-"):
            continue
        try:
            raw = cipher.decrypt(private_bytes(path, 512)).decode("ascii")
            stamp, name, flag = raw.split(" ")
            entry = Record(int(stamp), name, flag == "1")
            if (
                flag not in ("0", "1")
                or not ID.fullmatch(name)
                or name in seen
                or not 0 <= entry.started <= now
                or entry.day.isoformat() != path.name
            ):
                raise ValueError
        except (InvalidToken, ValueError, OverflowError):
            raise BackupError(
                "Registro giornaliero non valido. Controlla chiave e orologio."
            ) from None
        seen.add(name)
        entries.append(entry)
    return sorted(entries, key=lambda r: r.started, reverse=True)


def daily(profile, create, verify, *, now):
    """Caller holds the lock. A failed restore never marks a day successful."""
    today = datetime.fromtimestamp(now, UTC).date()
    entries = history(profile, now)
    current = entries[0] if entries and entries[0].day == today else None
    if current is None:
        require_space(Path("/tmp"), 200 * 1024**2)
        require_space(profile.copies, 512 * 1024**2)
        folder = create(profile)
        if profile.lookup(folder.name) != folder:
            raise BackupError("Destinazione inattesa.")
        current = Record(now, folder.name, False)
        _save(profile, current)
        action = "creata"
    else:
        action = "riutilizzata"
        profile.lookup(current.name)
        if current.verified:
            _save(profile, Record(current.started, current.name, False))
    count = verify(profile, current.name)
    _save(profile, Record(current.started, current.name, True))
    return f"OK — copia giornaliera {action} e verificata. {current.name} · versioni {count}"


def review(profile, verify, *, now):
    """Preview only. Require a recent successful restore and recheck all keepers."""
    entries = history(profile, now)
    today = datetime.fromtimestamp(now, UTC).date()
    if not entries or entries[0].day != today or not entries[0].verified:
        raise BackupError("Prima completa la verifica giornaliera di oggi.")
    good = [item for item in entries if item.verified]
    protected = good[:KEEP]
    candidates = [item for item in good[KEEP:] if now - item.started >= KEEP * DAY]
    for item in good:
        profile.lookup(item.name)
    # Rehearse the protected set before suggesting any old copy for review.
    for item in protected if candidates else protected[:1]:
        verify(profile, item.name)
    return candidates


def watch(run: Callable[[], str], *, retry=(), clock=time.time, sleep=time.sleep):
    """Run on startup and on the next UTC date while this process is alive."""
    last: date | None = None
    while True:
        now = int(clock())
        today = datetime.fromtimestamp(now, UTC).date()
        if last is not None and today < last:
            raise BackupError("Orologio arretrato. Controlla la data.")
        if last != today:
            try:
                result = run()
            except retry:
                print("Database non disponibile. Riprovo tra 15 minuti.", flush=True)
                sleep(900)
                continue
            print(result, flush=True)
            last = today
        sleep(60)
