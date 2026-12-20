"""Fase 1: ver as fotos logo, por USB (AFC), sem esperar pelo backup.

`AfcSource` tem a mesma interface de leitura que `Backup`, para o exportador, a biblioteca e as miniaturas.
Se o iPhone deixar ler o Photos.sqlite por AFC, aparecem logo os álbuns reais; senão organiza-se por ano/mês
e os álbuns chegam com o backup."""
from __future__ import annotations

import asyncio
import datetime as dt
import shutil
import tempfile
import threading
from pathlib import Path

from .device import AsyncLoop, PmdAfc, first_udid
from .errors import Cancelled, FotosError
from .models import VIDEO_EXT, Album, Asset, Library

MEDIA_EXT = {".JPG", ".JPEG", ".PNG", ".HEIC", ".HEIF", ".GIF", ".TIF", ".TIFF", ".DNG"} | VIDEO_EXT
MONTHS = ["Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho", "Julho", "Agosto", "Setembro",
          "Outubro", "Novembro", "Dezembro"]
PHOTOS_DB_AFC = "PhotoData/Photos.sqlite"
STAT_CONCURRENCY = 8


class AfcSource:
    encrypted = False

    def __init__(self, afc, loop: AsyncLoop, udid: str = "", name: str = ""):
        self.afc, self.loop, self.udid = afc, loop, udid
        self.name = name or getattr(afc, "name", "") or "iPhone"
        self.id = udid or "usb"
        self.tmp = Path(tempfile.mkdtemp(prefix="iphfotos_"))
        self.files: dict[str, str] = {}
        self.sizes: dict[str, int] = {}
        self.mtimes: dict[str, float] = {}

    @classmethod
    def connect(cls, log, cancel: threading.Event | None = None) -> "AfcSource":
        udid = first_udid()
        loop = AsyncLoop()
        try:
            afc = loop.run(PmdAfc.open(udid, log, cancel))
        except BaseException:
            loop.stop()
            raise
        return cls(afc, loop, udid)

    # -- leitura ------------------------------------------------------------------
    def index(self, log=None, cancel: threading.Event | None = None) -> None:
        self.loop.run(self._index(log, cancel))

    async def _index(self, log, cancel):
        try:
            dirs = await self.afc.listdir("DCIM")
        except Exception as e:
            raise FotosError("O iPhone não mostra a pasta DCIM. Desbloqueia-o e tenta outra vez.") from e
        sem = asyncio.Semaphore(STAT_CONCURRENCY)

        async def one(d, name):
            if cancel and cancel.is_set():
                raise Cancelled("Cancelado.")
            if Path(name).suffix.upper() not in MEDIA_EXT:
                return
            async with sem:
                try:
                    size, mtime, isdir = await self.afc.stat(f"DCIM/{d}/{name}")
                except Exception:
                    return
            if not isdir:
                rel = f"Media/DCIM/{d}/{name}"
                self.files[rel], self.sizes[rel], self.mtimes[rel] = rel, size, mtime

        for d in sorted(dirs):
            try:
                names = await self.afc.listdir(f"DCIM/{d}")
            except Exception:
                continue                                  # não é uma pasta
            await asyncio.gather(*(one(d, n) for n in names))
            if log:
                log(f"  {d}: {len(self.files)} ficheiros até agora")

    def extract(self, rel: str, dest) -> None:
        self.loop.run(self.afc.pull(rel.removeprefix("Media/"), str(dest)))

    def photos_db(self) -> Path:
        """Tenta ler o Photos.sqlite por AFC (com WAL/SHM). Falha com FotosError se o iOS não o permitir."""
        db = self.tmp / "Photos.sqlite"
        if not self.loop.run(self.afc.exists(PHOTOS_DB_AFC)):
            raise FotosError("O iPhone não expõe o Photos.sqlite por USB.")
        self.loop.run(self.afc.pull(PHOTOS_DB_AFC, str(db)))
        for ext in ("-wal", "-shm"):
            try:
                if self.loop.run(self.afc.exists(PHOTOS_DB_AFC + ext)):
                    self.loop.run(self.afc.pull(PHOTOS_DB_AFC + ext, str(db) + ext))
            except FotosError:
                pass
        return db

    def close(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)
        try:
            self.loop.run(self.afc.close())
        except Exception:
            pass
        self.loop.stop()


def scan_device(src: AfcSource) -> Library:
    """Biblioteca de pastas Ano > Mês a partir do que existe em DCIM."""
    names = list(src.files)
    stems = {}
    for rel in names:
        p = Path(rel)
        if p.suffix.upper() not in VIDEO_EXT:
            stems[(str(p.parent), p.stem.upper())] = rel
    companion_of: dict[str, list[str]] = {}
    for rel in names:                                      # .MOV com o nome de uma foto = vídeo da Live Photo
        p = Path(rel)
        owner = stems.get((str(p.parent), p.stem.upper()))
        if p.suffix.upper() in VIDEO_EXT and owner:
            companion_of.setdefault(owner, []).append(rel)
    skip = {c for cs in companion_of.values() for c in cs}

    assets: dict[int, Asset] = {}
    albums: dict[str, Album] = {}
    membership: dict[int, list[str]] = {}
    for pk, rel in enumerate(sorted((r for r in names if r not in skip), key=lambda r: (src.mtimes[r], r)), 1):
        comps = tuple(companion_of.get(rel, ()))
        ts = src.mtimes[rel]
        assets[pk] = Asset(pk=pk, rel=rel, date=dt.datetime.fromtimestamp(ts, tz=dt.timezone.utc),
                           size=sum(src.sizes[r] for r in (rel, *comps)), companions=comps)
        local = dt.datetime.fromtimestamp(ts)
        ykey, mkey = f"y{local.year}", f"m{local.year}-{local.month:02d}"
        if ykey not in albums:
            albums[ykey] = Album(ykey, str(local.year), Path(str(local.year)), None, True)
        if mkey not in albums:
            title = f"{local.month:02d} - {MONTHS[local.month - 1]}"
            albums[mkey] = Album(mkey, title, Path(str(local.year)) / title, ykey)
            albums[ykey].children.append(mkey)
        albums[mkey].assets.append(pk)
        membership[pk] = [mkey]
    lib = Library(assets, albums, membership)
    lib.quick = True
    lib.roots.sort(key=lambda k: albums[k].title, reverse=True)      # o mais recente primeiro
    for a in albums.values():
        a.children.sort(key=lambda k: albums[k].title, reverse=True)
    return lib


def scan_usb(src: AfcSource, log=None) -> Library:
    """Tenta os álbuns reais pelo AFC; se o iOS não deixar, cai para Ano/Mês."""
    from .library import scan
    try:
        lib = scan(src)
        if lib.assets:
            if log:
                log("Álbuns lidos diretamente do iPhone.")
            return lib
    except Exception as e:                                # não suportado nesta versão do iOS, ou base de dados inconsistente
        if log:
            log(f"Álbuns indisponíveis por USB ({e}); vista por data até ao fim do backup.")
    return scan_device(src)
