"""GUI em duas fases: vista rápida (USB simulado) -> troca para o backup mantendo a seleção."""
import datetime as dt
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
tmp = Path(tempfile.mkdtemp())
os.environ["XDG_CONFIG_HOME"] = str(tmp / "cfg")
os.environ["XDG_CACHE_HOME"] = str(tmp / "cache")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import make_fixture
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication, QMessageBox

from iphone_fotos import quick
from iphone_fotos.gui import main_window as mw
from iphone_fotos.gui import theme

# --- USB simulado: mesmos nomes que o fixture do backup (IMG_0001..IMG_0004)
dcim = tmp / "mnt" / "DCIM" / "100APPLE"
dcim.mkdir(parents=True)
base = dt.datetime(2001, 1, 1, tzinfo=dt.timezone.utc).timestamp() + 644666400
for i, off in ((1, 0), (2, 3600), (3, 7200), (4, 86400)):
    f = dcim / f"IMG_000{i}.{'HEIC' if i == 2 else 'JPG'}"
    f.write_bytes(b"HEICFAKE" * 50 if i == 2 else make_fixture.jpeg((i * 50, 90, 150)))
    os.utime(f, (base + off, base + off))
(dcim / "IMG_0003.MOV").write_bytes(b"m" * 100)
bpath = make_fixture.make(tmp / "bk")
release = threading.Event()

from fake_afc import LocalAfc
from iphone_fotos.device import AsyncLoop
quick.AfcSource.connect = classmethod(lambda cls, log, cancel=None: cls(LocalAfc(tmp / "mnt"), AsyncLoop(), "UDID"))


def slow_backup(root, log, cancel, progress=None):
    log("backup simulado…")
    if progress:
        progress(40, 100, "")
    release.wait(20)
    return bpath


mw.make_backup = slow_backup

app = QApplication([])
app.setStyle("Fusion")
app.setStyleSheet(theme.build_style())
QMessageBox.exec_ = lambda self: None
QMessageBox.warning = staticmethod(lambda *a, **k: print("WARN", a[1:]))
win = mw.MainWindow()
win.show()


def wait(cond, what, ms=10000):
    end = time.time() + ms / 1000
    while time.time() < end:
        app.processEvents()
        if cond():
            return
        time.sleep(0.02)
    raise SystemExit(f"timeout: {what}")


win._connect_device()
wait(lambda: win.lib is not None and not win.busy, "vista rápida")
assert win.lib.quick and win.stack.currentIndex() == 1
assert win.bg_task is not None and win.bg_label.isVisible(), "backup deve correr em segundo plano"
print("fase 1:", win.info.text(), "|", [win.lib.albums[k].path.as_posix() for k in win.lib.roots])
assert len(win.lib.assets) == 4
# marca o mês de junho (2021) ainda em vista rápida e exporta logo daqui
jun = "m2021-06"
win.tree.items[jun].setCheckState(0, Qt.Checked)
app.processEvents()
assert len(win.selection.pairs) == 4, win.selection.pairs       # as 4 fotos são de junho de 2021
for _ in range(40):
    app.processEvents(); time.sleep(0.02)
win.grab().save(str(tmp / "shot_quick.png"))
# o backup termina: a vista troca para álbuns e a seleção mantém-se
release.set()
wait(lambda: win.lib is not None and not win.lib.quick, "troca para o backup", 15000)
wait(lambda: win.bg_task is None, "fim do segundo plano")
print("fase 2:", win.info.text(), "|", win.summary.text())
assert win.bg_label.isHidden() and win.btn_albums.isHidden()
assert {win.lib.assets[pk].name for pk, _ in win.selection.pairs} == {"IMG_0001.JPG", "IMG_0002.HEIC", "IMG_0003.JPG", "IMG_0004.JPG"}
assert len(win.selection.pairs) == 5, win.selection.pairs       # IMG_0002 está em 2 álbuns
assert win.tree.items[None].checkState(0) == Qt.Checked   # tudo o que é exportável está marcado (o iCloud não conta)
for _ in range(40):
    app.processEvents(); time.sleep(0.02)
win.grab().save(str(tmp / "shot_albums.png"))
out = tmp / "saida"
win.dest.setText(str(out))
win._export()
wait(lambda: not win.busy, "exportar")
files = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
print(files)
assert any(f.startswith("Viagens/Férias/") for f in files) and any(f.startswith("Sem Album/") for f in files)
wait(lambda: win.stack.currentIndex() == 2 and not win.busy, "página de resultados")
assert win.res_lib.stats()[0] == 4
win.close()
print("GUI 2 FASES OK", tmp)
