"""Janela principal: escolher a origem, ver o que existe e escolher o que exportar."""
import shutil
import sys
from pathlib import Path

from PyQt5.QtCore import QSettings, Qt, QTimer, QUrl
from PyQt5.QtGui import QColor, QDesktopServices, QIcon, QPalette
from PyQt5.QtWidgets import (QApplication, QCheckBox, QComboBox, QFileDialog, QFrame, QHBoxLayout, QInputDialog, QLabel,
                             QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QSlider,
                             QSplitter, QStackedWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import __version__
from ..paths import resource_path
from ..backup import describe, latest_backup, open_backup
from ..device import DEFAULT_BACKUP_ROOT, make_backup
from ..exporter import export
from ..library import scan
from ..errors import FotosError
from ..models import human_size
from ..exporter import MANIFEST
from ..quick import AfcSource, scan_usb
from ..results import scan_export
from ..thumbs import Thumbnails
from . import theme
from .grid import PK_ROLE, AssetModel, AssetView, SelectionState
from . import mapcore
from .map_view import MapView
from .poster_dialog import PosterDialog
from .tasks import Task

KEY_ROLE = Qt.UserRole + 1


def _frame(name="bar", edge=None):
    f = QFrame()
    f.setObjectName(name)
    if edge:
        f.setProperty("edge", edge)
    return f


def _label(text="", name=None, wrap=False):
    lb = QLabel(text)
    if name:
        lb.setObjectName(name)
    lb.setWordWrap(wrap)
    return lb


def _fmt_date(d):
    return d.strftime("%d/%m/%Y %H:%M") if d else ""


# ------------------------------------------------------------------ árvore
class AlbumTree(QTreeWidget):
    """Álbuns (e pastas de álbuns) com caixa de marcação de três estados."""

    def __init__(self):
        super().__init__()
        self.setHeaderHidden(True)
        self.setColumnCount(2)
        self.setIndentation(16)
        self.setAnimated(True)
        self.setExpandsOnDoubleClick(True)
        self.header().setStretchLastSection(False)
        self.header().setSectionResizeMode(0, self.header().Stretch)
        self.header().setSectionResizeMode(1, self.header().ResizeToContents)
        self.items = {}
        self.pairs = {}
        self.lib = None
        self.checkable = True
        self._silent = False

    def populate(self, lib, checkable=True):
        self.lib = lib
        self.checkable = checkable
        self._silent = True
        self.clear()
        self.items.clear()
        self.pairs = {None: lib.pairs_for_all()}
        self._add(None, f"Todas as fotos", len(lib.assets), self.invisibleRootItem())
        for key in lib.roots:
            self._add_album(key, self.invisibleRootItem())
        self._silent = False
        self.setCurrentItem(self.items[None])

    def _add(self, key, title, count, parent, folder=False):
        item = QTreeWidgetItem(parent, [title, str(count)])
        item.setData(0, KEY_ROLE, key)
        item.setForeground(1, QColor(theme.MUTED))
        item.setTextAlignment(1, Qt.AlignRight | Qt.AlignVCenter)
        if self.checkable and self.pairs.get(key):
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(0, Qt.Unchecked)
        self.items[key] = item
        return item

    def _add_album(self, key, parent):
        a = self.lib.albums[key]
        self.pairs[key] = self.lib.pairs_for_album(key)
        n = len(self.lib.assets_in(key))
        item = self._add(key, ("📁 " if a.is_folder else "") + a.title, n, parent, a.is_folder)
        gone = sum(1 for pk in self.lib.assets_in(key) if not self.lib.assets[pk].available)
        if gone:
            item.setToolTip(0, f"{gone} itens só existem no iCloud e não podem ser exportados.")
        for c in a.children:
            self._add_album(c, item)
        if a.is_folder:
            item.setExpanded(True)

    def refresh_states(self, selected: set):
        self._silent = True
        for key, item in self.items.items():
            pairs = self.pairs.get(key)
            if not pairs:
                continue
            n = sum(1 for p in pairs if p in selected)
            item.setCheckState(0, Qt.Unchecked if n == 0 else Qt.Checked if n == len(pairs) else Qt.PartiallyChecked)
        self._silent = False

    def is_silent(self):
        return self._silent


# --------------------------------------------------------------- janela
def app_icon() -> QIcon:
    return QIcon(str(resource_path("icon.png")))


class MainWindow(QMainWindow):
    def __init__(self, backup_path=None):
        super().__init__()
        self.setWindowTitle("gallery191")
        self.setWindowIcon(app_icon())
        self.resize(1180, 760)
        self.settings = QSettings("iphone-fotos", "iphone-fotos")
        self.backup = self.lib = self.thumbs = self.task = self.bg_task = None
        self._pending = None                      # biblioteca do backup à espera que acabe a exportação
        self.res_src = self.res_lib = self._res = None
        self._map_photos = []
        self.busy = False
        self.status_text = ""
        self.selection = SelectionState()
        self.model = AssetModel(self.selection, self)
        self.map_model = AssetModel(self.selection, self)
        self._build()
        self.selection.changed.connect(self._on_selection)
        self._update_summary()
        if backup_path:
            QTimer.singleShot(0, lambda: self._open_path(Path(backup_path)))

    # ------------------------------------------------------------ interface
    def _build(self):
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        col = QVBoxLayout(root)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)

        # barra de topo
        top = _frame(edge="top")
        row = QHBoxLayout(top)
        row.setContentsMargins(18, 12, 18, 12)
        row.addWidget(_label("gallery191", "title"))
        self.info = _label("", "muted")
        row.addSpacing(14)
        row.addWidget(self.info, 1)
        self.bg_label = _label("", "muted")
        self.bg_bar = QProgressBar()
        self.bg_bar.setRange(0, 0)
        self.bg_bar.setFixedWidth(90)
        self.btn_bg_cancel = QPushButton("Cancelar")
        self.btn_bg_cancel.setObjectName("flat")
        self.btn_bg_cancel.clicked.connect(self._cancel_bg)
        self.btn_albums = QPushButton("Carregar álbuns")
        self.btn_albums.setToolTip("Faz o backup do iPhone para ler os álbuns (as fotos continuam visíveis entretanto).")
        self.btn_albums.clicked.connect(self._start_albums)
        for w in (self.bg_label, self.bg_bar, self.btn_bg_cancel, self.btn_albums):
            row.addWidget(w)
            w.hide()
        self.btn_map = QPushButton("Mapa")
        self.btn_map.clicked.connect(self._open_map)
        self.btn_map.hide()
        row.addWidget(self.btn_map)
        self.btn_results = QPushButton("Ver exportadas")
        self.btn_results.setToolTip("Vê, por álbuns, o que já está na pasta de destino.")
        self.btn_results.clicked.connect(lambda: self._show_results())
        self.btn_results.hide()
        row.addWidget(self.btn_results)
        self.btn_open = QPushButton("Abrir backup…")
        self.btn_open.clicked.connect(self._choose_backup)
        self.btn_connect = QPushButton("Ligar ao iPhone")
        self.btn_connect.setObjectName("primary")
        self.btn_connect.clicked.connect(self._connect_device)
        row.addWidget(self.btn_open)
        row.addWidget(self.btn_connect)
        col.addWidget(top)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_welcome())
        self.stack.addWidget(self._build_browser())
        self.stack.addWidget(self._build_results())
        self.stack.addWidget(self._build_map_page())
        self._set_caption()
        col.addWidget(self.stack, 1)

        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setMaximumHeight(170)
        self.log_box.setMaximumBlockCount(5000)
        self.log_box.hide()
        col.addWidget(self.log_box)

        self.bottom = self._build_bottom()
        col.addWidget(self.bottom)
        self._restore()

    def _build_welcome(self):
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.addStretch(1)
        card = _frame("card")
        card.setMaximumWidth(620)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(34, 30, 34, 30)
        lay.setSpacing(12)
        logo = QLabel()
        logo.setPixmap(app_icon().pixmap(84, 84))
        logo.setAlignment(Qt.AlignCenter)
        lay.addWidget(logo)
        name = _label("gallery191", "h1", True)
        name.setStyleSheet("font-size: 30px; font-weight: 700; letter-spacing: 1px;")
        name.setAlignment(Qt.AlignCenter)
        lay.addWidget(name)
        tag = _label("As tuas fotos, por álbuns e pelo mundo.", "muted", True)
        tag.setAlignment(Qt.AlignCenter)
        lay.addWidget(tag)
        lay.addSpacing(10)
        lay.addWidget(_label("Vê o que tens no iPhone antes de copiar", "h1", True))
        lay.addWidget(_label(
            "Escolhe fotos soltas, álbuns inteiros ou tudo. Os álbuns são recriados como pastas e cada "
            "ficheiro mantém a data em que foi tirado.", "muted", True))
        lay.addSpacing(6)
        for n, t in (("1", "Liga o iPhone por cabo, desbloqueia-o e aceita “Confiar neste computador”."),
                     ("2", "Cria-se um backup local (a primeira vez demora; depois só copia o que mudou). "
                           "Nada vai para a tua pasta final nesta fase."),
                     ("3", "Navega pelos álbuns, marca o que queres e exporta.")):
            r = QHBoxLayout()
            num = _label(n, "muted")
            num.setFixedWidth(18)
            r.addWidget(num, 0, Qt.AlignTop)
            r.addWidget(_label(t, None, True), 1)
            lay.addLayout(r)
        lay.addSpacing(8)
        self.btn_last = QPushButton()
        self.btn_last.clicked.connect(lambda: self._open_path(self._last))
        lay.addWidget(self.btn_last)
        self._last = latest_backup(DEFAULT_BACKUP_ROOT)
        if self._last:
            d = describe(self._last)
            self.btn_last.setText(f"Abrir o último backup: {d['name']}" + (f" · {_fmt_date(d['date'])}" if d["date"] else ""))
        else:
            self.btn_last.hide()
        wrap = QHBoxLayout()
        wrap.addStretch(1)
        wrap.addWidget(card)
        wrap.addStretch(1)
        outer.addLayout(wrap)
        outer.addStretch(2)
        return page

    def _build_browser(self):
        split = QSplitter()
        split.setChildrenCollapsible(False)
        self.splitter = split

        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(0)
        self.tree = AlbumTree()
        self.tree.currentItemChanged.connect(self._on_tree_current)
        self.tree.itemChanged.connect(self._on_tree_checked)
        ll.addWidget(self.tree, 1)
        cap = self.caption = _label("", "caption", True)
        cap.setContentsMargins(14, 8, 14, 10)
        ll.addWidget(cap)
        left.setMinimumWidth(250)
        left.setMaximumWidth(460)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        head = QHBoxLayout()
        head.setContentsMargins(16, 10, 12, 8)
        self.view_title = _label("", "title")
        self.view_count = _label("", "muted")
        head.addWidget(self.view_title)
        head.addSpacing(10)
        head.addWidget(self.view_count)
        head.addStretch(1)
        self.btn_all = QPushButton("Marcar todas")
        self.btn_all.setObjectName("flat")
        self.btn_all.clicked.connect(lambda: self.model.set_checked(self.model.pks, True))
        self.btn_none = QPushButton("Desmarcar")
        self.btn_none.setObjectName("flat")
        self.btn_none.clicked.connect(lambda: self.model.set_checked(self.model.pks, False))
        self.zoom = QSlider(Qt.Horizontal)
        self.zoom.setRange(100, 260)
        self.zoom.setValue(int(self.settings.value("zoom", 150)))
        self.zoom.setFixedWidth(110)
        self.zoom.setToolTip("Tamanho das miniaturas (Ctrl + roda do rato)")
        head.addWidget(self.btn_all)
        head.addWidget(self.btn_none)
        head.addSpacing(12)
        head.addWidget(self.zoom)
        rl.addLayout(head)
        self.view = AssetView(self.model)
        self.view.set_cell(self.zoom.value())
        self.zoom.valueChanged.connect(self.view.set_cell)
        self.view.zoomed.connect(lambda dy: self.zoom.setValue(self.zoom.value() + (12 if dy > 0 else -12)))
        rl.addWidget(self.view, 1)
        self.empty_hint = _label("", "muted")
        self.empty_hint.setAlignment(Qt.AlignCenter)

        split.addWidget(left)
        split.addWidget(right)
        split.setStretchFactor(1, 1)
        split.setSizes([300, 880])
        return split

    def _build_results(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = _frame("bar", "top")
        h = QVBoxLayout(head)
        h.setContentsMargins(18, 14, 18, 12)
        h.setSpacing(4)
        r = QHBoxLayout()
        self.res_title = _label("Exportação concluída", "title")
        r.addWidget(self.res_title)
        r.addStretch(1)
        self.btn_res_folder = QPushButton("Abrir pasta")
        self.btn_res_folder.clicked.connect(self._open_out_folder)
        self.btn_res_back = QPushButton("Voltar à seleção")
        self.btn_res_back.clicked.connect(lambda: self._leave_results(False))
        self.btn_res_more = QPushButton("Exportar mais")
        self.btn_res_more.setObjectName("primary")
        self.btn_res_more.clicked.connect(lambda: self._leave_results(True))
        for b in (self.btn_res_folder, self.btn_res_back, self.btn_res_more):
            r.addWidget(b)
        h.addLayout(r)
        r2 = QHBoxLayout()
        self.res_summary = _label("", "muted", True)
        r2.addWidget(self.res_summary, 1)
        self.btn_res_errors = QPushButton()
        self.btn_res_errors.setObjectName("flat")
        self.btn_res_errors.clicked.connect(self._show_errors)
        self.btn_res_errors.hide()
        r2.addWidget(self.btn_res_errors)
        h.addLayout(r2)
        lay.addWidget(head)

        split = QSplitter()
        split.setChildrenCollapsible(False)
        self.res_tree = AlbumTree()
        self.res_tree.currentItemChanged.connect(self._on_res_tree_current)
        self.res_tree.setMinimumWidth(250)
        self.res_tree.setMaximumWidth(460)
        self.res_selection = SelectionState()
        self.res_model = AssetModel(self.res_selection, self, selectable=False)
        self.res_view = AssetView(self.res_model)
        self.res_view.set_cell(self.zoom.value())
        self.zoom.valueChanged.connect(self.res_view.set_cell)
        self.res_view.zoomed.connect(lambda dy: self.zoom.setValue(self.zoom.value() + (12 if dy > 0 else -12)))
        self.res_view.doubleClicked.connect(self._open_result_photo)
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        rh = QHBoxLayout()
        rh.setContentsMargins(16, 10, 12, 8)
        self.res_view_title = _label("", "title")
        self.res_view_count = _label("", "muted")
        rh.addWidget(self.res_view_title)
        rh.addSpacing(10)
        rh.addWidget(self.res_view_count)
        rh.addStretch(1)
        rh.addWidget(_label("Duplo clique para abrir", "caption"))
        rl.addLayout(rh)
        rl.addWidget(self.res_view, 1)
        split.addWidget(self.res_tree)
        split.addWidget(right)
        split.setStretchFactor(1, 1)
        split.setSizes([300, 880])
        lay.addWidget(split, 1)
        return page

    def _on_map_style(self, name):
        self.map.set_preset(name)
        self.settings.setValue("map_style", name)

    def _build_map_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = _frame("bar", "top")
        h = QHBoxLayout(head)
        h.setContentsMargins(18, 12, 18, 12)
        h.addWidget(_label("Mapa de fotos", "title"))
        self.map_info = _label("", "muted")
        h.addSpacing(12)
        h.addWidget(self.map_info, 1)
        self.map_style = QComboBox()
        self.map_style.addItems(list(mapcore.PRESETS))
        self.map_style.setToolTip("Estilo do mapa")
        saved = str(self.settings.value("map_style", mapcore.DEFAULT_PRESET))
        self.map_style.setCurrentText(saved if saved in mapcore.PRESETS else mapcore.DEFAULT_PRESET)
        h.addWidget(_label("Estilo", "muted"))
        h.addWidget(self.map_style)
        btn_poster = QPushButton("Imagem do mapa…")
        btn_poster.setToolTip("Gera um JPEG/PNG para fundo de ecrã ou para imprimir.")
        btn_poster.clicked.connect(self._open_poster)
        btn_back = QPushButton("Voltar às fotos")
        btn_back.clicked.connect(lambda: self.stack.setCurrentIndex(1))
        h.addWidget(btn_poster)
        h.addWidget(btn_back)
        lay.addWidget(head)

        split = QSplitter()
        split.setChildrenCollapsible(False)
        self.map = MapView()
        self.map.set_preset(self.map_style.currentText())
        self.map_style.currentTextChanged.connect(self._on_map_style)
        self.map.clusterClicked.connect(self._on_map_cluster)
        self.map.thumb_fn = self.map_model.pixmap
        self.map_model.thumbLoaded.connect(lambda _pk: self.map.update())
        split.addWidget(self.map)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        rh = QHBoxLayout()
        rh.setContentsMargins(14, 10, 12, 8)
        self.map_title = _label("Clica num grupo no mapa", "muted")
        rh.addWidget(self.map_title, 1)
        b_all = QPushButton("Marcar")
        b_all.setObjectName("flat")
        b_all.clicked.connect(lambda: self.map_model.set_checked(self.map_model.pks, True))
        b_none = QPushButton("Desmarcar")
        b_none.setObjectName("flat")
        b_none.clicked.connect(lambda: self.map_model.set_checked(self.map_model.pks, False))
        rh.addWidget(b_all)
        rh.addWidget(b_none)
        rl.addLayout(rh)
        self.map_grid = AssetView(self.map_model)
        self.map_grid.set_cell(120)
        rl.addWidget(self.map_grid, 1)
        b_visible = QPushButton("Marcar tudo o que está à vista no mapa")
        b_visible.setToolTip("Seleciona as fotos dos grupos visíveis; exporta-as depois com o botão em baixo.")
        b_visible.clicked.connect(self._mark_visible_on_map)
        b_visible.setContentsMargins(0, 0, 0, 0)
        wrap = QHBoxLayout()
        wrap.setContentsMargins(12, 8, 12, 10)
        wrap.addWidget(b_visible)
        rl.addLayout(wrap)
        right.setMinimumWidth(300)
        right.setMaximumWidth(520)
        split.addWidget(right)
        split.setStretchFactor(0, 1)
        split.setSizes([900, 380])
        lay.addWidget(split, 1)
        return page

    def _build_bottom(self):
        bar = _frame(edge="bottom")
        lay = QVBoxLayout(bar)
        lay.setContentsMargins(18, 12, 18, 12)
        lay.setSpacing(10)

        r1 = QHBoxLayout()
        r1.addWidget(_label("Guardar em", "muted"))
        self.dest = QLineEdit(self.settings.value("dest", str(Path.home() / "Fotos_iPhone")))
        self.dest.textChanged.connect(self._update_summary)
        self.dest.textChanged.connect(self._check_results_button)
        r1.addWidget(self.dest, 1)
        b = QPushButton("Escolher…")
        b.clicked.connect(self._choose_dest)
        r1.addWidget(b)
        r1.addSpacing(12)
        self.chk_rename = QCheckBox("Data no nome do ficheiro")
        self.chk_rename.setChecked(self.settings.value("rename", "true") == "true")
        self.chk_rename.setToolTip("Ex.: 2021-06-06_10-00-00_IMG_0001.JPG")
        self.chk_hard = QCheckBox("Hardlinks nas fotos em vários álbuns")
        self.chk_hard.setChecked(self.settings.value("hard", "false") == "true")
        self.chk_hard.setToolTip("Poupa espaço: a mesma foto em vários álbuns ocupa o espaço de uma só.")
        r1.addWidget(self.chk_rename)
        r1.addWidget(self.chk_hard)
        lay.addLayout(r1)

        r2 = QHBoxLayout()
        self.summary = _label("")
        r2.addWidget(self.summary, 1)
        self.bar = QProgressBar()
        self.bar.setFixedWidth(260)
        self.bar.hide()
        r2.addWidget(self.bar)
        self.btn_log = QPushButton("Registo")
        self.btn_log.setObjectName("flat")
        self.btn_log.setCheckable(True)
        self.btn_log.toggled.connect(self.log_box.setVisible)
        r2.addWidget(self.btn_log)
        self.btn_clear = QPushButton("Limpar seleção")
        self.btn_clear.clicked.connect(self.selection.clear)
        r2.addWidget(self.btn_clear)
        self.btn_cancel = QPushButton("Cancelar")
        self.btn_cancel.clicked.connect(self._cancel)
        self.btn_cancel.hide()
        r2.addWidget(self.btn_cancel)
        self.btn_export = QPushButton("Exportar seleção")
        self.btn_export.setObjectName("primary")
        self.btn_export.clicked.connect(self._export)
        r2.addWidget(self.btn_export)
        lay.addLayout(r2)
        return bar

    def _set_caption(self):
        if self.lib and self.lib.quick:
            t = ("Vista rápida: as fotos estão organizadas por data. Os álbuns do iPhone aparecem "
                 "aqui quando o backup terminar; a seleção mantém-se.")
        else:
            t = ("Marcar um álbum copia as suas fotos para a pasta desse álbum. "
                 "Uma foto marcada em “Todas as fotos” vai para todos os álbuns a que pertence.")
        self.caption.setText(t)

    # ----------------------------------------------------------- estado
    def _restore(self):
        g = self.settings.value("geometry")
        if g:
            self.restoreGeometry(g)

    def closeEvent(self, e):
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("dest", self.dest.text())
        self.settings.setValue("rename", self.chk_rename.isChecked())
        self.settings.setValue("hard", self.chk_hard.isChecked())
        self.settings.setValue("zoom", self.zoom.value())
        for t in (self.task, self.bg_task):
            if t and t.isRunning():
                t.cancel()
                t.wait(8000)
        self.model.wait_idle()
        self.res_model.wait_idle()
        self.map_model.wait_idle()
        if self.res_src:
            self.res_src.close()
        if self.backup:
            self.backup.close()
        super().closeEvent(e)

    def _set_busy(self, busy, text=""):
        self.busy = busy
        self.status_text = text
        self.btn_connect.setEnabled(not busy)
        self.btn_open.setEnabled(not busy)
        self.btn_last.setEnabled(not busy)
        self.btn_cancel.setVisible(busy)
        self.bar.setVisible(busy)
        if busy:
            self.bar.setRange(0, 0)
        elif self._pending:
            result, self._pending = self._pending, None
            self._swap_to_backup(result)
        self._update_summary()

    def _update_summary(self, *_):
        if self.busy:
            self.summary.setText(self.status_text)
        elif not self.lib:
            self.summary.setText("Liga o iPhone ou abre um backup para começar.")
        else:
            n, copies, size = self.lib.summary(self.selection.pairs)
            if not n:
                self.summary.setText("Nada marcado. Marca álbuns ou fotos para exportar.")
            else:
                extra = f" · {copies} cópias" if copies != n else ""
                self.summary.setText(f"<b>{n}</b> {'item' if n == 1 else 'itens'}{extra} · {human_size(size)}")
        n = len(self.selection.pairs)
        self.btn_export.setEnabled(not self.busy and n > 0 and bool(self.dest.text().strip()))
        self.btn_clear.setEnabled(not self.busy and n > 0)
        self.btn_all.setEnabled(bool(self.lib))
        self.btn_none.setEnabled(bool(self.lib))

    def _on_selection(self):
        if self.lib:
            self.tree.refresh_states(self.selection.pairs)
            self.model.refresh()
            self.map_model.refresh()
            if self.stack.currentIndex() == 3:
                self.map.set_selected(self._selected_pks())
        self._update_summary()

    # ----------------------------------------------------------- árvore/grelha
    def _on_tree_current(self, item, _prev):
        if not item or not self.lib:
            return
        key = item.data(0, KEY_ROLE)
        lib = self.lib
        if key is None:
            pks, scope, title = lib.all_pks(), None, "Todas as fotos"
        else:
            pks = lib.sorted_pks(lib.assets_in(key))
            scope = set(lib.descendants(key))
            title = lib.albums[key].path.as_posix()
        self.model.show(pks, scope)
        self.view_title.setText(title)
        gone = sum(1 for p in pks if not lib.assets[p].available)
        self.view_count.setText(f"{len(pks)} itens" + (f" · {gone} só no iCloud" if gone else ""))
        self.view.scrollToTop()

    def _on_tree_checked(self, item, col):
        if col != 0 or self.tree.is_silent():
            return
        pairs = self.tree.pairs.get(item.data(0, KEY_ROLE))
        if not pairs:
            return
        if item.checkState(0) == Qt.Checked:
            self.selection.add(pairs)
        else:
            self.selection.remove(pairs)
        self._on_selection()                      # repõe o estado correto (ex.: parcial)

    # ----------------------------------------------------------- tarefas
    def _log(self, msg):
        self.log_box.appendPlainText(msg)

    def _run(self, fn, on_ok, status, show_log=False, background=False):
        """Tarefa em primeiro plano (bloqueia os botões) ou em segundo plano (só mostra estado no topo)."""
        if self.busy and not background:
            return
        t = Task(fn, self)
        t.log_line.connect(self._log)
        t.password_needed.connect(lambda retry, t=t: self._ask_password(t, retry))
        if show_log:
            self.btn_log.setChecked(True)
        if background:
            self.bg_task = t
            t.progressed.connect(self._on_bg_progress)
            t.succeeded.connect(lambda r: self._bg_done(on_ok, r))
            t.failed.connect(self._bg_failed)
            self._show_bg(status)
        else:
            self.task = t
            t.progressed.connect(self._on_progress)
            t.succeeded.connect(lambda r: self._task_done(on_ok, r))
            t.failed.connect(self._task_failed)
            self._set_busy(True, status)
        t.start()

    def _show_bg(self, text=None):
        on = text is not None
        self.bg_label.setText(text or "")
        for w in (self.bg_label, self.bg_bar, self.btn_bg_cancel):
            w.setVisible(on)
        self.btn_albums.setVisible(not on and bool(self.lib and self.lib.quick))

    def _bg_done(self, on_ok, result):
        stale = self.bg_task is None or self.bg_task.cancel_event.is_set()
        self.bg_task = None
        self._show_bg(None)
        if stale:                                  # foi cancelada ou o utilizador abriu outra origem
            if isinstance(result, tuple):
                result[0].close()
            return
        if self.busy:                              # não trocar a biblioteca a meio de uma exportação
            self._pending = result
            self._log("Álbuns prontos: entram em vigor quando a exportação acabar.")
        else:
            on_ok(result)

    def _bg_failed(self, msg):
        self.bg_task = None
        self._show_bg(None)
        self._log(f"ERRO (backup): {msg}")
        if msg.startswith("Cancelado"):
            return
        QMessageBox.warning(self, "Álbuns não carregados",
                            f"{msg}\n\nPodes continuar a exportar por data; usa “Carregar álbuns” para tentar de novo.")

    def _on_bg_progress(self, done, total, _name):
        self.bg_bar.setRange(0, max(total, 1))
        self.bg_bar.setValue(done)
        self.bg_label.setText(f"A carregar álbuns (backup) {done}%")

    def _cancel_bg(self):
        if self.bg_task:
            self.bg_task.cancel()
            self.bg_label.setText("A cancelar…")

    def _task_done(self, on_ok, result):
        self._set_busy(False)
        on_ok(result)
        self._update_summary()

    def _task_failed(self, msg):
        self._set_busy(False)
        self._log(f"ERRO: {msg}")
        QMessageBox.warning(self, "gallery191", msg)

    def _on_progress(self, done, total, name):
        self.bar.setRange(0, max(total, 1))
        self.bar.setValue(done)
        self.status_text = f"{self._phase} {done}/{total}" + (f" · {name}" if name else "")
        self._update_summary()

    def _ask_password(self, task, retry):
        text, ok = QInputDialog.getText(
            self, "Backup encriptado",
            ("Password incorreta. Tenta outra vez:" if retry else "Password do backup do iPhone:"),
            QLineEdit.Password)
        task.provide_password(text if ok and text else None)

    def _cancel(self):
        if self.task:
            self.task.cancel()
            self.status_text = "A cancelar…"
            self._update_summary()

    _phase = "A exportar"

    # ----------------------------------------------------------- abrir origem
    def _connect_device(self):
        """Fase 1: mostra as fotos já, por USB. Fase 2: backup em segundo plano para obter os álbuns."""
        self._cancel_bg()

        def job(t):
            src = AfcSource.connect(t.log, t.cancel_event)
            try:
                t.log("A listar as fotos do iPhone…")
                src.index(t.log, t.cancel_event)
                lib = scan_usb(src, t.log)
            except BaseException:
                src.close()
                raise
            return src, lib, {"name": src.name, "date": None}
        self._phase = "A listar"
        self._run(job, self._quick_loaded, "A ligar ao iPhone…", True)

    def _quick_loaded(self, result):
        self._show_library(*result)
        self.btn_log.setChecked(False)
        if result[1].quick:                        # sem álbuns por USB: o backup traz-os
            self._start_albums()

    def _start_albums(self, foreground=False):
        if self.bg_task:
            return

        def job(t):
            path = make_backup(DEFAULT_BACKUP_ROOT, t.log, t.cancel_event, t.progress)
            return self._load(path, t)
        self._phase = "Backup"
        if foreground:
            self._run(job, self._loaded, "A fazer backup… (pode pedir o código no telemóvel)", True)
        else:
            self._run(job, self._swap_to_backup, "A carregar álbuns (backup do iPhone)…", True, background=True)

    def _choose_backup(self):
        start = str(DEFAULT_BACKUP_ROOT if DEFAULT_BACKUP_ROOT.exists() else Path.home())
        d = QFileDialog.getExistingDirectory(self, "Pasta do backup do iPhone", start)
        if d:
            self._open_path(Path(d))

    def _open_path(self, path):
        if not path:
            return
        self._cancel_bg()

        def job(t):
            from ..backup import find_backup_dir
            return self._load(find_backup_dir(path), t)
        self._phase = "A analisar"
        self._run(job, self._loaded, "A abrir o backup e a ler a biblioteca…")

    @staticmethod
    def _load(path, t):
        backup = open_backup(path, None, t.ask_password)
        try:
            t.log("A ler álbuns e fotos…")
            lib = scan(backup)
        except BaseException:
            backup.close()
            raise
        return backup, lib, describe(path)

    def _loaded(self, result):
        self._show_library(*result)

    def _swap_to_backup(self, result):
        """Troca a vista rápida pela do backup (com álbuns), mantendo o que o utilizador já marcou."""
        backup, lib, info = result
        old = self.lib
        kept = {old.assets[pk].rel for pk, _ in self.selection.pairs} if old else set()
        self._show_library(backup, lib, info)
        if kept:
            pairs = set()
            for pk, a in lib.assets.items():
                if a.rel in kept and a.available:
                    pairs |= lib.pairs_for_asset(pk)
            self.selection.add(pairs)
            self._log(f"Álbuns carregados. Seleção mantida ({len(kept)} itens).")
        else:
            self._log("Álbuns carregados.")

    def _show_library(self, backup, lib, info):
        if self.backup:
            self.model.set_source(None, None)      # larga a origem antiga antes de a fechar
            self.map_model.set_source(None, None)
            self.model.wait_idle()
            self.map_model.wait_idle()
            self.backup.close()
        self.backup, self.lib = backup, lib
        self._set_caption()
        self.thumbs = Thumbnails(backup)
        self.selection.pairs.clear()
        self.model.set_source(lib, self.thumbs)
        self.map_model.set_source(lib, self.thumbs)
        self._update_map_button()
        self.tree.populate(lib)
        self.stack.setCurrentIndex(1)
        self.bottom.show()
        total, missing, n_albums = lib.stats()
        txt = f"{info['name']}"
        if lib.quick:
            txt += " · vista rápida (por data)"
        if info["date"]:
            txt += f" · backup de {_fmt_date(info['date'])}"
        txt += f" · {total} itens" + ("" if lib.quick else f" · {n_albums} álbuns")
        if missing:
            txt += f" · {missing} só no iCloud"
        self.info.setText(txt)
        self._log(f"Biblioteca carregada: {total} itens" + ("." if lib.quick else f", {n_albums} álbuns."))
        self.tree.refresh_states(self.selection.pairs)
        self._show_bg(None if not self.bg_task else self.bg_label.text())

    # ----------------------------------------------------------- mapa
    def _update_map_button(self):
        lib = self.lib
        self.btn_map.setVisible(bool(lib))
        if not lib:
            return
        n = len(lib.located())
        if lib.quick:
            self.btn_map.setEnabled(False)
            self.btn_map.setToolTip("O mapa fica disponível quando os álbuns carregarem (backup a decorrer).")
        elif not n:
            self.btn_map.setEnabled(False)
            self.btn_map.setToolTip("Nenhuma foto tem localização.")
        else:
            self.btn_map.setEnabled(True)
            self.btn_map.setToolTip(f"{n} fotos com localização.")

    def _open_map(self):
        lib = self.lib
        if not lib or lib.quick:
            return
        self._map_photos = [mapcore.Photo(a.pk, a.lon, a.lat, a.date.timestamp() if a.date else 0.0) for a in lib.located()]
        total = len(lib.assets)
        self.map_info.setText(f"{len(self._map_photos)} fotos com localização · {total - len(self._map_photos)} sem")
        self.map_title.setText("Clica num grupo no mapa")
        self.map_model.show([], None)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self.map.set_photos(self._map_photos)
        finally:
            QApplication.restoreOverrideCursor()
        self.map.set_selected(self._selected_pks())
        self.stack.setCurrentIndex(3)
        self.bottom.show()

    def _selected_pks(self):
        return {pk for pk, _ in self.selection.pairs}

    def _on_map_cluster(self, pks):
        self.map_model.show(self.lib.sorted_pks(pks), None)
        self.map_title.setText(f"{len(pks)} {'foto' if len(pks) == 1 else 'fotos'} neste local")
        self.map_grid.scrollToTop()

    def _mark_visible_on_map(self):
        self.map_model.set_checked(self.map.visible_pks(), True)

    def _open_poster(self):
        pts = self._map_photos
        sel = self._selected_pks()
        sel_pts = [p for p in pts if p.pk in sel] or None
        dates = [a.date.year for a in self.lib.located() if a.date]
        span = f" · {min(dates)}–{max(dates)}" if dates else ""
        sub = f"{len(pts)} fotos{span}"
        dlg = PosterDialog(pts, sel_pts, sub, self)
        dlg.preset.setCurrentText(self.map_style.currentText())     # começa com o estilo que estás a ver
        dlg.exec_()

    # ----------------------------------------------------------- resultados
    def _check_results_button(self, *_):
        d = self.dest.text().strip()
        self.btn_results.setVisible(bool(d) and (Path(d).expanduser() / MANIFEST).exists())

    def _fill_view(self, item, lib, model, title_lbl, count_lbl, view):
        if not item or not lib:
            return
        key = item.data(0, KEY_ROLE)
        if key is None:
            pks, scope, title = lib.all_pks(), None, "Todas as fotos"
        else:
            pks, scope, title = lib.sorted_pks(lib.assets_in(key)), set(lib.descendants(key)), lib.albums[key].path.as_posix()
        model.show(pks, scope)
        title_lbl.setText(title)
        count_lbl.setText(f"{len(pks)} itens")
        view.scrollToTop()

    def _on_res_tree_current(self, item, _prev):
        self._fill_view(item, self.res_lib, self.res_model, self.res_view_title, self.res_view_count, self.res_view)

    def _show_results(self, res=None):
        """Mostra, por álbuns, o que está na pasta de destino (lido do manifesto.csv)."""
        dest = Path(self.dest.text().strip()).expanduser()
        self._res = res
        self._run(lambda t: scan_export(dest), self._results_loaded, "A ler a pasta exportada…")

    def _results_loaded(self, result):
        src, lib = result
        self.res_model.set_source(None, None)
        self.res_model.wait_idle()
        if self.res_src:
            self.res_src.close()
        self.res_src, self.res_lib = src, lib
        self.res_model.set_source(lib, Thumbnails(src))
        self.res_tree.populate(lib, checkable=False)
        total, _missing, n_albums = lib.stats()
        res = self._res
        if res:
            parts = [f"<b>{res.exported}</b> itens exportados ({res.copies} ficheiros)"]
            if res.already_there:
                parts.append(f"{res.already_there} já existiam")
            if res.skipped_icloud:
                parts.append(f"{res.skipped_icloud} só no iCloud (ignorados)")
            self.res_title.setText("Exportação concluída")
        else:
            parts = []
            self.res_title.setText("Fotos exportadas")
        parts.append(f"na pasta: {total} {'item' if total == 1 else 'itens'} em {n_albums} {'álbum' if n_albums == 1 else 'álbuns'} · {src.path}")
        self.res_summary.setText(" · ".join(parts))
        errors = res.errors if res else []
        self.btn_res_errors.setVisible(bool(errors))
        self.btn_res_errors.setText(f"{len(errors)} com erro: ver")
        self.stack.setCurrentIndex(2)
        self.bottom.hide()

    def _show_errors(self):
        errors = self._res.errors if self._res else []
        box = QMessageBox(QMessageBox.Warning, "Erros na exportação", f"{len(errors)} itens não foram exportados.", parent=self)
        box.setDetailedText("\n".join(errors))
        box.exec_()

    def _open_out_folder(self):
        if self.res_src:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.res_src.path)))

    def _open_result_photo(self, index):
        pk = index.data(PK_ROLE)
        if pk is not None and self.res_src:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.res_src.file_path(self.res_lib.assets[pk].rel))))

    def _leave_results(self, clear):
        self.bottom.show()
        self.stack.setCurrentIndex(1 if self.lib else 0)
        if clear:
            self.selection.clear()

    # ----------------------------------------------------------- exportar
    def _choose_dest(self):
        d = QFileDialog.getExistingDirectory(self, "Pasta de destino", self.dest.text() or str(Path.home()))
        if d:
            self.dest.setText(d)

    def _export(self):
        dest = Path(self.dest.text().strip()).expanduser()
        pairs = set(self.selection.pairs)
        n, copies, size = self.lib.summary(pairs)
        probe = dest
        while not probe.exists() and probe != probe.parent:
            probe = probe.parent
        free = shutil.disk_usage(probe).free
        if size > free:
            QMessageBox.warning(self, "Sem espaço", f"A seleção ocupa {human_size(size)} mas só há "
                                f"{human_size(free)} livres em {probe}.")
            return
        backup, lib = self.backup, self.lib
        rename, hard = self.chk_rename.isChecked(), self.chk_hard.isChecked()

        def job(t):
            return export(backup, lib, pairs, dest, rename=rename, hardlink=hard,
                          progress=t.progress, cancel=t.cancel_event)
        self._phase = "A exportar"
        self._run(job, self._exported, f"A exportar {n} itens…", False)

    def _exported(self, res):
        for e in res.errors:
            self._log(f"ERRO: {e}")
        self._log(f"Exportados {res.exported} itens ({res.copies} ficheiros) para {res.out}")
        self._check_results_button()
        self.dest.setText(str(res.out))
        self._show_results(res)


def run(backup_path=None) -> int:
    from . import theme as th
    app = QApplication(sys.argv[:1])
    app.setApplicationName("gallery191")
    app.setWindowIcon(app_icon())
    app.setStyle("Fusion")
    pal = QPalette()
    for role, color in ((QPalette.Window, th.BG), (QPalette.WindowText, th.TEXT), (QPalette.Base, th.PANEL),
                        (QPalette.Text, th.TEXT), (QPalette.Button, th.PANEL_2), (QPalette.ButtonText, th.TEXT),
                        (QPalette.Highlight, th.ACCENT), (QPalette.HighlightedText, "#ffffff")):
        pal.setColor(role, QColor(color))
    app.setPalette(pal)
    app.setStyleSheet(th.build_style())
    win = MainWindow(backup_path)
    win.show()
    return app.exec_()
