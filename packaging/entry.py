"""Ponto de entrada do executável (PyInstaller)."""
import multiprocessing

from iphone_fotos.paths import fix_frozen_streams

if __name__ == "__main__":
    multiprocessing.freeze_support()
    fix_frozen_streams()
    from iphone_fotos.cli import main
    raise SystemExit(main())
