"""Pastas da aplicação, no sítio certo de cada sistema."""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP = "gallery191"


def data_dir() -> Path:
    """Registos e dados da aplicação."""
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    d = base / APP
    d.mkdir(parents=True, exist_ok=True)
    return d


def cache_dir() -> Path:
    if sys.platform == "win32":
        d = data_dir() / "cache"
    elif sys.platform == "darwin":
        d = Path.home() / "Library" / "Caches" / APP
    else:
        d = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / APP
    d.mkdir(parents=True, exist_ok=True)
    return d


def fix_frozen_streams() -> None:
    """Num .exe sem consola, sys.stdout/stderr são None e qualquer print ou barra de progresso rebenta."""
    if sys.stdout is None or sys.stderr is None:
        log = open(data_dir() / "gallery191.log", "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = log
        if sys.stderr is None:
            sys.stderr = log


def resource_path(name: str) -> Path:
    """Ficheiro de iphone_fotos/resources, tanto a correr do código como dentro do executável."""
    here = Path(__file__).resolve().parent / "resources" / name
    if here.exists():
        return here
    frozen = Path(getattr(sys, "_MEIPASS", ".")) / "iphone_fotos" / "resources" / name
    if frozen.exists():
        return frozen
    raise FileNotFoundError(name)
