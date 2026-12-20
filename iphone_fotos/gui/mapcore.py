"""Mapa offline: projeções, mapa de base (Natural Earth), agrupamento, desenho e composição de cartazes.

O mesmo código desenha o mapa interativo e a imagem para imprimir. Nada sai do computador."""
from __future__ import annotations

import datetime as _dt
import gzip
import json
import math
import threading
from collections import Counter, namedtuple
from dataclasses import dataclass, field

from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import (QColor, QFont, QFontDatabase, QFontMetricsF, QImage, QLinearGradient, QPainter,
                         QPainterPath, QPen, QPolygonF, QRadialGradient)

from ..paths import resource_path

Photo = namedtuple("Photo", "pk lon lat ts")           # ts: segundos desde 1970 (0 se desconhecido)
MAX_LAT = 85.0511
HI_ZOOM = 5.0                      # a partir daqui (região/país) usa-se a costa a 10m
SQRT3 = math.sqrt(3)
EQ_A = (1.340264, -0.081106, 0.000893, 0.003796)


# ------------------------------------------------------------------- projeções
def _mercator(lon: float, lat: float) -> tuple[float, float]:
    lat = max(-MAX_LAT, min(MAX_LAT, lat))
    s = math.sin(math.radians(lat))
    return (lon + 180.0) / 360.0, 0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)


def equal_earth_xy(lon: float, lat: float) -> tuple[float, float]:
    """Equal Earth (Šavrič, Patterson, Jenny 2018), esfera de raio 1. y positivo para norte."""
    a1, a2, a3, a4 = EQ_A
    th = math.asin(SQRT3 / 2 * math.sin(math.radians(lat)))
    t2, t6 = th * th, th ** 6
    x = 2 * SQRT3 * math.radians(lon) * math.cos(th) / (3 * (9 * a4 * t6 * t2 + 7 * a3 * t6 + 3 * a2 * t2 + a1))
    y = th * (a4 * t6 * t2 + a3 * t6 + a2 * t2 + a1)
    return x, y


_EQ_XMAX = equal_earth_xy(180, 0)[0]


def _equal_earth(lon: float, lat: float) -> tuple[float, float]:
    x, y = equal_earth_xy(lon, lat)
    return 0.5 + x / (2 * _EQ_XMAX), 0.5 - y / (2 * _EQ_XMAX)      # largura do mundo = 1, y para baixo


PROJECTIONS = {"mercator": _mercator, "equalearth": _equal_earth}


def project(lon: float, lat: float, proj: str = "mercator") -> tuple[float, float]:
    return PROJECTIONS[proj](lon, lat)


# ------------------------------------------------------------------------ temas
@dataclass(frozen=True)
class Preset:
    ocean_top: str
    ocean_bottom: str
    land: str
    coast: str
    border: str
    graticule: str
    visited: str                  # preenchimento (com alfa) dos países com fotos
    label: str
    halo: str                     # contorno das etiquetas
    accent: str                   # cor das fotos
    accent_edge: str
    text: str
    muted: str
    paper: str                    # fundo do cartaz fora do mapa
    dark: bool


PRESETS = {
    "Noite": Preset("#09121f", "#0c1a30", "#22385c", "#5f8ccc", "#33507d", "#15243c", "#4a82c4b0", "#c3d0e4",
                    "#0b162a", "#ffb703", "#fff1c9", "#eef3fa", "#8ea0bb", "#08101e", True),
    "Papel": Preset("#cfdfe3", "#c3d7dd", "#f6f0e2", "#8c7f68", "#d9cfba", "#bfd0d4", "#e9b44ca0", "#6b604f",
                    "#f6f0e2", "#b5121b", "#fff6e6", "#2a2823", "#7a7365", "#f3ecdc", False),
    "Minimal": Preset("#ffffff", "#ffffff", "#e6e9ee", "#b7bec9", "#ffffff", "#f1f3f6", "#1d355780", "#6a7280",
                      "#ffffff", "#e63946", "#ffffff", "#171a21", "#7b8392", "#ffffff", False),
}
DEFAULT_PRESET = "Papel"
FONT = "Lato"
_fonts_loaded = False


def ensure_fonts() -> str:
    """Regista o Lato (OFL) incluído na app, para o texto ser igual em Windows e Linux."""
    global _fonts_loaded
    if not _fonts_loaded:
        for name in ("Lato-Regular.ttf", "Lato-Bold.ttf", "Lato-Light.ttf"):
            try:
                QFontDatabase.addApplicationFont(str(resource_path("fonts/" + name)))
            except FileNotFoundError:
                pass
        _fonts_loaded = True
    return FONT


def font(px: float, weight=QFont.Normal, spacing: float = 0.0, italic=False) -> QFont:
    f = QFont(ensure_fonts())
    f.setPixelSize(max(1, int(px)))
    f.setWeight(weight)
    f.setItalic(italic)
    if spacing:
        f.setLetterSpacing(QFont.AbsoluteSpacing, spacing)
    return f


def qcolor(hexstr: str, alpha: int | None = None) -> QColor:
    """'#rrggbb' ou '#rrggbbaa' (alfa no fim)."""
    c = QColor(hexstr[:7])
    if len(hexstr) == 9:
        c.setAlpha(int(hexstr[7:9], 16))
    if alpha is not None:
        c.setAlpha(alpha)
    return c


# --------------------------------------------------------------------- mapa de base
class Country:
    """Um país: contorno completo e versões simplificadas (menos vértices) para vistas de escala pequena."""
    __slots__ = ("name", "path", "polys", "bbox", "area", "label_pos", "_lod")

    def __init__(self, name, path, polys, bbox, area, label_pos):
        self.name, self.path, self.polys, self.bbox, self.area, self.label_pos = name, path, polys, bbox, area, label_pos
        self._lod: dict[int, QPainterPath] = {}

    def path_for(self, step: int) -> QPainterPath:
        """Contorno com 1 vértice em cada `step` (anéis pequenos mantêm-se inteiros)."""
        if step <= 1:
            return self.path
        if step not in self._lod:
            path = QPainterPath()
            for poly in self.polys:
                n = len(poly)
                if n <= 12:
                    path.addPolygon(poly)
                else:
                    pts = [poly.at(i) for i in range(0, n, step)]
                    pts.append(poly.at(n - 1))
                    path.addPolygon(QPolygonF(pts))
                path.closeSubpath()
            self._lod[step] = path
        return self._lod[step]


def lod_step(scale: float) -> int:
    """Quanto simplificar o contorno de 50m, consoante os píxeis que o mundo ocupa (vértices a menos de ~1 px)."""
    return 6 if scale < 500 else 3 if scale < 1200 else 2 if scale < 2500 else 1


def _build_countries(items, proj) -> list[Country]:
    out = []
    for c in items:
        path = QPainterPath()
        polys = []
        best = (-1.0, 0.0, 0.0)
        for shape in c["p"]:
            for i, ring in enumerate(shape):
                pts = [QPointF(*proj(lon, lat)) for lon, lat in ring]
                poly = QPolygonF(pts)
                polys.append(poly)
                path.addPolygon(poly)
                path.closeSubpath()
                if i == 0:
                    xs, ys = [p.x() for p in pts], [p.y() for p in pts]
                    area = (max(xs) - min(xs)) * (max(ys) - min(ys))
                    if area > best[0]:
                        best = (area, (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2)
        out.append(Country(c["n"], path, polys, path.boundingRect(), best[0], (best[1], best[2])))
    return out


class Basemap:
    """Países (50m, e 10m para zoom regional), lagos, graticule e localidades, numa projeção."""

    def __init__(self, proj_name: str):
        self.proj_name = proj_name
        proj = PROJECTIONS[proj_name]
        with gzip.open(resource_path("basemap.json.gz"), "rt", encoding="utf-8") as f:
            data = json.load(f)
        self.countries = _build_countries(data["countries"], proj)
        self.lakes = QPainterPath()
        for shape in data["lakes"]:
            for ring in shape:
                self.lakes.addPolygon(QPolygonF([QPointF(*proj(lon, lat)) for lon, lat in ring]))
                self.lakes.closeSubpath()
        self.cities = data["cities"]                                   # [nome, lon, lat, pop], por população
        self._grid: dict[tuple[int, int], list] = {}
        for c in self.cities:
            self._grid.setdefault((int(c[1] // 1), int(c[2] // 1)), []).append(c)
        self.graticule = QPainterPath()
        for lat in range(-60, 90, 30):
            self._polyline([(lon, lat) for lon in range(-180, 181, 3)], proj)
        for lon in range(-180, 181, 30):
            self._polyline([(lon, lat) for lat in range(-80, 81, 3)], proj)
        self._proj = proj
        rects = [c.bbox for c in self.countries]
        self.extent = (min(r.top() for r in rects), max(r.bottom() for r in rects))   # v mínimo/máximo da terra
        self.hi: list[Country] | None = None
        self._hi_lock = threading.Lock()

    def _polyline(self, pts, proj):
        self.graticule.addPolygon(QPolygonF([QPointF(*proj(lon, lat)) for lon, lat in pts]))

    def load_hi(self) -> None:
        """Países a 10m (1 a 2 s). Chamado em segundo plano; `draw_base` só o usa quando existe."""
        with self._hi_lock:
            if self.hi is None:
                with gzip.open(resource_path("basemap_hi.json.gz"), "rt", encoding="utf-8") as f:
                    self.hi = _build_countries(json.load(f)["countries"], self._proj)

    def preload_hi(self) -> None:
        if self.hi is None:
            threading.Thread(target=self.load_hi, daemon=True).start()

    # -- consultas -----------------------------------------------------------------
    def country_at(self, lon: float, lat: float) -> str | None:
        x, y = self._proj(lon, lat)
        pt = QPointF(x, y)
        for c in self.countries:
            if c.bbox.contains(pt) and c.path.contains(pt):
                return c.name
        eps = 0.0007                                          # costa: a 50m a cidade pode cair no mar
        probe = QRectF(x - eps, y - eps, 2 * eps, 2 * eps)
        for c in self.countries:
            if c.bbox.intersects(probe) and c.path.intersects(probe):
                return c.name
        return None

    def place_near(self, lon: float, lat: float, radius_km: float = 30.0) -> str | None:
        """A localidade mais povoada num raio; se não houver, a mais próxima até 3x o raio."""
        kx = 111.32 * math.cos(math.radians(lat))
        best, best_pop, nearest, nearest_d = None, -1, None, 1e9
        gx, gy = int(lon // 1), int(lat // 1)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for name, clon, clat, pop in self._grid.get((gx + dx, gy + dy), ()):
                    d = math.hypot((clon - lon) * kx, (clat - lat) * 111.32)
                    if d <= radius_km and pop > best_pop:
                        best, best_pop = name, pop
                    if d < nearest_d:
                        nearest, nearest_d = name, d
        return best or (nearest if nearest_d <= radius_km * 3 else None)


_BASEMAPS: dict[str, Basemap] = {}


def basemap(proj_name: str = "mercator") -> Basemap:
    if proj_name not in _BASEMAPS:
        _BASEMAPS[proj_name] = Basemap(proj_name)
    return _BASEMAPS[proj_name]


# ------------------------------------------------------------------------- vista
@dataclass
class View:
    cx: float = 0.5                     # centro em coordenadas do mundo
    cy: float = 0.4
    scale: float = 512.0                # píxeis por unidade do mundo (o mundo inteiro = scale px de largura)

    def to_screen(self, x, y, w, h):
        return (x - self.cx) * self.scale + w / 2, (y - self.cy) * self.scale + h / 2

    def to_world(self, sx, sy, w, h):
        return (sx - w / 2) / self.scale + self.cx, (sy - h / 2) / self.scale + self.cy

    def zoom_level(self, ui=1.0) -> float:
        return math.log2(max(self.scale / ui, 1) / 256)

    def world_rect(self, w, h) -> QRectF:
        x0, y0 = self.to_world(0, 0, w, h)
        x1, y1 = self.to_world(w, h, w, h)
        return QRectF(QPointF(x0, y0), QPointF(x1, y1))


def project_photos(photos, proj_name):
    """[Photo] -> [(pk, u, v, ts)] na projeção pedida."""
    pr = PROJECTIONS[proj_name]
    return [(p.pk, *pr(p.lon, p.lat), p.ts) for p in photos]


def fit_view(points, w: float, h: float, pad: float = 0.16, trim: float = 0.0, max_scale: float = 90000.0) -> View:
    """Enquadra os pontos [(pk,u,v,...)] em w×h. `trim` ignora essa fração de pontos mais afastados em cada lado."""
    if not points:
        return View(0.5, 0.45, min(w, h))
    xs = sorted(p[1] for p in points)
    ys = sorted(p[2] for p in points)
    lo = int(len(xs) * trim)
    hi = max(len(xs) - 1 - lo, lo)
    x0, x1, y0, y1 = xs[lo], xs[hi], ys[lo], ys[hi]
    dx, dy = max(x1 - x0, 0.003), max(y1 - y0, 0.003)
    scale = min(w / (dx * (1 + 2 * pad)), h / (dy * (1 + 2 * pad)), max_scale)
    return View((x0 + x1) / 2, (y0 + y1) / 2, scale)


def clamp_view(view: View, w: float, h: float, extent: tuple[float, float]) -> View:
    """Nunca mostra mais do que o mundo: sem faixas vazias de oceano além da terra."""
    vmin, vmax = extent
    hh, hw = h / view.scale / 2, w / view.scale / 2
    view.cy = (vmin + vmax) / 2 if 2 * hh >= vmax - vmin else min(max(view.cy, vmin + hh), vmax - hh)
    view.cx = 0.5 if 2 * hw >= 1.0 else min(max(view.cx, hw), 1.0 - hw)
    return view


def choose_projection(photos, trim: float = 0.0) -> str:
    """Mercator para uma região (ruas e cidades parecem-se com a realidade), Equal Earth para escala continental."""
    if not photos:
        return "mercator"
    lons = sorted(p.lon for p in photos)
    lats = sorted(p.lat for p in photos)
    lo = int(len(lons) * trim)
    hi = max(len(lons) - 1 - lo, lo)
    return "equalearth" if (lons[hi] - lons[lo] > 70 or lats[hi] - lats[lo] > 45) else "mercator"


# ---------------------------------------------------------------- agrupamento
@dataclass
class Cluster:
    x: float
    y: float
    pks: list = field(default_factory=list)
    rep: int = 0                        # foto representativa: a mais recente (estável entre zooms)
    selected: int = 0

    @property
    def n(self):
        return len(self.pks)


def cluster_points(points, scale: float, cell_px: float = 46.0) -> list[Cluster]:
    """points: [(pk, u, v, ts)]. Junta os que caem na mesma célula do ecrã."""
    cell = cell_px / scale
    bins: dict[tuple[int, int], list] = {}
    for pt in points:
        bins.setdefault((int(pt[1] // cell), int(pt[2] // cell)), []).append(pt)
    out = []
    for items in bins.values():
        n = len(items)
        rep = max(items, key=lambda i: (i[3], i[0]))[0]
        out.append(Cluster(sum(i[1] for i in items) / n, sum(i[2] for i in items) / n, [i[0] for i in items], rep))
    return out


def merge_overlapping(clusters, view: View, ui: float, factor: float = 0.8, radius=None) -> list[Cluster]:
    """Junta bolhas que se sobrepõem (as maiores absorvem as vizinhas), para não haver borrões."""
    if len(clusters) > 2500:
        return clusters
    radius = radius or (lambda n: bubble_radius(n, ui))
    items = sorted(clusters, key=lambda c: -c.n)
    for _ in range(4):
        merged, taken, changed = [], set(), False
        sx = [c.x * view.scale for c in items]
        sy = [c.y * view.scale for c in items]
        for i, c in enumerate(items):
            if i in taken:
                continue
            for j in range(i + 1, len(items)):
                if j in taken:
                    continue
                d = math.hypot(sx[i] - sx[j], sy[i] - sy[j])
                if d < factor * (radius(c.n) + radius(items[j].n)):
                    o = items[j]
                    n1, n2 = c.n, o.n
                    c = Cluster((c.x * n1 + o.x * n2) / (n1 + n2), (c.y * n1 + o.y * n2) / (n1 + n2),
                                c.pks + o.pks, c.rep if c.rep >= o.rep else o.rep, 0)
                    sx[i], sy[i] = c.x * view.scale, c.y * view.scale
                    taken.add(j)
                    changed = True
            merged.append(c)
        items = sorted(merged, key=lambda c: -c.n)
        if not changed:
            break
    return items


def bubble_radius(n: int, ui: float) -> float:
    """Área proporcional ao número de fotos, com limite, para funcionar de 5 a 50 000 fotos."""
    return ui * min(30.0, 4.5 + 2.4 * math.sqrt(n))


# --------------------------------------------------------------------- desenho
def _halo_text(p: QPainter, rect: QRectF, text: str, color: QColor, halo: QColor, flags, width: float):
    p.setPen(halo)
    for dx, dy in ((-width, 0), (width, 0), (0, -width), (0, width), (-width, -width), (width, width),
                   (-width, width), (width, -width)):
        p.drawText(rect.translated(dx, dy), flags, text)
    p.setPen(color)
    p.drawText(rect, flags, text)


class LabelPlacer:
    def __init__(self, w, h):
        self.w, self.h, self.rects = w, h, []

    def reserve(self, rect: QRectF) -> None:
        self.rects.append(rect)

    def try_place(self, rect: QRectF, inside: bool = False) -> bool:
        if inside and (rect.left() < 0 or rect.right() > self.w or rect.top() < 0 or rect.bottom() > self.h):
            return False
        if rect.right() < 0 or rect.left() > self.w or rect.bottom() < 0 or rect.top() > self.h:
            return False
        if any(rect.intersects(r) for r in self.rects):
            return False
        self.rects.append(rect)
        return True


def draw_base(p: QPainter, w: int, h: int, view: View, preset: Preset, proj_name="mercator", visited=None,
              label_countries=True, ui: float = 1.0, placer: LabelPlacer | None = None) -> LabelPlacer:
    """Oceano, costa, países, países visitados e nomes dos países visitados."""
    bm = basemap(proj_name)
    z = view.zoom_level(ui)
    g = QLinearGradient(0, 0, 0, h)
    g.setColorAt(0, qcolor(preset.ocean_top))
    g.setColorAt(1, qcolor(preset.ocean_bottom))
    p.fillRect(0, 0, w, h, g)
    placer = placer or LabelPlacer(w, h)
    rect = view.world_rect(w, h)
    countries = bm.hi if (z >= HI_ZOOM and bm.hi is not None) else bm.countries
    if z >= HI_ZOOM and bm.hi is None:
        bm.preload_hi()
    visible = [c for c in countries if c.bbox.intersects(rect)]

    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    p.translate(w / 2, h / 2)
    p.scale(view.scale, view.scale)
    p.translate(-view.cx, -view.cy)

    def cosmetic(color, width):
        pen = QPen(color, width)
        pen.setCosmetic(True)
        pen.setJoinStyle(Qt.RoundJoin)
        return pen

    if z < 5.5:                                           # graticule discreto, some com o zoom
        p.setBrush(Qt.NoBrush)
        p.setPen(cosmetic(qcolor(preset.graticule), 1.0 * ui))
        p.drawPath(bm.graticule)
    step = 1 if countries is bm.hi else lod_step(view.scale)
    paths = [(c, c.path_for(step)) for c in visible]
    p.setBrush(Qt.NoBrush)
    p.setPen(cosmetic(qcolor(preset.coast, 100 if preset.dark else 130), 3.4 * ui))   # costa: a metade de fora do mar fica à vista
    for _c, path in paths:
        p.drawPath(path)
    p.setPen(Qt.NoPen)
    p.setBrush(qcolor(preset.land))
    for _c, path in paths:
        p.drawPath(path)
    if visited:
        tint = qcolor(preset.visited)
        tint.setAlpha(int(tint.alpha() * (1.0 if z <= 4 else max(0.3, 1.0 - (z - 4) * 0.25))))   # esbate-se ao aproximar
        p.setBrush(tint)
        for c, path in paths:
            if c.name in visited:
                p.drawPath(path)
    p.setBrush(Qt.NoBrush)
    p.setPen(cosmetic(qcolor(preset.border), 0.9 * ui))                                  # fronteiras discretas
    for _c, path in paths:
        p.drawPath(path)
    if z < 6.0:                                           # lagos
        p.setPen(cosmetic(qcolor(preset.coast, 120), 0.8 * ui))
        p.setBrush(qcolor(preset.ocean_bottom))
        p.drawPath(bm.lakes)
    p.restore()

    if label_countries and visited and z <= 6.2:
        draw_country_labels(p, w, h, view, preset, proj_name, visited, ui, placer, countries)
    return placer


def draw_country_labels(p, w, h, view, preset, proj_name, visited, ui, placer, countries=None):
    bm = basemap(proj_name)
    countries = countries or bm.countries
    if True:
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        f = font(11 * ui, QFont.Bold, 1.6 * ui)
        p.setFont(f)
        fm = QFontMetricsF(f)
        for c in sorted((c for c in countries if c.name in visited), key=lambda c: -c.area):
            sx, sy = view.to_screen(*c.label_pos, w, h)
            tw = fm.horizontalAdvance(c.name.upper())
            if c.bbox.width() * view.scale < tw * 0.85:
                continue                                  # o país é pequeno demais para caber o nome
            r = QRectF(sx - tw / 2, sy - fm.height() / 2, tw, fm.height())
            if r.left() < 4 * ui or r.right() > w - 4 * ui or r.top() < 2 * ui or r.bottom() > h - 2 * ui:
                continue
            if placer.try_place(r.adjusted(-4 * ui, -2 * ui, 4 * ui, 2 * ui)):
                col = qcolor(preset.label)
                col.setAlpha(210)
                _halo_text(p, r, c.name.upper(), col, qcolor(preset.land, 170), Qt.AlignCenter, 0.55 * ui)
        p.restore()


def draw_place_labels(p: QPainter, w: int, h: int, view: View, items, preset: Preset, ui: float,
                      placer: LabelPlacer, bubbles: dict | None = None) -> None:
    """items: [(nome, sx, sy, raio, chave)]. Etiqueta só os sítios onde há fotos, sem tapar as outras bolhas.
    bubbles: chave -> QRectF de cada bolha."""
    bubbles = bubbles or {}
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    f = font(12.5 * ui, QFont.Bold)
    p.setFont(f)
    fm = QFontMetricsF(f)
    for name, sx, sy, r, key in items:
        tw = fm.horizontalAdvance(name)
        others = [rc for k, rc in bubbles.items() if k != key]
        for rect in (QRectF(sx + r + 5 * ui, sy - fm.height() / 2, tw, fm.height()),
                     QRectF(sx - r - 5 * ui - tw, sy - fm.height() / 2, tw, fm.height()),
                     QRectF(sx - tw / 2, sy - r - 4 * ui - fm.height(), tw, fm.height())):
            if any(rect.intersects(o) for o in others):
                continue
            if placer.try_place(rect.adjusted(-3 * ui, -1 * ui, 3 * ui, 1 * ui), inside=True):
                _halo_text(p, rect, name, qcolor(preset.text), qcolor(preset.paper if not preset.dark else preset.ocean_top, 235),
                           Qt.AlignLeft | Qt.AlignVCenter, 0.9 * ui)
                break
    p.restore()


def draw_bubbles(p: QPainter, w: int, h: int, view: View, clusters, preset: Preset, ui: float,
                 counts: bool = True) -> None:
    """Círculos de área proporcional ao número de fotos, com halo suave, os maiores por baixo."""
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    f = font(11 * ui, QFont.Bold)
    p.setFont(f)
    for c in sorted(clusters, key=lambda c: -c.n):
        sx, sy = view.to_screen(c.x, c.y, w, h)
        r = bubble_radius(c.n, ui)
        if sx < -2.5 * r or sy < -2.5 * r or sx > w + 2.5 * r or sy > h + 2.5 * r:
            continue
        rg = QRadialGradient(sx, sy, r * 2.3)
        rg.setColorAt(0.0, qcolor(preset.accent, 90 if preset.dark else 70))
        rg.setColorAt(0.45, qcolor(preset.accent, 40 if preset.dark else 28))
        rg.setColorAt(1.0, qcolor(preset.accent, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(rg)
        p.drawEllipse(QPointF(sx, sy), r * 2.3, r * 2.3)
        fill = qcolor(preset.accent, 205)
        p.setBrush(fill)
        p.setPen(QPen(qcolor(preset.accent_edge, 230), 1.4 * ui))
        p.drawEllipse(QPointF(sx, sy), r, r)
        if counts and r >= 15 * ui:
            p.setPen(qcolor("#1a1a1a" if preset.dark else "#ffffff"))
            p.drawText(QRectF(sx - r, sy - r, 2 * r, 2 * r), Qt.AlignCenter,
                       f"{c.n:,}".replace(",", " ") if c.n < 10000 else f"{c.n // 1000}k")
    p.restore()


# ------------------------------------------------------------------- estatísticas
@dataclass
class Stats:
    photos: int
    countries: Counter
    places: list                 # [(nome, n)] por n decrescente
    n_places: int
    years: tuple[int, int] | None
    city_by_cell: dict


_STATS_CACHE: dict = {}


def compute_stats(photos, proj_name="mercator") -> Stats:
    key = (proj_name, len(photos), photos[0].pk if photos else 0, photos[-1].pk if photos else 0,
           round(sum(p.lon + p.lat for p in photos), 4))
    if key not in _STATS_CACHE:
        _STATS_CACHE.clear()
        _STATS_CACHE[key] = _compute_stats(photos, proj_name)
    return _STATS_CACHE[key]


def _compute_stats(photos, proj_name) -> Stats:
    bm = basemap(proj_name)
    cells: dict[tuple[int, int], list] = {}
    for ph in photos:
        cells.setdefault((round(ph.lon * 10), round(ph.lat * 10)), []).append(ph)   # células de 0,1° (~10 km)
    countries: Counter = Counter()
    places: Counter = Counter()
    unnamed = 0
    names = {}
    for key, items in cells.items():
        lon = sum(i.lon for i in items) / len(items)
        lat = sum(i.lat for i in items) / len(items)
        country = bm.country_at(lon, lat)
        if country:
            countries[country] += len(items)
        place = bm.place_near(lon, lat)
        names[key] = place
        if place:
            places[place] += len(items)
        else:
            unnamed += 1
    years = [_dt.datetime.fromtimestamp(p.ts).year for p in photos if p.ts > 0]
    return Stats(len(photos), countries, places.most_common(), len(places) + unnamed,
                 (min(years), max(years)) if years else None, names)


# ------------------------------------------------------------------------ cartaz
POSTER_SIZES = {
    "A4 vertical (300 dpi)": ((2480, 3508), 300),
    "A3 vertical (300 dpi)": ((3508, 4961), 300),
    "A4 horizontal (300 dpi)": ((3508, 2480), 300),
    "Fundo de ecrã Full HD (1920×1080)": ((1920, 1080), 72),
    "Fundo de ecrã 4K (3840×2160)": ((3840, 2160), 72),
    "Quadrado (3000×3000)": ((3000, 3000), 300),
}


def _fmt(n: int) -> str:
    return f"{n:,}".replace(",", " ")


def render_poster(photos, size: tuple[int, int], preset_name=DEFAULT_PRESET, title="", subtitle="",
                  focus: str = "tudo", counts: bool = True, place_names: bool = True, dpi: int = 300) -> QImage:
    """Cartaz: em formato vertical, mapa num painel com título e estatísticas; nos restantes, mapa de sangria total."""
    ensure_fonts()
    w, h = size
    preset = PRESETS[preset_name]
    trim = 0.03 if focus == "principal" else 0.0
    proj = choose_projection(photos, trim)
    bm = basemap(proj)
    stats = compute_stats(photos, proj)
    visited = set(stats.countries)
    pts = project_photos(photos, proj)

    img = QImage(w, h, QImage.Format_RGB32)
    p = QPainter(img)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
    p.fillRect(0, 0, w, h, qcolor(preset.paper))
    portrait = h > w * 1.15
    m = int(w * 0.06)
    if portrait:
        slot = QRectF(m, m + h * 0.135, w - 2 * m, h * 0.55)          # espaço máximo do painel do mapa
    else:
        slot = QRectF(0, 0, w, h)
    ui = (slot.width() / 760.0) if portrait else (max(w, h) / 1100.0)
    pw = int(slot.width())
    sh = int(slot.height())
    if proj == "equalearth":                                        # escala mundial: o mundo inteiro, sem continentes cortados
        view = View(0.5, (bm.extent[0] + bm.extent[1]) / 2, pw * 0.995)
        fill = max(pw, sh / (bm.extent[1] - bm.extent[0])) * 0.995   # sem faixas vazias se os pontos couberem
        probe = View(0.5, view.cy, fill)
        if all(abs(u - 0.5) * fill < pw / 2 * 0.9 for _, u, _v, _t in pts):
            view = probe
    else:
        view = fit_view(pts, pw, sh, pad=0.2 if not portrait else 0.14, trim=trim)
    clamp_view(view, pw, sh, bm.extent)
    ph = sh
    if portrait:                                                    # painel não mais alto do que a terra visível
        land_h = (bm.extent[1] - bm.extent[0]) * view.scale
        ph = int(max(min(sh, land_h), sh * 0.5))
        clamp_view(view, pw, ph, bm.extent)
    y_off = 0.0
    if portrait:                                                    # conteúdo em fluxo, centrado na página
        total = h * (0.135 + 0.03 + 0.225) + ph
        y_off = max(0.0, (h - 2 * m - total) / 2)
    panel = QRectF(slot.left(), slot.top() + y_off, pw, ph)

    # --- mapa
    p.save()
    clip = QPainterPath()
    rad = 0.006 * w if portrait else 0
    clip.addRoundedRect(panel, rad, rad)
    p.setClipPath(clip)
    p.translate(panel.topLeft())
    if view.zoom_level(ui) >= HI_ZOOM:
        bm.load_hi()                                                 # costa a 10m para zoom regional
    placer = draw_base(p, pw, ph, view, preset, proj, visited, False, ui)
    clusters = merge_overlapping(cluster_points(pts, view.scale, 30 * ui), view, ui)
    base_rects = list(placer.rects)
    for c in clusters:                                              # os nomes de países não ficam por baixo das bolhas
        sx, sy = view.to_screen(c.x, c.y, pw, ph)
        r = bubble_radius(c.n, ui) * 1.15
        placer.reserve(QRectF(sx - r, sy - r, 2 * r, 2 * r))
    n_reserved = len(placer.rects)
    if view.zoom_level(ui) <= 6.2:
        draw_country_labels(p, pw, ph, view, preset, proj, visited, ui, placer)
    placer.rects = base_rects + placer.rects[n_reserved:]          # as etiquetas de sítios já podem tocar nas bolhas
    draw_bubbles(p, pw, ph, view, clusters, preset, ui, counts)
    if place_names:
        by_pk = {ph_.pk: ph_ for ph_ in photos}
        labelled = []
        for c in sorted(clusters, key=lambda c: -c.n)[:14]:
            name = _cluster_name(c, by_pk, stats)
            if name and name not in {l[0] for l in labelled}:
                sx, sy = view.to_screen(c.x, c.y, pw, ph)
                labelled.append((name, sx, sy, bubble_radius(c.n, ui), id(c)))
        rects = {}
        for c in clusters:
            bx, by = view.to_screen(c.x, c.y, pw, ph)
            br = bubble_radius(c.n, ui)
            rects[id(c)] = QRectF(bx - br, by - br, 2 * br, 2 * br)
        draw_place_labels(p, pw, ph, view, labelled[:9], preset, ui, placer, rects)
    p.restore()
    if portrait:
        pen = QPen(qcolor(preset.coast, 150), max(2.0, w * 0.0007))
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(panel, rad, rad)

    # --- texto
    if portrait:
        _poster_text_portrait(p, w, h, m, panel, preset, title, subtitle, stats, y_off)
    elif title or subtitle:
        _poster_text_overlay(p, w, h, preset, title, subtitle)
    p.end()
    dpm = int(dpi / 0.0254)
    img.setDotsPerMeterX(dpm)
    img.setDotsPerMeterY(dpm)
    return img


def _cluster_name(c: Cluster, by_pk: dict, stats: Stats) -> str | None:
    """Nome do sítio com mais fotos no grupo, com '+N' se o grupo junta outros sítios."""
    names: Counter = Counter()
    for pk in c.pks:
        ph = by_pk[pk]
        place = stats.city_by_cell.get((round(ph.lon * 10), round(ph.lat * 10)))
        if place:
            names[place] += 1
    if not names:
        return None
    top = names.most_common(1)[0][0]
    return top if len(names) == 1 else f"{top} +{len(names) - 1}"


def _poster_text_portrait(p, w, h, m, panel, preset, title, subtitle, stats: Stats, y_off=0.0):
    text, muted = qcolor(preset.text), qcolor(preset.muted)
    panel = QRectF(panel)
    if title:
        p.setFont(font(w * 0.066, QFont.Bold))
        p.setPen(text)
        p.drawText(QRectF(m, m + y_off, w - 2 * m, h * 0.075), Qt.AlignLeft | Qt.AlignBottom, title)
    if subtitle:
        p.setFont(font(w * 0.0185, QFont.Normal, w * 0.004))
        p.setPen(muted)
        p.drawText(QRectF(m, m + y_off + h * 0.079, w - 2 * m, h * 0.03), Qt.AlignLeft | Qt.AlignTop, subtitle.upper())

    y0 = panel.bottom() + h * 0.03
    blocks = [(_fmt(stats.photos), "FOTOS"), (str(len(stats.countries)), "PAÍSES"), (_fmt(stats.n_places), "LOCAIS")]
    if stats.years:
        a, b = stats.years
        blocks.append((str(a) if a == b else f"{a}–{b}", "PERÍODO"))
    size = w * 0.052
    avail = w - 2 * m
    while True:                                            # reduz o tamanho até caberem lado a lado
        fm = QFontMetricsF(font(size, QFont.Light))
        widths = [fm.horizontalAdvance(v) for v, _ in blocks]
        if sum(widths) + (len(blocks) - 1) * w * 0.03 <= avail or size < w * 0.03:
            break
        size *= 0.94
    gap = (avail - sum(widths)) / max(len(blocks) - 1, 1)
    x = m
    for (value, label), bw in zip(blocks, widths):
        p.setPen(text)
        p.setFont(font(size, QFont.Light))
        p.drawText(QRectF(x, y0, bw + 4, h * 0.055), Qt.AlignLeft | Qt.AlignVCenter, value)
        p.setPen(muted)
        p.setFont(font(w * 0.0145, QFont.Bold, w * 0.0035))
        p.drawText(QRectF(x, y0 + h * 0.056, max(bw, w * 0.1), h * 0.02), Qt.AlignLeft | Qt.AlignTop, label)
        x += bw + gap
    # linha e locais mais fotografados
    ly = y0 + h * 0.092
    p.setPen(QPen(qcolor(preset.coast, 120), max(2.0, w * 0.0006)))
    p.drawLine(QPointF(m, ly), QPointF(w - m, ly))
    if stats.places:
        p.setPen(muted)
        p.setFont(font(w * 0.0145, QFont.Bold, w * 0.0035))
        p.drawText(QRectF(m, ly + h * 0.012, w - 2 * m, h * 0.02), Qt.AlignLeft | Qt.AlignTop, "MAIS FOTOGRAFADOS")
        rows = stats.places[:6]
        half = (len(rows) + 1) // 2
        colw = (w - 2 * m) / 2
        for i, (name, n) in enumerate(rows):
            x = m + (i // half) * colw
            y = ly + h * 0.038 + (i % half) * h * 0.0285
            p.setPen(text)
            p.setFont(font(w * 0.0225, QFont.Normal))
            p.drawText(QRectF(x, y, colw * 0.66, h * 0.026), Qt.AlignLeft | Qt.AlignVCenter, name)
            p.setPen(muted)
            p.drawText(QRectF(x, y, colw * 0.88, h * 0.026), Qt.AlignRight | Qt.AlignVCenter, _fmt(n))


def _poster_text_overlay(p, w, h, preset, title, subtitle):
    """Formatos horizontais/quadrados: título sobre uma sombra suave no canto inferior esquerdo."""
    s = min(w, h)
    band = QLinearGradient(0, h * 0.62, 0, h)
    band.setColorAt(0, qcolor(preset.paper, 0))
    band.setColorAt(1, qcolor(preset.paper, 215))
    p.fillRect(0, int(h * 0.62), w, h - int(h * 0.62), band)
    margin = s * 0.06
    if title:
        p.setPen(qcolor(preset.text))
        p.setFont(font(s * 0.07, QFont.Bold))
        p.drawText(QRectF(margin, h - margin - s * 0.16, w - 2 * margin, s * 0.09), Qt.AlignLeft | Qt.AlignBottom, title)
    if subtitle:
        p.setPen(qcolor(preset.muted))
        p.setFont(font(s * 0.024, QFont.Normal, s * 0.005))
        p.drawText(QRectF(margin, h - margin - s * 0.065, w - 2 * margin, s * 0.04), Qt.AlignLeft | Qt.AlignTop, subtitle.upper())
