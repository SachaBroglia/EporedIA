"""Private per-user development backups. No database or application imports."""

import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

from backend.app.backup.bundle import (
    DATABASE,
    BackupError,
    private_bytes,
    private_dir,
    sync_directory,
    write_private,
)

ID = re.compile(r"backup-[0-9a-f]{32}")


def outside_git(path: Path):
    if (
        not path.is_absolute()
        or path.resolve() != path
        or any((parent / ".git").exists() for parent in (path, *path.parents))
    ):
        raise BackupError("Usa percorsi assoluti fuori da Git e senza collegamenti.")


@dataclass(frozen=True)
class Profile:
    home: Path

    @property
    def copies(self):
        return self.home / ".local/share/eporedia/backups"

    @property
    def key(self):
        return self.home / ".config/eporedia/recovery/database.key"

    def prepare(self, *, initialize=False):
        for folder in (self.copies, self.key.parent):
            outside_git(folder)
            if initialize:
                folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            private_dir(folder)
        if initialize and not self.key.exists():
            if any(self.copies.iterdir()):
                raise BackupError(
                    "Copie esistenti senza chiave. Recupera la chiave originale."
                )
            write_private(self.key, os.urandom(32))
            sync_directory(self.key.parent)
        if len(private_bytes(self.key, 32)) != 32:
            raise BackupError("Chiave di backup non valida.")

    def lookup(self, name: str):
        if not ID.fullmatch(name):
            raise BackupError("Identificativo di backup non valido.")
        folder = self.copies / name
        private_dir(folder)
        return folder

    def entries(self):
        private_dir(self.copies)
        for folder in sorted(self.copies.iterdir()):
            if ID.fullmatch(folder.name):
                yield self.lookup(folder.name)

    def archive_settings(self, env):
        root = env.get("EPOREDIA_ARCHIVE_ROOT")
        ring = env.get("EPOREDIA_ARCHIVE_KEY_FILE")
        if root is None and ring is None:
            return None, None
        if not root or not ring:
            raise BackupError("Configurazione archivio incompleta.")
        root, ring = Path(root), Path(ring)
        self.check_ring(ring)
        outside_git(root)
        if any(
            root.is_relative_to(folder) or folder.is_relative_to(root)
            for folder in (self.copies, self.key.parent)
        ):
            raise BackupError("Separare archivio, copie e chiavi.")
        return root, ring

    def check_ring(self, ring):
        outside_git(ring)
        if ring.is_relative_to(self.copies) or ring == self.key:
            raise BackupError("Tenere separate le chiavi dell'archivio.")


def check_inventory(folder, versions):
    """Match the exact set of encrypted objects to the authenticated dump."""
    private_dir(folder)
    if {item.name for item in folder.iterdir()} != {DATABASE, "objects"}:
        raise BackupError("Contenuto della copia inatteso.")
    root = folder / "objects"
    private_dir(root)
    expected = {}
    for ref, _ in versions:
        expected.setdefault(ref.company_id.hex, set()).add(ref.version_id.hex + ".enc")
    for company in root.iterdir():
        names = expected.pop(company.name, None)
        if names is None:
            raise BackupError("Cartella inattesa nella copia.")
        private_dir(company)
        for file in company.iterdir():
            info = file.lstat()
            if (
                file.name not in names
                or not stat.S_ISREG(info.st_mode)
                or info.st_nlink != 1
            ):
                raise BackupError("Oggetto inatteso nella copia.")
            names.remove(file.name)
        if names:
            raise BackupError("Versioni mancanti nella copia.")
    if expected:
        raise BackupError("Copia incompleta.")
