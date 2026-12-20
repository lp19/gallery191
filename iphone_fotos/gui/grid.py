"""Grelha de miniaturas com seleção por fotografia."""
from collections import OrderedDict

from PyQt5.QtCore import (QAbstractListModel, QModelIndex, QObject, QPointF, QRect, QRectF, QRunnable, QSize, Qt,
                          QThreadPool, pyqtSignal)
from PyQt5.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPixmap
from PyQt5.QtWidgets import QAbstractItemView, QListView, QStyle, QStyledItemDelegate

from ..models import Library, human_size
from . import theme

PK_ROLE = Qt.UserRole + 1
CACHE_SIZE = 2500


class SelectionState(QObject):
    """Conjunto de pares (foto, álbum) escolhidos. Uma única fonte de verdade para árvore, grelha e resumo."""
    changed = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.pairs = set()

    def add(self, pairs):
        before = len(self.pairs)
        self.pairs |= set(pairs)
        if len(self.pairs) != before:
            self.changed.emit()

    def remove(self, pairs):
        before = len(self.pairs)
        self.pairs -= set(pairs)
        if len(self.pairs) != before:
            self.changed.emit()

    def clear(self):
        if self.pairs:
            self.pairs.clear()
            self.changed.emit()


class _ThumbSignals(QObject):
    ready = pyqtSignal(int, object, object)


class _ThumbJob(QRunnable):
    def __init__(self, provider, asset, signals):
        super().__init__()
        self.provider, self.asset, self.signals = provider, asset, signals

    def run(self):
        try:
            data = self.provider.get(self.asset)
        except Exception:
            data = None
        self.signals.ready.emit(self.asset.pk, data, self.provider)


class AssetModel(QAbstractListModel):
    thumbLoaded = pyqtSignal(int)              # qualquer miniatura chegou (para outros ecrãs repintarem)

    def __init__(self, selection: SelectionState, parent=None, selectable=True):
        super().__init__(parent)
        self.selectable = selectable           # False: só ver (resultados), sem círculos de marcação
        self.sel = selection
        self.lib: Library | None = None
        self.provider = None
        self.pks: list[int] = []
        self.scope: set[str] | None = None        # álbuns em vista (None = todos)
        self._pix: OrderedDict = OrderedDict()    # pk -> QPixmap, ou None se não houver miniatura
        self._pending: set[int] = set()
        self._prio = 0
        self._signals = _ThumbSignals()
        self._signals.ready.connect(self._on_thumb)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(4)

    def set_source(self, lib, provider):
        self._pool.clear()
        self.beginResetModel()
        self.lib, self.provider = lib, provider
        self.pks, self.scope = [], None
        self._pix.clear()
        self._pending.clear()
        self.endResetModel()

    def show(self, pks, scope):
        self.beginResetModel()
        self.pks, self.scope = list(pks), scope
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.pks)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        pk = self.pks[index.row()]
        if role == PK_ROLE:
            return pk
        if role == Qt.ToolTipRole:
            a = self.lib.assets[pk]
            when = a.date.astimezone().strftime("%d/%m/%Y %H:%M") if a.date else "data desconhecida"
            extra = "" if a.available else "\nSó existe no iCloud: não pode ser exportada."
            return f"{a.name}\n{when} · {human_size(a.size)}{extra}"
        return None

    # -- seleção --------------------------------------------------------------
    def is_checked(self, pk) -> bool:
        if not self.selectable:
            return False
        pairs = self.lib.pairs_for_asset(pk, self.scope)
        return bool(pairs) and pairs <= self.sel.pairs

    def set_checked(self, pks, on: bool):
        pairs = set()
        for pk in pks:
            if self.lib.assets[pk].available:
                pairs |= self.lib.pairs_for_asset(pk, self.scope)
        (self.sel.add if on else self.sel.remove)(pairs)

    def wait_idle(self):
        self._pool.waitForDone(4000)

    def refresh(self):
        if self.pks:
            self.dataChanged.emit(self.index(0), self.index(len(self.pks) - 1))

    # -- miniaturas -----------------------------------------------------------
    def pixmap(self, pk):
        if pk in self._pix:
            self._pix.move_to_end(pk)
            return self._pix[pk]
        if pk not in self._pending and self.provider:
            self._pending.add(pk)
            self._prio += 1                      # o mais recente (o que está à vista) corre primeiro
            self._pool.start(_ThumbJob(self.provider, self.lib.assets[pk], self._signals), self._prio)
        return None

    def _on_thumb(self, pk, data, provider):
        if provider is not self.provider:        # resultado de uma origem anterior
            return
        self._pending.discard(pk)
        pm = None
        if data:
            img = QImage.fromData(data)
            pm = None if img.isNull() else QPixmap.fromImage(img)
        self._pix[pk] = pm
        while len(self._pix) > CACHE_SIZE:
            self._pix.popitem(last=False)
        self.thumbLoaded.emit(pk)
        try:
            row = self.pks.index(pk)
        except ValueError:
            return
        self.dataChanged.emit(self.index(row), self.index(row))


class AssetDelegate(QStyledItemDelegate):
    PAD = 5

    def __init__(self, model: AssetModel, parent=None):
        super().__init__(parent)
        self.model = model

    @staticmethod
    def check_rect(cell: QRect) -> QRect:
        return QRect(cell.right() - AssetDelegate.PAD - 28, cell.top() + AssetDelegate.PAD + 6, 24, 24)

    def sizeHint(self, option, index):
        return option.decorationSize

    def paint(self, p: QPainter, option, index):
        pk = index.data(PK_ROLE)
        asset = self.model.lib.assets[pk]
        checked = self.model.is_checked(pk)
        r = QRectF(option.rect.adjusted(self.PAD, self.PAD, -self.PAD, -self.PAD))
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        clip = QPainterPath()
        clip.addRoundedRect(r, 9, 9)
        p.setClipPath(clip)
        p.fillRect(r, theme.C_THUMB)
        pm = self.model.pixmap(pk)
        if pm:
            w, h, ar = pm.width(), pm.height(), r.width() / r.height()
            if w / h > ar:
                sw = h * ar
                src = QRectF((w - sw) / 2, 0, sw, h)
            else:
                sh = w / ar
                src = QRectF(0, (h - sh) / 2, w, sh)
            p.drawPixmap(r, pm, src)
        else:
            p.setPen(theme.C_MUTED)
            f = QFont(p.font())
            f.setPointSize(10)
            p.setFont(f)
            p.drawText(r, Qt.AlignCenter, asset.name.rsplit(".", 1)[-1].upper())
        if not asset.available:
            p.fillRect(r, QColor(20, 20, 22, 170))
        elif checked:
            p.fillRect(r, QColor(10, 132, 255, 45))
        p.setClipping(False)

        # etiquetas
        badges = []
        if asset.is_video:
            badges.append("VÍDEO")
        elif asset.is_live:
            badges.append("LIVE")
        if not asset.available:
            badges.append("iCloud")
        x = r.left() + 7
        f = QFont(p.font())
        f.setPointSize(7)
        f.setBold(True)
        p.setFont(f)
        for text in badges:
            tw = p.fontMetrics().horizontalAdvance(text) + 12
            box = QRectF(x, r.bottom() - 24, tw, 17)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 165))
            p.drawRoundedRect(box, 8.5, 8.5)
            p.setPen(Qt.white)
            p.drawText(box, Qt.AlignCenter, text)
            x += tw + 4

        # contorno de seleção (a que se vê, não a de exportação)
        if option.state & QStyle.State_Selected:
            p.setPen(QPen(theme.C_ACCENT, 3))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r.adjusted(1.5, 1.5, -1.5, -1.5), 8, 8)

        # círculo de marcação para exportar
        if asset.available and self.model.selectable:
            c = QRectF(self.check_rect(option.rect))
            if checked:
                p.setPen(QPen(Qt.white, 1.5))
                p.setBrush(theme.C_ACCENT)
                p.drawEllipse(c)
                pen = QPen(Qt.white, 2.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
                p.setPen(pen)
                p.drawPolyline(*[QPointF(c.left() + a * c.width(), c.top() + b * c.height())
                                 for a, b in ((0.27, 0.53), (0.43, 0.68), (0.73, 0.34))])
            else:
                p.setPen(QPen(QColor(255, 255, 255, 220), 1.5))
                p.setBrush(QColor(0, 0, 0, 90))
                p.drawEllipse(c)
        p.restore()


class AssetView(QListView):
    zoomed = pyqtSignal(int)

    def __init__(self, model: AssetModel, parent=None):
        super().__init__(parent)
        self.setModel(model)
        self._model = model
        self.setItemDelegate(AssetDelegate(model, self))
        self.setViewMode(QListView.IconMode)
        self.setResizeMode(QListView.Adjust)
        self.setMovement(QListView.Static)
        self.setUniformItemSizes(True)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setSpacing(0)
        self.setMouseTracking(True)
        self.set_cell(150)

    def set_cell(self, px: int):
        self.setIconSize(QSize(px, px))
        self.setGridSize(QSize(px, px))
        self.doItemsLayout()

    def viewOptions(self):
        opt = super().viewOptions()
        opt.decorationSize = self.iconSize()
        return opt

    def mousePressEvent(self, e):
        idx = self.indexAt(e.pos())
        if idx.isValid() and e.button() == Qt.LeftButton and not (e.modifiers() & (Qt.ShiftModifier | Qt.ControlModifier)):
            pk = idx.data(PK_ROLE)
            if self._model.selectable and self._model.lib.assets[pk].available and self.itemDelegate().check_rect(self.visualRect(idx)).contains(e.pos()):
                self._model.set_checked([pk], not self._model.is_checked(pk))
                return
        super().mousePressEvent(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Space and self._model.selectable:
            pks = [i.data(PK_ROLE) for i in self.selectedIndexes()]
            if pks:
                self._model.set_checked(pks, not all(self._model.is_checked(p) for p in pks
                                                    if self._model.lib.assets[p].available))
            return
        super().keyPressEvent(e)

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            self.zoomed.emit(e.angleDelta().y())
            return
        super().wheelEvent(e)
