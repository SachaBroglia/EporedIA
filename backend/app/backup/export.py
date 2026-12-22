"""Export an authenticated immutable bundle to a private Linux filesystem."""

import ctypes
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from backend.app.backup.bundle import (
    DATABASE,
    BackupError,
    authenticated_dump,
    copy_versions,
    private_dir,
    require_space,
    sync_directory,
    write_private,
)
from backend.app.backup.retained import ID, Profile, check_inventory, outside_git


def check_medium(profile: Profile, directory: Path, *, source=None, ring=None):
    """Check device separation, not the physical identity of the device."""
    outside_git(directory)
    private_dir(directory)
    outside_git(profile.key)
    private_dir(profile.key.parent)
    separate = [profile.key]
    if source is not None:
        separate.append(source)
    if ring is not None:
        profile.check_ring(ring)
        separate.append(ring)
    device = directory.stat().st_dev
    for local in separate:
        if (
            local.stat().st_dev == device
            or local.is_relative_to(directory)
            or directory.is_relative_to(local)
        ):
            raise BackupError(
                "Usa un filesystem separato dalle copie locali e dalle chiavi."
            )


def _publish(work, final):
    """Linux RENAME_NOREPLACE prevents even an empty directory being replaced."""
    rename = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
    if rename is None:
        raise BackupError("Pubblicazione atomica non disponibile.")
    rename.argtypes = [
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_uint,
    ]
    rename.restype = ctypes.c_int
    # Paths are absolute. AT_FDCWD = -100, RENAME_NOREPLACE = 1.
    if rename(-100, os.fsencode(work), -100, os.fsencode(final), 1) != 0:
        errno = ctypes.get_errno()
        raise OSError(errno, os.strerror(errno))
    sync_directory(final.parent)


def transfer(profile, name, destination, versions, store, verify):
    """Copy only authenticated bytes and restore from staging before publication.

    The CLI supplies the catalog from the verified source restore. The same
    operation is exercised in a disposable local directory by export-test.
    """
    if not ID.fullmatch(name):
        raise BackupError("Identificativo non valido.")
    source = profile.lookup(name)
    outside_git(destination)
    private_dir(destination)
    if any(
        destination.is_relative_to(path) or path.is_relative_to(destination)
        for path in (profile.copies, profile.key.parent)
    ):
        raise BackupError("Destinazione non separata.")
    final = destination / name
    if os.path.lexists(final):
        raise BackupError("Copia già presente. Nessun file sovrascritto.")
    check_inventory(source, versions)
    packet = authenticated_dump(source, profile.key, backup_id=name)[1]
    require_space(
        destination,
        len(packet) + 8192 + sum(info.byte_size + 8192 for _, info in versions),
    )
    original = destination.stat()
    with TemporaryDirectory(dir=destination, prefix=".export-") as temp:
        work = Path(temp)
        if not os.path.samestat(original, work.parent.stat()):
            raise BackupError("Destinazione cambiata.")
        write_private(work / DATABASE, packet)
        del packet
        copy_versions(store, versions, work / "objects")
        sync_directory(work)
        if verify(work, name) != versions:
            raise BackupError("Catalogo esportato non corrispondente.")
        if not os.path.samestat(original, work.parent.stat()):
            raise BackupError("Destinazione cambiata.")
        _publish(work, final)
    return final
