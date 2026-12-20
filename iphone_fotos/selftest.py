"""`--self-test`: confirma que tudo o que o executável precisa está embalado. Sai com 0 se estiver tudo bem."""
from __future__ import annotations

import importlib
import io
import sys
from pathlib import Path

MODULES = ["iphone_fotos.models", "iphone_fotos.backup", "iphone_fotos.library", "iphone_fotos.exporter",
           "iphone_fotos.thumbs", "iphone_fotos.results", "iphone_fotos.device", "iphone_fotos.quick",
           "iphone_fotos.gui.main_window", "iphone_fotos.gui.mapcore", "iphone_fotos.gui.map_view",
           "pymobiledevice3.lockdown", "pymobiledevice3.usbmux", "pymobiledevice3.services.afc",
           "pymobiledevice3.services.mobilebackup2", "iphone_backup_decrypt", "PIL", "pillow_heif"]


def _resource(name: str) -> Path:
    from .paths import resource_path
    return resource_path(name)


def run_self_test() -> int:
    ok = True

    def check(label, fn):
        nonlocal ok
        try:
            fn()
            print(f"OK    {label}")
        except Exception as e:                      # noqa: BLE001
            ok = False
            print(f"ERRO  {label}: {type(e).__name__}: {e}")

    for m in MODULES:
        check(f"import {m}", lambda m=m: importlib.import_module(m))

    def heic():
        import pillow_heif
        from PIL import Image
        pillow_heif.register_heif_opener()
        with Image.open(_resource("selftest.heic")) as im:
            im.load()
            assert im.size == (64, 48), im.size
    check("descodificar HEIC", heic)

    def jpeg():
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGB", (8, 8)).save(buf, "JPEG")
    check("gravar JPEG", jpeg)

    def pmd_resources():
        import pymobiledevice3
        assert (Path(pymobiledevice3.__file__).parent / "resources").exists(), "pasta resources em falta"
    check("recursos do pymobiledevice3", pmd_resources)
    def basemap():
        from .gui.mapcore import basemap as load
        bm = load()
        assert len(bm.cities) > 5000 and len(bm.countries) > 200, "mapa de base incompleto"
        bm.load_hi()
        assert bm.hi and len(bm.hi) > 200, "costa a 10m em falta"
        assert bm.country_at(-9.14, 38.72) == "Portugal"
    check("mapa de base offline (50m e 10m)", basemap)

    def icon():
        assert _resource("icon.png").exists(), "ícone em falta"
    check("ícone da aplicação", icon)

    def fonts():
        from PyQt5.QtGui import QFontDatabase, QGuiApplication
        app = QGuiApplication.instance() or QGuiApplication([])      # tem de ficar referenciada até ao fim
        from .gui.mapcore import ensure_fonts
        family = ensure_fonts()
        assert family in QFontDatabase().families(), "tipo de letra Lato não carregou"
        del app
    check("tipo de letra incluído", fonts)
    print("TUDO OK" if ok else "FALHOU")
    return 0 if ok else 1
