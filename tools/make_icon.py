"""Gera o ícone do gallery191 (resources/icon.png e packaging/gallery191.ico) a partir do tipo de letra Lato."""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PyQt5.QtCore import QRectF, Qt
from PyQt5.QtGui import QColor, QFont, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath, QPen


def draw(size: int = 1024) -> QImage:
    from iphone_fotos.gui.mapcore import ensure_fonts
    family = ensure_fonts()
    img = QImage(size, size, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
    s = size
    body = QRectF(s * 0.04, s * 0.04, s * 0.92, s * 0.92)
    g = QLinearGradient(0, body.top(), 0, body.bottom())
    g.setColorAt(0, QColor("#3aa0ff"))
    g.setColorAt(1, QColor("#0b4fb5"))
    p.setPen(Qt.NoPen)
    p.setBrush(g)
    p.drawRoundedRect(body, s * 0.22, s * 0.22)
    # brilho suave no topo
    gl = QLinearGradient(0, body.top(), 0, body.center().y())
    gl.setColorAt(0, QColor(255, 255, 255, 70))
    gl.setColorAt(1, QColor(255, 255, 255, 0))
    clip = QPainterPath()
    clip.addRoundedRect(body, s * 0.22, s * 0.22)
    p.setClipPath(clip)
    p.setBrush(gl)
    p.drawRect(body.adjusted(0, 0, 0, -body.height() / 2))
    p.setClipping(False)
    # "191"
    f = QFont(family)
    f.setBold(True)
    f.setPixelSize(int(s * 0.46))
    f.setLetterSpacing(QFont.AbsoluteSpacing, -s * 0.012)
    p.setFont(f)
    text = QRectF(body.left(), body.top() + s * 0.12, body.width(), body.height() * 0.62)
    p.setPen(QColor(0, 0, 0, 60))
    p.drawText(text.translated(0, s * 0.012), Qt.AlignCenter, "191")
    p.setPen(QColor("#ffffff"))
    p.drawText(text, Qt.AlignCenter, "191")
    # três "bolhas" de fotos por baixo, como no mapa
    p.setPen(Qt.NoPen)
    r = s * 0.034
    for i, a in enumerate((255, 255, 255)):
        cx = s * (0.5 + (i - 1) * 0.12)
        p.setBrush(QColor("#ffc233") if i == 1 else QColor(255, 255, 255, 235))
        p.drawEllipse(QRectF(cx - r, s * 0.74 - r, 2 * r, 2 * r))
    p.end()
    return img


def main():
    app = QGuiApplication([])
    img = draw()
    out = ROOT / "iphone_fotos" / "resources"
    img.scaled(512, 512, Qt.KeepAspectRatio, Qt.SmoothTransformation).save(str(out / "icon.png"))
    from PIL import Image
    big = Image.open(out / "icon.png").convert("RGBA")
    big.save(ROOT / "packaging" / "gallery191.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("ok")


if __name__ == "__main__":
    main()
