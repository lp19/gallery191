"""Gera os dados do mapa offline em iphone_fotos/resources/ a partir do Natural Earth (domínio público).

    python tools/build_basemap.py DIR

DIR deve conter (https://github.com/nvkelso/natural-earth-vector, pasta geojson):
  ne_50m_admin_0_countries.geojson  ne_10m_admin_0_countries.geojson
  ne_50m_lakes.geojson              ne_10m_populated_places_simple.geojson   (ou ne_10m_populated_places)
Produz basemap.json.gz (mundo, 50m + lagos + localidades) e basemap_hi.json.gz (países a 10m, para zoom regional)."""
import gzip
import json
import sys
from pathlib import Path

RES = Path(__file__).resolve().parent.parent / "iphone_fotos" / "resources"


def rnd(ring, nd=3):
    out, last = [], None
    for lon, lat in ring:
        pt = (round(lon, nd), round(lat, nd))
        if pt != last:
            out.append(pt)
            last = pt
    return out if len(out) >= 4 else None


def polys(geom):
    return geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]


def shapes(geom):
    out = []
    for poly in polys(geom):
        rings = [r for r in (rnd(r) for r in poly) if r]
        if rings:
            out.append(rings)
    return out


def countries(path):
    out = []
    for f in json.load(open(path, encoding="utf-8"))["features"]:
        pr = f["properties"]
        name = pr.get("NAME_PT") or pr.get("NAME")
        if pr.get("NAME") == "Antarctica":
            continue                                  # em Mercator ocupa o fundo todo
        sh = shapes(f["geometry"])
        if sh:
            out.append({"n": name, "p": sh})
    return out


def dump(obj, path):
    with gzip.open(path, "wt", encoding="utf-8", compresslevel=9) as f:
        json.dump(obj, f, separators=(",", ":"), ensure_ascii=False)
    print(f"{path.name}: {path.stat().st_size // 1024} KB")


def main(src):
    src = Path(src)
    places_file = next(p for p in (src / "ne_10m_populated_places_simple.geojson", src / "ne_10m_populated_places.geojson")
                       if p.exists())
    cities = []
    for f in json.load(open(places_file, encoding="utf-8"))["features"]:
        pr = {k.lower(): v for k, v in f["properties"].items()}
        lon, lat = f["geometry"]["coordinates"][:2]
        pop = int(pr.get("pop_max") or pr.get("pop_min") or 0)
        cities.append([pr.get("name_pt") or pr.get("name"), round(lon, 3), round(lat, 3), pop])
    cities.sort(key=lambda c: -c[3])
    lakes = []
    for f in json.load(open(src / "ne_50m_lakes.geojson", encoding="utf-8"))["features"]:
        lakes.extend(shapes(f["geometry"]))
    RES.mkdir(parents=True, exist_ok=True)
    dump({"countries": countries(src / "ne_50m_admin_0_countries.geojson"), "lakes": lakes, "cities": cities},
         RES / "basemap.json.gz")
    dump({"countries": countries(src / "ne_10m_admin_0_countries.geojson")}, RES / "basemap_hi.json.gz")


if __name__ == "__main__":
    main(sys.argv[1])
