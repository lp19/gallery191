"""Lê o Photos.sqlite e constrói a biblioteca (fotos, álbuns, pastas)."""
from __future__ import annotations

import datetime as dt
import re
import sqlite3
from pathlib import Path

from .backup import Backup
from .models import NO_ALBUM_TITLE, NONE_KEY, VIDEO_EXT, Album, Asset, Library

APPLE_EPOCH = dt.datetime(2001, 1, 1, tzinfo=dt.timezone.utc)
KIND_USER_ALBUM = 2
KIND_FOLDER = 4000
INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def safe_name(s: str) -> str:
    """Nome de pasta válido em Windows, Linux e macOS."""
    s = INVALID.sub("_", s).strip().rstrip(". ") or "_"
    if s.split(".")[0].upper() in RESERVED:
        s = "_" + s
    return s


def valid_gps(lat, lon):
    """O Photos.sqlite usa -180 (ou NULL) para 'sem localização'. 0,0 também não é uma foto real."""
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        return None, None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
        return None, None
    return lat, lon


def _columns(con, table) -> set[str]:
    return {c[1] for c in con.execute(f"PRAGMA table_info({table})")}


def scan(backup: Backup) -> Library:
    con = sqlite3.connect(backup.photos_db())
    try:
        return _build(con, backup)
    finally:
        con.close()


def _build(con, backup: Backup) -> Library:
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    asset_t = "ZASSET" if "ZASSET" in tables else "ZGENERICASSET"  # iOS 14+ / iOS 13-

    # Vídeos das Live Photos: ficheiros .MOV/.MP4 com o mesmo nome e que não são assets
    by_stem: dict[tuple[str, str], list[str]] = {}
    for rel in backup.files:
        if rel.startswith("Media/DCIM/"):
            p = Path(rel)
            by_stem.setdefault((str(p.parent), p.stem.upper()), []).append(rel)

    acols = _columns(con, asset_t)
    gps = ("ZLATITUDE", "ZLONGITUDE") if {"ZLATITUDE", "ZLONGITUDE"} <= acols else ("NULL", "NULL")
    rows = list(con.execute(
        f"SELECT Z_PK, ZDIRECTORY, ZFILENAME, ZDATECREATED, {gps[0]}, {gps[1]} FROM {asset_t} "
        f"WHERE ZTRASHEDSTATE=0 AND ZDIRECTORY LIKE 'DCIM/%'"))
    asset_rels = {f"Media/{d}/{f}" for _, d, f, _, _, _ in rows}

    assets: dict[int, Asset] = {}
    for pk, d, f, date, lat, lon in rows:
        rel = f"Media/{d}/{f}"
        lat, lon = valid_gps(lat, lon)
        p = Path(rel)
        comps = tuple(r for r in by_stem.get((str(p.parent), p.stem.upper()), [])
                      if r != rel and r not in asset_rels and Path(r).suffix.upper() in VIDEO_EXT)
        when = APPLE_EPOCH + dt.timedelta(seconds=date) if date is not None else None
        assets[pk] = Asset(pk=pk, rel=rel, date=when,
                           size=sum(backup.sizes.get(r, 0) for r in (rel, *comps)),
                           available=rel in backup.files, companions=comps, lat=lat, lon=lon)

    # --- álbuns e pastas
    cols = _columns(con, "ZGENERICALBUM")
    parent_sel = "ZPARENTFOLDER" if "ZPARENTFOLDER" in cols else "NULL"
    raw, parent_of = {}, {}
    for pk, title, kind, par in con.execute(
            f"SELECT Z_PK, ZTITLE, ZKIND, {parent_sel} FROM ZGENERICALBUM WHERE ZTRASHEDSTATE=0"):
        if title and kind in (KIND_USER_ALBUM, KIND_FOLDER):
            raw[pk] = (title, kind)
            parent_of[pk] = par

    albums: dict[str, Album] = {}
    taken: set[Path] = set()

    def build(pk, trail=()):
        key = f"a{pk}"
        if key in albums:
            return albums[key]
        if pk in trail:
            return None
        title, kind = raw[pk]
        par = parent_of.get(pk)
        par_album = build(par, trail + (pk,)) if par in raw else None
        base = (par_album.path if par_album else Path()) / safe_name(title)
        path, i = base, 2
        while path in taken:                      # dois álbuns com o mesmo nome na mesma pasta
            path = base.with_name(f"{base.name} ({i})")
            i += 1
        taken.add(path)
        a = Album(key=key, title=title, path=path, parent=par_album.key if par_album else None,
                  is_folder=(kind == KIND_FOLDER))
        albums[key] = a
        if par_album:
            par_album.children.append(key)
        return a

    for pk in sorted(raw):
        build(pk)

    # A tabela de ligação álbum<->foto muda de nome conforme a versão do iOS (Z_26ASSETS, Z_28ASSETS...)
    join = None
    for t in sorted(tables):
        if re.fullmatch(r"Z_\d+ASSETS", t):
            c = [x[1] for x in con.execute(f"PRAGMA table_info({t})")]
            a = [x for x in c if re.fullmatch(r"Z_\d+ALBUMS", x)]
            s = [x for x in c if re.fullmatch(r"Z_\d+ASSETS", x)]
            if a and s:
                join = (t, a[0], s[0])
                break

    membership: dict[int, list[str]] = {}
    if join:
        t, ac, sc = join
        for alb, ast in con.execute(f"SELECT {ac}, {sc} FROM {t}"):
            key = f"a{alb}"
            if ast in assets and key in albums and not albums[key].is_folder:
                if key not in membership.setdefault(ast, []):
                    membership[ast].append(key)
                    albums[key].assets.append(ast)

    # "Sem Album": fotos que não estão em nenhum álbum
    loose = [pk for pk in assets if pk not in membership]
    if loose:
        albums[NONE_KEY] = Album(key=NONE_KEY, title=NO_ALBUM_TITLE, path=Path(NO_ALBUM_TITLE), assets=loose)
    lib = Library(assets, albums, membership)
    for album in albums.values():                 # fotos de cada álbum por ordem cronológica
        album.assets = lib.sorted_pks(album.assets)
    lib.roots.sort(key=lambda k: (k == NONE_KEY, albums[k].title.casefold()))
    for album in albums.values():
        album.children.sort(key=lambda k: albums[k].title.casefold())
    return lib
