"""Ver o que foi exportado: biblioteca por álbuns construída a partir do manifesto.csv do destino."""
from __future__ import annotations

import datetime as dt
import hashlib
import shutil
import tempfile
from pathlib import Path

from .errors import FotosError
from .exporter import MANIFEST, _read_manifest
from .models import VIDEO_EXT, Album, Asset, Library


class FolderSource:
    """Pasta de destino lida como origem (mesma interface de leitura que `Backup`)."""
    encrypted = False

    def __init__(self, root: Path):
        self.path = Path(root)
        self.id = "out-" + hashlib.sha1(str(self.path.resolve()).encode()).hexdigest()[:12]
        self.tmp = Path(tempfile.mkdtemp(prefix="iphfotos_"))
        self.files: dict[str, str] = {}
        self.sizes: dict[str, int] = {}

    def file_path(self, rel: str) -> Path:
        return self.path / rel

    def extract(self, rel: str, dest) -> None:
        shutil.copyfile(self.path / rel, dest)

    def close(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)       # a pasta exportada nunca é apagada


def scan_export(root) -> tuple[FolderSource, Library]:
    """Álbuns = subpastas do destino, tal como o manifesto as regista. Só entram ficheiros que ainda existem."""
    root = Path(root).expanduser()
    rows = _read_manifest(root / MANIFEST)
    if not rows:
        raise FotosError("Não há nada exportado nesta pasta (falta o manifesto.csv).")
    src = FolderSource(root)

    by_album: dict[str, list[tuple[str, str, str, str]]] = {}
    for (album, name), r in rows.items():
        rel = f"{album}/{name}"
        p = root / rel
        if p.is_file():
            src.files[rel] = rel
            src.sizes[rel] = p.stat().st_size
            by_album.setdefault(album, []).append((name, rel, r[2], r[3]))
    if not by_album:
        src.close()
        raise FotosError("Os ficheiros do manifesto já não existem nesta pasta.")

    albums: dict[str, Album] = {}

    def ensure(path: Path) -> Album:
        key = "r:" + path.as_posix()
        if key not in albums:
            parent = ensure(path.parent) if path.parent != Path(".") else None
            a = Album(key, path.name, path, parent.key if parent else None, is_folder=True)
            albums[key] = a
            if parent:
                parent.children.append(key)
        return albums[key]

    assets: dict[int, Asset] = {}
    membership: dict[int, list[str]] = {}
    seen: dict[str, int] = {}                              # caminho no iPhone -> pk (a mesma foto em vários álbuns)
    pk = 0
    for album, items in sorted(by_album.items()):
        stems = {Path(n).stem for n, _, _, _ in items if Path(n).suffix.upper() not in VIDEO_EXT}
        leaf = ensure(Path(album))
        leaf.is_folder = False
        for name, rel, iphone_path, date in items:
            is_video = Path(name).suffix.upper() in VIDEO_EXT
            if is_video and Path(name).stem in stems:
                continue                                   # vídeo da Live Photo: acompanha a foto
            comps = () if is_video else tuple(
                f"{album}/{n}" for n, _, _, _ in items
                if Path(n).stem == Path(name).stem and Path(n).suffix.upper() in VIDEO_EXT)
            pid = seen.get(iphone_path)
            if pid is None:
                pk += 1
                pid = seen[iphone_path] = pk
                try:
                    when = dt.datetime.fromisoformat(date) if date else None
                except ValueError:
                    when = None
                assets[pid] = Asset(pk=pid, rel=rel, date=when,
                                    size=sum(src.sizes.get(r, 0) for r in (rel, *comps)), companions=comps)
            membership.setdefault(pid, []).append(leaf.key)
            leaf.assets.append(pid)
    lib = Library(assets, albums, membership)
    for a in albums.values():
        a.assets = lib.sorted_pks(a.assets)
        a.children.sort(key=lambda k: albums[k].title.casefold())
    lib.roots.sort(key=lambda k: albums[k].title.casefold())
    return src, lib
