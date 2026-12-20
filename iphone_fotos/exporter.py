"""Exporta a seleção para pastas por álbum, com a data real em cada ficheiro."""
from __future__ import annotations

import csv
import hashlib
import os
import shutil
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .backup import Backup
from .errors import Cancelled, FotosError
from .models import Library

MANIFEST = "manifesto.csv"
HEADER = ["album", "ficheiro", "caminho_no_iphone", "data_tirada_utc", "sha256"]
Progress = Callable[[int, int, str], None]


@dataclass
class Result:
    exported: int = 0                 # fotos/vídeos processados
    copies: int = 0                   # ficheiros escritos ou reconhecidos no destino
    already_there: int = 0            # já existiam de uma corrida anterior
    skipped_icloud: int = 0           # originais só no iCloud
    errors: list[str] = field(default_factory=list)
    out: Path | None = None


def sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _unique(path: Path, used: set[Path]) -> Path:
    cand, i = path, 1
    while cand in used or cand.exists():
        cand = path.with_name(f"{path.stem}_{i}{path.suffix}")
        i += 1
    used.add(cand)
    return cand


def _try_link(src: Path, dest: Path) -> bool:
    """Hardlink; devolve False (e o chamador copia) em sistemas que não o permitem (FAT/exFAT, outro volume)."""
    try:
        os.link(src, dest)
        return True
    except OSError:
        return False


def _read_manifest(path: Path) -> dict[tuple[str, str], list[str]]:
    if not path.exists():
        return {}
    with open(path, newline="", encoding="utf-8") as f:
        rd = csv.reader(f)
        next(rd, None)
        return {(r[0], r[1]): r for r in rd if len(r) == 5}


def export(backup: Backup, lib: Library, selection, out, *, rename=True, hardlink=False,
           progress: Progress | None = None, cancel: threading.Event | None = None) -> Result:
    """Exporta só o que está em `selection` (pares pk/álbum). O backup nunca é alterado."""
    out = Path(out).expanduser()
    try:
        out.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise FotosError(f"Não consigo criar a pasta de destino: {e}") from e

    res = Result(out=out)
    targets = lib.targets(selection)
    pks = lib.sorted_pks(targets)
    manifest = _read_manifest(out / MANIFEST)
    used: set[Path] = set()

    try:
        for n, pk in enumerate(pks, 1):
            if cancel and cancel.is_set():
                raise Cancelled("Exportação cancelada.")
            asset = lib.assets[pk]
            if progress:
                progress(n - 1, len(pks), asset.name)
            if not asset.available:
                res.skipped_icloud += 1
                continue
            when = asset.date
            try:
                for src in (asset.rel, *asset.companions):
                    _export_file(backup, src, asset, when, targets[pk], out, rename, hardlink, used, manifest, res)
                res.exported += 1
            except Cancelled:
                raise
            except Exception as e:                      # um ficheiro mau não pára o resto
                res.errors.append(f"{asset.name}: {e}")
    finally:
        _write_manifest(out / MANIFEST, manifest)
    if progress:
        progress(len(pks), len(pks), "")
    return res


def _export_file(backup, src, asset, when, folders, out, rename, hardlink, used, manifest, res):
    name = Path(src).name
    if rename and when:
        name = when.astimezone().strftime("%Y-%m-%d_%H-%M-%S_") + name
    first, digest = None, ""
    for folder in folders:
        base = out / folder / name
        base.parent.mkdir(parents=True, exist_ok=True)
        if base.exists() and base not in used:          # já exportado numa corrida anterior
            used.add(base)
            dest = base
            res.already_there += 1
            if first is None:
                first, digest = dest, sha256(dest)
        else:
            dest = _unique(base, used)
            if first is None:
                part = dest.with_name(dest.name + ".part")   # nunca fica um ficheiro a meio com o nome final
                try:
                    backup.extract(src, part)
                    os.replace(part, dest)
                finally:
                    part.unlink(missing_ok=True)
                first, digest = dest, sha256(dest)
            elif hardlink and _try_link(first, dest):
                pass
            else:
                shutil.copyfile(first, dest)
        if when:
            ts = when.timestamp()
            os.utime(dest, (ts, ts))
        res.copies += 1
        manifest[(folder.as_posix(), dest.name)] = [
            folder.as_posix(), dest.name, src, when.isoformat() if when else "", digest]


def _write_manifest(path: Path, manifest: dict) -> None:
    tmp = path.with_suffix(".csv.tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(HEADER)
        w.writerows(manifest[k] for k in sorted(manifest))
    os.replace(tmp, path)
