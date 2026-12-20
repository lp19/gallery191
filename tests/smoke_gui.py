"""Teste de fumo da GUI (sem ecrã): abre o backup, marca um álbum, exporta, grava capturas."""
import os
import sys
import tempfile
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
tmp = Path(tempfile.mkdtemp())
os.environ["XDG_CONFIG_HOME"] = str(tmp / "cfg")
os.environ["XDG_CACHE_HOME"] = str(tmp / "cache")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import make_fixture
import time
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication, QMessageBox

from iphone_fotos.gui import main_window as mw
from iphone_fotos.gui import theme
from iphone_fotos.gui import mapcore

bpath = make_fixture.make(tmp / "bk")
app = QApplication([])
app.setStyle("Fusion")
app.setStyleSheet(theme.build_style())
QMessageBox.exec_ = lambda self: None            # sem diálogos bloqueantes
win = mw.MainWindow(str(bpath))
win.show()


def wait(cond, what, ms=8000):
    import time
    end = time.time() + ms / 1000
    while time.time() < end:
        app.processEvents()
        if cond():
            return
        time.sleep(0.02)
    raise SystemExit(f"timeout: {what}")


wait(lambda: win.lib is not None, "carregar backup")
wait(lambda: not win.busy, "fim da tarefa")
assert win.stack.currentIndex() == 1
print("info:", win.info.text())
lib = win.lib
ferias = lib.find_album("Férias")[0]
item = win.tree.items[ferias]
win.tree.setCurrentItem(item)
app.processEvents()
assert len(win.model.pks) == 2, win.model.pks
item.setCheckState(0, Qt.Checked)                 # como se o utilizador clicasse na caixa
app.processEvents()
print("resumo:", win.summary.text())
assert len(win.selection.pairs) == 2
assert win.tree.items[lib.find_album("Viagens")[0]].checkState(0) == Qt.Checked
assert win.tree.items[None].checkState(0) == Qt.PartiallyChecked
assert win.btn_export.isEnabled()
# marca uma foto na grelha (Todas as fotos) e depois desmarca-a
win.tree.setCurrentItem(win.tree.items[None])
app.processEvents()
win.model.set_checked([4], True)
assert (4, "__sem_album__") in win.selection.pairs
win.model.set_checked([4], False)
assert (4, "__sem_album__") not in win.selection.pairs
for _ in range(60):                               # deixa as miniaturas chegarem
    app.processEvents(); time.sleep(0.02)
win.grab().save(str(tmp / "shot_browser.png"))
out = tmp / "saida"
# --- mapa
assert win.btn_map.isEnabled(), "o mapa devia estar ativo (há fotos com localização)"
win._open_map()
win.map_style.setCurrentText("Noite")
assert win.map.preset is mapcore.PRESETS["Noite"] and win.settings.value("map_style") == "Noite"
win.map.grab()
win.map_style.setCurrentText("Papel")
assert win.map.preset is mapcore.PRESETS["Papel"]
assert win.stack.currentIndex() == 3
print("mapa:", win.map_info.text())
assert len(win.map.photos) == 4                                  # IMG_0004 não tem localização; a 5 está no lixo
win.map.resize(800, 600)
win.map.fit()
win.map._ensure_clusters()
big = max(win.map._clusters, key=lambda c: c.n)
assert win.map.visited == {'Portugal', 'Japão'}, win.map.visited
win.map.clusterClicked.emit(list(big.pks))                       # como se clicasse no grupo
assert len(win.map_model.pks) == big.n
win.map_model.set_checked(win.map_model.pks, True)
assert {pk for pk, _ in win.selection.pairs} >= set(p for p in big.pks if win.lib.assets[p].available)
assert win.map._clusters_key is not None
for _ in range(30):
    app.processEvents(); time.sleep(0.02)
win.grab().save(str(tmp / "shot_map.png"))
win.map_model.set_checked(win.map_model.pks, False)
win.map.zoom_by(3)
win.selection.clear()
win.map_model.set_checked([1, 2], True)
win.stack.setCurrentIndex(1)
win.selection.clear()
win.tree.items[ferias].setCheckState(0, Qt.Checked)
app.processEvents()
win.dest.setText(str(out))
win._export()
wait(lambda: not win.busy, "exportar")
files = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
print(files)
assert len(files) == 3 and all(f.startswith("Viagens/Férias/") or f == "manifesto.csv" for f in files)
wait(lambda: win.stack.currentIndex() == 2 and not win.busy, "página de resultados")
assert win.bottom.isHidden()
print("resultados:", win.res_summary.text())
assert win.res_lib is not None and [win.res_lib.albums[k].path.as_posix() for k in win.res_lib.roots] == ["Viagens"]
win.res_tree.setCurrentItem(win.res_tree.items[win.res_lib.find_album("Férias")[0]])
app.processEvents()
assert len(win.res_model.pks) == 2 and win.res_model.selectable is False
import time
for _ in range(40):
    app.processEvents(); time.sleep(0.02)
win.grab().save(str(tmp / "shot_results.png"))
win._leave_results(True)
assert win.stack.currentIndex() == 1 and not win.bottom.isHidden() and not win.selection.pairs
win.close()
print("GUI OK", tmp / "shot_browser.png")
