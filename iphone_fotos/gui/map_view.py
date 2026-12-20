"""Mapa interativo: arrastar, zoom com a roda, grupos de fotos com miniaturas (como na app Fotos)."""
from __future__ import annotations

from PyQt5.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QCursor, QFont, QPainter, QPainterPath, QPen, QPixmap
from PyQt5.QtWidgets import QToolButton, QToolTip, QWidget

from . import mapcore as mc

THUMB = 54            # lado das miniaturas dos grupos, em píxeis
SELECTED = "#0a84ff"


class MapView(QWidget):
    clusterClicked = pyqtSignal(list)           # pks das fotos do grupo clicado

    MAX_SCALE = 90000.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setMinimumSize(360, 300)
        self.preset = mc.PRESETS[mc.DEFAULT_PRESET]
        self.proj = "mercator"
        self.bm = mc.basemap(self.proj)
        self.bm.preload_hi()                    # costa a 10m em segundo plano, para o zoom regional
        self.view = mc.View()
        self.photos: list[mc.Photo] = []
        self.by_pk: dict[int, mc.Photo] = {}
        self.pts: list = []
        self.stats: mc.Stats | None = None
        self.visited: set[str] = set()
        self.selected: set[int] = set()
        self.thumb_fn = None                    # pk -> QPixmap | None
        self._clusters: list[mc.Cluster] = []
        self._clusters_key = None
        self._names: dict[int, str | None] = {}
        self._press: QPoint | None = None
        self._press_center = (0.0, 0.0)
        self._moved = False
        self._fitted = False
        mc.ensure_fonts()
        self._base_pm: QPixmap | None = None            # camada de base em cache (mar, terra, países)
        self._base_view: mc.View | None = None
        self._base_size = (0, 0)
        self._rebase = QTimer(self, singleShot=True, interval=70)
        self._rebase.timeout.connect(self._render_base)
        self.btns = []
        for text, tip, fn in (("+", "Aproximar", lambda: self.zoom_by(1.6)),
                              ("−", "Afastar", lambda: self.zoom_by(1 / 1.6)),
                              ("⌂", "Ver todas as fotos", self.fit)):
            b = QToolButton(self)
            b.setText(text)
            b.setToolTip(tip)
            b.setFixedSize(34, 34)
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet("QToolButton{background:#1b2740;border:1px solid #2f4466;border-radius:8px;"
                            "color:#e8eef8;font-size:17px;}QToolButton:hover{background:#27385a;}")
            b.clicked.connect(fn)
            self.btns.append(b)

    # -- dados -------------------------------------------------------------------
    def set_photos(self, photos) -> None:
        self.photos = list(photos)
        self.by_pk = {p.pk: p for p in self.photos}
        self.pts = mc.project_photos(self.photos, self.proj)
        self.stats = mc.compute_stats(self.photos, self.proj) if self.photos else None
        self.visited = set(self.stats.countries) if self.stats else set()
        self._clusters_key = None
        self._fitted = False
        self.fit()

    def set_preset(self, name: str) -> None:
        self.preset = mc.PRESETS.get(name, self.preset)
        self._base_pm = None
        self.update()

    def set_selected(self, pks: set) -> None:
        self.selected = pks
        self._apply_selected()
        self.update()

    def _apply_selected(self):
        for c in self._clusters:
            c.selected = sum(1 for pk in c.pks if pk in self.selected)

    def visible_pks(self) -> list[int]:
        w, h = self.width(), self.height()
        out = []
        for pk, x, y, _ts in self.pts:
            sx, sy = self.view.to_screen(x, y, w, h)
            if 0 <= sx <= w and 0 <= sy <= h:
                out.append(pk)
        return out

    # -- vista ----------------------------------------------------------------------
    def fit(self):
        self._base_pm = None
        w, h = self.width() or 800, self.height() or 600
        self.view = mc.fit_view(self.pts, w, h, pad=0.2, max_scale=self.MAX_SCALE)
        self.view.scale = self._clamp_scale(self.view.scale)
        mc.clamp_view(self.view, w, h, self.bm.extent)
        self._fitted = bool(self.width())
        self.update()

    def _clamp_scale(self, s):
        return max(min(self.width(), self.height()) * 0.9, min(s, self.MAX_SCALE))

    def zoom_by(self, factor, anchor: QPoint | None = None):
        w, h = self.width(), self.height()
        a = anchor or QPoint(w // 2, h // 2)
        wx, wy = self.view.to_world(a.x(), a.y(), w, h)
        self.view.scale = self._clamp_scale(self.view.scale * factor)
        self.view.cx = wx - (a.x() - w / 2) / self.view.scale
        self.view.cy = wy - (a.y() - h / 2) / self.view.scale
        mc.clamp_view(self.view, w, h, self.bm.extent)
        self.update()

    # -- agrupamento -------------------------------------------------------------------
    def _ensure_clusters(self):
        key = (round(self.view.scale, 2), len(self.pts))
        if key != self._clusters_key:
            cl = mc.cluster_points(self.pts, self.view.scale, THUMB * 1.05)
            self._clusters = mc.merge_overlapping(cl, self.view, 1.0, 1.0, radius=lambda n: THUMB / 2)
            self._clusters_key = key
            self._names.clear()
            self._apply_selected()

    def _cluster_at(self, pos: QPoint):
        self._ensure_clusters()
        w, h = self.width(), self.height()
        best = None
        half = THUMB / 2 + 2
        for c in self._clusters:
            sx, sy = self.view.to_screen(c.x, c.y, w, h)
            if abs(sx - pos.x()) <= half and abs(sy - pos.y()) <= half:
                if best is None or c.n >= best.n:             # em sobreposição, o maior está por cima
                    best = c
        return best

    # -- eventos ---------------------------------------------------------------------------
    def resizeEvent(self, e):
        for i, b in enumerate(self.btns):
            b.move(self.width() - 46, 12 + i * 40)
        if not self._fitted and self.pts:
            self.fit()
        super().resizeEvent(e)

    def update(self):
        self._rebase.start()                              # a base só é redesenhada quando o movimento pára
        super().update()

    def _render_base(self):
        w, h = self.width(), self.height()
        if w < 10 or h < 10:
            return
        dpr = self.devicePixelRatioF()
        pm = QPixmap(int(w * dpr), int(h * dpr))
        pm.setDevicePixelRatio(dpr)
        bp = QPainter(pm)
        mc.draw_base(bp, w, h, self.view, self.preset, self.proj, self.visited, False, 1.0)
        bp.end()
        self._base_pm, self._base_view, self._base_size = pm, mc.View(self.view.cx, self.view.cy, self.view.scale), (w, h)
        super().update()

    def _draw_base_cached(self, p, w, h):
        """Desenha a base em cache, deslocada/escalada para a vista atual (instantâneo ao arrastar e fazer zoom)."""
        b = self._base_view
        if self._base_pm is None or b is None or self._base_size != (w, h):
            self._render_base()
            b = self._base_view
            if b is None:
                p.fillRect(0, 0, w, h, QColor(self.preset.ocean_top))
                return
        v = self.view
        f = v.scale / b.scale
        p.fillRect(0, 0, w, h, QColor(self.preset.ocean_top))
        p.save()
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        ox = (b.cx - v.cx) * v.scale + w / 2 - w / 2 * f
        oy = (b.cy - v.cy) * v.scale + h / 2 - h / 2 * f
        p.translate(ox, oy)
        p.scale(f, f)
        p.drawPixmap(0, 0, self._base_pm)
        p.restore()

    def paintEvent(self, _e):
        p = QPainter(self)
        w, h = self.width(), self.height()
        self._draw_base_cached(p, w, h)
        placer = mc.LabelPlacer(w, h)
        self._ensure_clusters()
        half = THUMB / 2
        for c in self._clusters:                          # os nomes de países não ficam por baixo das miniaturas
            sx, sy = self.view.to_screen(c.x, c.y, w, h)
            placer.reserve(QRectF(sx - half - 4, sy - half - 8, THUMB + 8, THUMB + 12))
        n_reserved = len(placer.rects)
        if self.visited and self.view.zoom_level(1.0) <= 6.2:
            mc.draw_country_labels(p, w, h, self.view, self.preset, self.proj, self.visited, 1.0, placer)
        placer.rects = placer.rects[n_reserved:]
        self._draw_clusters(p, w, h, placer)
        self._draw_chip(p)
        p.end()

    def _cluster_name(self, c):
        if id(c) not in self._names:
            self._names[id(c)] = mc._cluster_name(c, self.by_pk, self.stats) if self.stats else None
        return self._names[id(c)]

    def _draw_clusters(self, p, w, h, placer):
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        badge_font = mc.font(11, QFont.Bold)
        half = THUMB / 2
        visible = []
        for c in sorted(self._clusters, key=lambda c: c.n):
            sx, sy = self.view.to_screen(c.x, c.y, w, h)
            if sx < -THUMB or sy < -THUMB or sx > w + THUMB or sy > h + THUMB:
                continue
            visible.append((c, sx, sy))
        rects = {}
        for c, sx, sy in visible:
            rect = QRectF(sx - half, sy - half, THUMB, THUMB)
            rects[id(c)] = rect
            sel = c.selected > 0
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 95))                                   # sombra
            p.drawRoundedRect(rect.translated(0, 3).adjusted(-1, -1, 1, 1), 13, 13)
            p.setBrush(QColor(SELECTED if sel else "#ffffff"))
            p.drawRoundedRect(rect, 12, 12)
            inner = rect.adjusted(3, 3, -3, -3)
            clip = QPainterPath()
            clip.addRoundedRect(inner, 9.5, 9.5)
            p.save()
            p.setClipPath(clip)
            pm = self.thumb_fn(c.rep) if self.thumb_fn else None
            if pm:
                pw_, ph_ = pm.width(), pm.height()
                side = min(pw_, ph_)
                src = QRectF((pw_ - side) / 2, (ph_ - side) / 2, side, side)
                p.drawPixmap(inner, pm, src)
            else:
                p.fillRect(inner, QColor(self.preset.accent))
            p.restore()
            if c.n > 1:
                text = f"{c.n:,}".replace(",", " ") if c.n < 10000 else f"{c.n // 1000}k"
                p.setFont(badge_font)
                tw = max(22.0, p.fontMetrics().horizontalAdvance(text) + 12)
                badge = QRectF(rect.right() - tw + 8, rect.top() - 8, tw, 20)
                p.setBrush(QColor(SELECTED if sel else self.preset.accent))
                p.setPen(QPen(QColor("#ffffff"), 2))
                p.drawRoundedRect(badge, 10, 10)
                p.setPen(QColor("#ffffff" if sel else "#1a1a1a"))
                p.drawText(badge, Qt.AlignCenter, text)
        # nomes dos sítios mais fotografados à vista
        items = []
        for c, sx, sy in sorted(visible, key=lambda t: -t[0].n)[:14]:
            name = self._cluster_name(c)
            if name:
                items.append((name, sx, sy, half, id(c)))
        mc.draw_place_labels(p, w, h, self.view, items, self.preset, 0.9, placer, rects)
        p.restore()

    def _draw_chip(self, p):
        if not self.stats:
            return
        txt = f"{self.stats.photos:,} fotos · {len(self.stats.countries)} países".replace(",", " ")
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setFont(mc.font(12, QFont.Bold))
        tw = p.fontMetrics().horizontalAdvance(txt) + 24
        r = QRectF(14, 14, tw, 28)
        dark = self.preset.dark
        p.setPen(QPen(QColor(255, 255, 255, 40) if dark else QColor(0, 0, 0, 40), 1))
        p.setBrush(QColor(8, 16, 30, 190) if dark else QColor(255, 252, 245, 225))
        p.drawRoundedRect(r, 14, 14)
        p.setPen(QColor("#e8eef8") if dark else QColor("#2a2620"))
        p.drawText(r, Qt.AlignCenter, txt)
        p.restore()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._press, self._moved = e.pos(), False
            self._press_center = (self.view.cx, self.view.cy)

    def mouseMoveEvent(self, e):
        if self._press is not None:
            d = e.pos() - self._press
            if self._moved or abs(d.x()) + abs(d.y()) > 4:
                self._moved = True
                self.setCursor(Qt.ClosedHandCursor)
                self.view.cx = self._press_center[0] - d.x() / self.view.scale
                self.view.cy = self._press_center[1] - d.y() / self.view.scale
                mc.clamp_view(self.view, self.width(), self.height(), self.bm.extent)
                self.update()
            return
        c = self._cluster_at(e.pos())
        self.setCursor(Qt.PointingHandCursor if c else Qt.OpenHandCursor)
        if c:
            name = self._cluster_name(c)
            QToolTip.showText(QCursor.pos(), f"{name + ': ' if name else ''}{c.n} {'foto' if c.n == 1 else 'fotos'}", self)
        else:
            QToolTip.hideText()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self._press is not None:
            if not self._moved:
                c = self._cluster_at(e.pos())
                if c:
                    self.clusterClicked.emit(list(c.pks))
            self._press = None
            self.setCursor(Qt.OpenHandCursor)

    def mouseDoubleClickEvent(self, e):
        c = self._cluster_at(e.pos())
        if c and c.n > 1:                                   # aproxima ao grupo
            self.view.cx, self.view.cy = c.x, c.y
            self.zoom_by(2.2)
        else:
            self.zoom_by(2.0, e.pos())

    def wheelEvent(self, e):
        self.zoom_by(1.2 ** (e.angleDelta().y() / 120), e.pos())

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Plus, Qt.Key_Equal):
            self.zoom_by(1.4)
        elif e.key() == Qt.Key_Minus:
            self.zoom_by(1 / 1.4)
        else:
            super().keyPressEvent(e)
