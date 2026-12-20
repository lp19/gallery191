"""Aspeto da aplicação (tema escuro)."""
import tempfile
from pathlib import Path

from PyQt5.QtCore import QPointF, Qt
from PyQt5.QtGui import QColor, QImage, QPainter, QPen

BG = "#1b1c1f"
PANEL = "#232427"
PANEL_2 = "#2b2c30"
BORDER = "#34363b"
TEXT = "#e8e9ec"
MUTED = "#8d9097"
ACCENT = "#0a84ff"
ACCENT_HOVER = "#2f97ff"
DANGER = "#ff453a"
OK = "#30d158"

C_BG = QColor(BG)
C_THUMB = QColor("#2f3035")
C_ACCENT = QColor(ACCENT)
C_TEXT = QColor(TEXT)
C_MUTED = QColor(MUTED)

def _make_icons() -> dict:
    """Ícones das caixas de marcação (visto / traço para o estado parcial)."""
    d = Path(tempfile.mkdtemp(prefix="iphfotos_icons_"))
    out = {}
    for name, pts in (("check", ((0.25, 0.52), (0.43, 0.70), (0.76, 0.30))), ("partial", ((0.27, 0.5), (0.73, 0.5)))):
        img = QImage(32, 32, QImage.Format_ARGB32)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(Qt.white, 3.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPolyline(*[QPointF(x * 32, y * 32) for x, y in pts])
        p.end()
        path = d / f"{name}.png"
        img.save(str(path))
        out[name] = path.as_posix()
    return out


def build_style() -> str:
    return _STYLE.replace("%CHECK%", (icons := _make_icons())["check"]).replace("%PARTIAL%", icons["partial"])


_STYLE = f"""
* {{ font-size: 13px; }}
QMainWindow, QWidget#root {{ background: {BG}; }}
QWidget {{ color: {TEXT}; }}
QLabel#title {{ font-size: 20px; font-weight: 600; }}
QLabel#h1 {{ font-size: 26px; font-weight: 600; }}
QLabel#muted, QLabel#caption {{ color: {MUTED}; }}
QLabel#caption {{ font-size: 11px; }}
QFrame#bar {{ background: {PANEL}; border: none; }}
QFrame#bar[edge="top"] {{ border-bottom: 1px solid {BORDER}; }}
QFrame#bar[edge="bottom"] {{ border-top: 1px solid {BORDER}; }}
QFrame#card {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 12px; }}
QPushButton {{ background: {PANEL_2}; border: 1px solid {BORDER}; border-radius: 7px; padding: 6px 14px; }}
QPushButton:hover {{ background: #34363b; }}
QPushButton:disabled {{ color: #5d6066; background: {PANEL}; }}
QPushButton#primary {{ background: {ACCENT}; border-color: {ACCENT}; color: white; font-weight: 600; padding: 7px 20px; }}
QPushButton#primary:hover {{ background: {ACCENT_HOVER}; }}
QPushButton#primary:disabled {{ background: #1d3b5e; border-color: #1d3b5e; color: #7f94ad; }}
QPushButton#flat {{ background: transparent; border: none; color: {ACCENT}; padding: 4px 8px; }}
QPushButton#flat:hover {{ color: {ACCENT_HOVER}; }}
QPushButton#flat:disabled {{ color: #5d6066; }}
QLineEdit {{ background: {BG}; border: 1px solid {BORDER}; border-radius: 6px; padding: 5px 8px; selection-background-color: {ACCENT}; }}
QLineEdit:focus {{ border-color: {ACCENT}; }}
QCheckBox {{ spacing: 7px; }}
QCheckBox::indicator, QTreeView::indicator {{ width: 16px; height: 16px; border-radius: 4px; border: 1px solid #5a5d64; background: {BG}; }}
QCheckBox::indicator:checked, QTreeView::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; image: url(%CHECK%); }}
QTreeView::indicator:indeterminate {{ background: {ACCENT}; border-color: {ACCENT}; image: url(%PARTIAL%); }}
QTreeView::branch:selected {{ background: #1c3a5c; }}
QTreeWidget {{ background: {PANEL}; border: none; outline: 0; }}
QTreeWidget::item {{ padding: 5px 2px; border-radius: 6px; }}
QTreeWidget::item:hover {{ background: {PANEL_2}; }}
QTreeWidget::item:selected {{ background: #1c3a5c; color: white; }}
QListView {{ background: {BG}; border: none; outline: 0; }}
QProgressBar {{ background: {PANEL_2}; border: none; border-radius: 4px; height: 8px; text-align: center; color: transparent; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 4px; }}
QPlainTextEdit {{ background: #151618; border: none; border-top: 1px solid {BORDER}; font-family: monospace; font-size: 11px; color: #b8bbc2; }}
QSplitter::handle {{ background: {BORDER}; width: 1px; }}
QSlider::groove:horizontal {{ height: 4px; background: {PANEL_2}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {TEXT}; width: 14px; margin: -5px 0; border-radius: 7px; }}
QScrollBar:vertical {{ background: transparent; width: 12px; margin: 0; }}
QScrollBar::handle:vertical {{ background: #44464c; border-radius: 5px; min-height: 30px; margin: 2px; }}
QScrollBar::handle:vertical:hover {{ background: #5a5d64; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QToolTip {{ background: {PANEL_2}; color: {TEXT}; border: 1px solid {BORDER}; padding: 4px; }}
QMessageBox, QInputDialog {{ background: {PANEL}; }}
"""
