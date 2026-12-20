"""Fotos sintéticas com forma de biblioteca real (nunca dados reais): uma metrópole com milhares de fotos,
outras cidades do país, viagens ao estrangeiro e uma viagem longínqua."""
import datetime as dt
import random

from iphone_fotos.gui.mapcore import Photo

CITIES = {  # nome: (lat, lon, n, sigma em graus)
    "Lisboa": (38.72, -9.14, 2200, 0.05), "Cascais": (38.70, -9.42, 260, 0.03), "Porto": (41.15, -8.61, 350, 0.04),
    "Coimbra": (40.21, -8.43, 120, 0.02), "Faro": (37.02, -7.93, 90, 0.03), "Madrid": (40.42, -3.70, 60, 0.03),
    "Barcelona": (41.39, 2.17, 80, 0.03), "Paris": (48.86, 2.35, 70, 0.03), "Londres": (51.51, -0.12, 40, 0.03),
    "Roma": (41.90, 12.50, 55, 0.02), "Tóquio": (35.68, 139.69, 45, 0.05), "Nova Iorque": (40.71, -74.0, 30, 0.04),
}


def make(names=None, seed=7):
    rnd = random.Random(seed)
    start = dt.datetime(2018, 1, 1).timestamp()
    span = dt.datetime(2024, 12, 1).timestamp() - start
    out, pk = [], 0
    for name, (lat, lon, n, sg) in CITIES.items():
        if names and name not in names:
            continue
        hotspots = [(lat + rnd.gauss(0, sg * 2), lon + rnd.gauss(0, sg * 2)) for _ in range(max(3, n // 120))]
        for _ in range(n):
            hl, ho = rnd.choice(hotspots)
            pk += 1
            out.append(Photo(pk, ho + rnd.gauss(0, sg * 0.4), hl + rnd.gauss(0, sg * 0.4), start + rnd.random() * span))
    return out
