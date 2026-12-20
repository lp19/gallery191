"""Gera previews/ com cartazes sintéticos, para rever o desenho (nunca usar fotos reais aqui)."""
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from PyQt5.QtGui import QGuiApplication

app = QGuiApplication([])
import synth_photos
from iphone_fotos.gui import mapcore as mc

out = Path(__file__).resolve().parent.parent / "previews"
out.mkdir(exist_ok=True)
scale = float(sys.argv[1]) if len(sys.argv) > 1 else 0.4          # fração do tamanho real, para rever depressa
cases = {
    "mundo": (synth_photos.make(), "A4 vertical (300 dpi)", dict()),
    "portugal": (synth_photos.make({"Lisboa", "Cascais", "Porto", "Coimbra", "Faro"}), "A4 vertical (300 dpi)", dict()),
    "tres_fotos": (synth_photos.make({"Lisboa"})[:3], "A4 vertical (300 dpi)", dict()),
    "ecra": (synth_photos.make(), "Fundo de ecrã Full HD (1920×1080)", dict(title="")),
}
for name, (photos, fmt, kw) in cases.items():
    size, dpi = mc.POSTER_SIZES[fmt]
    for preset in mc.PRESETS:
        t = time.time()
        img = mc.render_poster(photos, (int(size[0] * scale), int(size[1] * scale)), preset,
                               kw.get("title", "As minhas fotos pelo mundo"), "Dados de exemplo", dpi=dpi)
        f = out / f"{name}_{preset.lower()}.jpg"
        img.save(str(f), "JPEG", 92)
        print(f.name, f"{time.time() - t:.1f}s")
