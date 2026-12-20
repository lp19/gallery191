# PyInstaller: pyinstaller packaging/iphone_fotos.spec
import os

from PyInstaller.utils.hooks import collect_all, copy_metadata

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
datas, binaries, hidden = [], [], ["iphone_fotos.gui.main_window", "iphone_fotos.selftest"]
# O pymobiledevice3 importa módulos de forma preguiçosa e traz ficheiros de recursos: a análise normal não os vê.
for pkg in ("pymobiledevice3", "pillow_heif", "iphone_backup_decrypt"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hidden += h
# Algumas dependências do pymobiledevice3 (ex.: pyimg4) leem a sua própria versão com importlib.metadata.
datas += copy_metadata("pymobiledevice3", recursive=True)
datas += [(os.path.join(ROOT, "iphone_fotos", "resources"), os.path.join("iphone_fotos", "resources"))]

a = Analysis([os.path.join(ROOT, "packaging", "entry.py")], pathex=[ROOT], binaries=binaries, datas=datas,
             hiddenimports=hidden, excludes=["tkinter"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="gallery191", console=False,
          icon=os.path.join(SPECPATH, "gallery191.ico"))
coll = COLLECT(exe, a.binaries, a.datas, name="gallery191")
