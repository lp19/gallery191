"""Acesso só de leitura a um backup do iPhone (encriptado ou não)."""
from __future__ import annotations

import datetime as dt
import plistlib
import shutil
import sqlite3
import tempfile
import threading
from pathlib import Path
from typing import Callable

from .errors import FotosError, NeedPassword

DOMAIN = "CameraRollDomain"
PHOTOS_DB = "Media/PhotoData/Photos.sqlite"


def find_backup_dir(path) -> Path:
    path = Path(path).expanduser()
    if (path / "Manifest.plist").exists():
        return path
    subs = [d for d in path.iterdir() if (d / "Manifest.plist").exists()] if path.is_dir() else []
    if len(subs) == 1:
        return subs[0]
    if len(subs) > 1:
        raise FotosError(f"Há vários backups em {path}; indica a pasta de um deles.")
    raise FotosError(f"Não encontrei um backup do iPhone em {path}")


def describe(path) -> dict:
    """Nome do dispositivo e data do backup, para mostrar ao utilizador."""
    path = Path(path)
    info = {"name": path.name, "date": None}
    try:
        with open(path / "Info.plist", "rb") as f:
            p = plistlib.load(f)
        info["name"] = p.get("Device Name") or info["name"]
        info["date"] = p.get("Last Backup Date")
    except (OSError, plistlib.InvalidFileException):
        pass
    return info


def latest_backup(root: Path) -> Path | None:
    try:
        found = [d for d in Path(root).iterdir() if (d / "Manifest.plist").exists()]
    except OSError:
        return None
    return max(found, key=lambda d: (d / "Manifest.plist").stat().st_mtime, default=None)


def _blob_size(blob) -> int:
    """Tamanho do ficheiro, guardado dentro do blob (NSKeyedArchiver) do Manifest.db."""
    try:
        for obj in plistlib.loads(blob)["$objects"]:
            if isinstance(obj, dict) and "Size" in obj:
                return int(obj["Size"])
    except Exception:
        pass
    return 0


class Backup:
    def __init__(self, path, password: str | None = None):
        self.path = Path(path)
        self._lock = threading.Lock()
        try:
            with open(self.path / "Manifest.plist", "rb") as f:
                self.encrypted = bool(plistlib.load(f).get("IsEncrypted"))
        except OSError as e:
            raise FotosError(f"Backup ilegível: {e}") from e
        self.tmp = Path(tempfile.mkdtemp(prefix="iphfotos_"))
        try:
            manifest = self.tmp / "Manifest.db"
            if self.encrypted:
                if not password:
                    raise NeedPassword()
                try:
                    from iphone_backup_decrypt import EncryptedBackup
                except ImportError as e:
                    raise FotosError("O backup está encriptado: instala com 'pip install iphone_backup_decrypt'.") from e
                try:
                    self._enc = EncryptedBackup(backup_directory=str(self.path), passphrase=password)
                    self._enc.save_manifest_file(str(manifest))
                except Exception as e:
                    raise NeedPassword("Password incorreta.") from e
            else:
                shutil.copyfile(self.path / "Manifest.db", manifest)
            con = sqlite3.connect(manifest)
            self.files: dict[str, str] = {}
            self.sizes: dict[str, int] = {}
            for fid, rel, blob in con.execute(
                    "SELECT fileID, relativePath, file FROM Files WHERE domain=? AND flags=1", (DOMAIN,)):
                self.files[rel] = fid
                if rel.startswith("Media/DCIM/"):
                    self.sizes[rel] = _blob_size(blob)
            con.close()
        except BaseException:
            shutil.rmtree(self.tmp, ignore_errors=True)
            raise

    @property
    def id(self) -> str:
        return self.path.name

    def extract(self, rel: str, dest) -> None:
        dest = Path(dest)
        if self.encrypted:
            with self._lock:
                self._enc.extract_file(relative_path=rel, domain_like=DOMAIN, output_filename=str(dest))
        else:
            fid = self.files[rel]
            shutil.copyfile(self.path / fid[:2] / fid, dest)

    def photos_db(self) -> Path:
        """Extrai o Photos.sqlite (com o WAL/SHM, onde podem estar as alterações recentes)."""
        if PHOTOS_DB not in self.files:
            raise FotosError("Photos.sqlite não encontrado no backup.")
        db = self.tmp / "Photos.sqlite"
        self.extract(PHOTOS_DB, db)
        for ext in ("-wal", "-shm"):
            if PHOTOS_DB + ext in self.files:
                self.extract(PHOTOS_DB + ext, Path(str(db) + ext))
        return db

    def close(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)


def open_backup(path, password: str | None = None,
                ask_password: Callable[[bool], str | None] | None = None, attempts: int = 3) -> Backup:
    """Abre um backup; se estiver encriptado pede a password (até `attempts` vezes).
    `ask_password(repetir)` devolve a password ou None se o utilizador desistir."""
    retry = False
    for _ in range(attempts):
        try:
            return Backup(path, password)
        except NeedPassword:
            password = ask_password(retry) if ask_password else None
            if not password:
                raise FotosError("O backup está encriptado: indica a password do backup.")
            retry = True
    raise FotosError("Password incorreta.")
