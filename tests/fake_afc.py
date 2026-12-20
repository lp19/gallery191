"""AFC falso (assíncrono) sobre uma pasta local, com a mesma interface que `PmdAfc`."""
import os
import shutil
from pathlib import Path


class LocalAfc:
    name = "iPhone de Teste"

    def __init__(self, root):
        self.root = Path(root)

    async def listdir(self, path):
        return sorted(os.listdir(self.root / path))

    async def stat(self, path):
        st = os.stat(self.root / path)
        return st.st_size, st.st_mtime, os.path.isdir(self.root / path)

    async def exists(self, path):
        return (self.root / path).exists()

    async def pull(self, path, dest):
        shutil.copyfile(self.root / path, dest)

    async def close(self):
        pass


def mount_from_backup(backup, mnt: Path, with_photos_db=False):
    """Reproduz no 'iPhone' (pasta) os ficheiros DCIM de um backup sintético."""
    for rel in backup.files:
        if rel.startswith("Media/DCIM/") or (with_photos_db and rel == "Media/PhotoData/Photos.sqlite"):
            dest = mnt / rel.removeprefix("Media/")
            dest.parent.mkdir(parents=True, exist_ok=True)
            backup.extract(rel, dest)
