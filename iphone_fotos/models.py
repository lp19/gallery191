"""Modelos de dados da biblioteca de fotos."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path

NONE_KEY = "__sem_album__"
NO_ALBUM_TITLE = "Sem Album"
VIDEO_EXT = {".MOV", ".MP4", ".M4V"}

# Uma seleção é um conjunto de pares (pk da foto, chave do álbum): "esta foto, nesta pasta".
Selection = set


@dataclass(eq=False)
class Asset:
    pk: int
    rel: str                       # caminho dentro do backup (Media/DCIM/...)
    date: dt.datetime | None       # data em que foi tirada (UTC)
    size: int = 0                  # bytes (inclui o vídeo da Live Photo)
    available: bool = True         # False: o original só existe no iCloud
    companions: tuple[str, ...] = ()
    lat: float | None = None       # localização (graus), se a foto a tiver
    lon: float | None = None

    @property
    def has_gps(self) -> bool:
        return self.lat is not None and self.lon is not None

    @property
    def name(self) -> str:
        return Path(self.rel).name

    @property
    def is_video(self) -> bool:
        return Path(self.rel).suffix.upper() in VIDEO_EXT

    @property
    def is_live(self) -> bool:
        return bool(self.companions)


@dataclass(eq=False)
class Album:
    key: str
    title: str
    path: Path                     # pasta de destino relativa (inclui as pastas-pai)
    parent: str | None = None
    is_folder: bool = False        # pasta de álbuns (não contém fotos diretamente)
    children: list[str] = field(default_factory=list)
    assets: list[int] = field(default_factory=list)


class Library:
    """Fotos e álbuns de um backup."""

    def __init__(self, assets: dict[int, Asset], albums: dict[str, Album], membership: dict[int, list[str]]):
        self.assets = assets
        self.albums = albums
        self.membership = membership          # pk -> chaves dos álbuns (ou [NONE_KEY])
        self.roots = [k for k, a in albums.items() if a.parent is None]
        self.quick = False                    # True: vista rápida por USB (organizada por data, sem álbuns)

    # -- consulta -----------------------------------------------------------
    def keys_of(self, pk: int) -> list[str]:
        return self.membership.get(pk, [NONE_KEY])

    def descendants(self, key: str) -> list[str]:
        """O álbum e, se for pasta, todos os álbuns que contém."""
        out, todo = [], [key]
        while todo:
            k = todo.pop()
            out.append(k)
            todo.extend(self.albums[k].children)
        return out

    def assets_in(self, key: str) -> list[int]:
        seen, out = set(), []
        for k in self.descendants(key):
            for pk in self.albums[k].assets:
                if pk not in seen:
                    seen.add(pk)
                    out.append(pk)
        return out

    def sorted_pks(self, pks) -> list[int]:
        return sorted(pks, key=lambda p: (self.assets[p].date or dt.datetime.min.replace(tzinfo=dt.timezone.utc), p))

    def all_pks(self) -> list[int]:
        return self.sorted_pks(self.assets)

    def find_album(self, spec: str) -> list[str]:
        """Procura álbuns por título ou por caminho ('Pasta/Álbum'), sem distinguir maiúsculas."""
        want = spec.strip().strip("/").casefold()
        return [k for k, a in self.albums.items()
                if a.title.casefold() == want or a.path.as_posix().casefold() == want]

    # -- seleção ------------------------------------------------------------
    def pairs_for_album(self, key: str, only_available=True) -> set[tuple[int, str]]:
        pairs = set()
        for k in self.descendants(key):
            for pk in self.albums[k].assets:
                if self.assets[pk].available or not only_available:
                    pairs.add((pk, k))
        return pairs

    def pairs_for_all(self) -> set[tuple[int, str]]:
        return {(pk, k) for pk, a in self.assets.items() if a.available for k in self.keys_of(pk)}

    def pairs_for_asset(self, pk: int, scope: set[str] | None = None) -> set[tuple[int, str]]:
        return {(pk, k) for k in self.keys_of(pk) if scope is None or k in scope}

    def targets(self, selection) -> dict[int, list[Path]]:
        """Seleção -> pk -> pastas de destino."""
        out: dict[int, list[Path]] = {}
        for pk, key in selection:
            out.setdefault(pk, []).append(self.albums[key].path)
        return {pk: sorted(set(v)) for pk, v in out.items()}

    def summary(self, selection) -> tuple[int, int, int]:
        """(fotos distintas, cópias a escrever, bytes no destino)"""
        pks = {pk for pk, _ in selection}
        return len(pks), len(selection), sum(self.assets[pk].size for pk, _ in selection)

    def located(self) -> list[Asset]:
        """Fotos com localização (incluindo as só no iCloud: a localização está na base de dados)."""
        return [a for a in self.assets.values() if a.has_gps]

    def stats(self) -> tuple[int, int, int]:
        """(total, só no iCloud, nº de álbuns reais)"""
        missing = sum(1 for a in self.assets.values() if not a.available)
        n_albums = sum(1 for a in self.albums.values() if not a.is_folder and a.key != NONE_KEY)
        return len(self.assets), missing, n_albums


def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n} B"
