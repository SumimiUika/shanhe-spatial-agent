"""Build the standalone atlas. `--refresh-basemap` requires shapely and internet."""
import argparse
import json
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
BASE = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson/"


def refresh_basemap():
    from shapely.geometry import box, shape

    extent = box(83, 2, 141, 59)
    kinds = {"land": "land", "rivers": "rivers_lake_centerlines", "lakes": "lakes"}

    def path(coords, closed=False):
        pairs = list(coords)
        if closed:
            pairs = pairs[:-1]
        if len(pairs) < (3 if closed else 2):
            return ""
        xy = "L".join(f"{(lon-96)*34:.2f},{(42-lat)*39:.2f}" for lon, lat in pairs)
        return f"M{xy}" + ("Z" if closed else "")

    def parts(geometry, kind):
        if geometry.is_empty:
            return
        if geometry.geom_type == "Polygon" and kind != "rivers":
            yield path(geometry.exterior.coords, True)
            for ring in geometry.interiors:
                yield path(ring.coords, True)
        elif geometry.geom_type == "LineString" and kind == "rivers":
            yield path(geometry.coords)
        elif hasattr(geometry, "geoms"):
            for part in geometry.geoms:
                yield from parts(part, kind)

    data = {}
    for kind, file in kinds.items():
        with urlopen(f"{BASE}ne_50m_{file}.geojson", timeout=30) as resp:
            features = json.load(resp)["features"]
        geometries = (shape(feature["geometry"]) for feature in features if feature["geometry"])
        clipped = (geom.intersection(extent).simplify(.026, preserve_topology=True)
                   for geom in geometries if geom.intersects(extent))
        data[kind] = "".join(p for geom in clipped for p in parts(geom, kind))
        if not data[kind]:
            raise ValueError(f"No {kind} features in the basemap")
    (SRC / "basemap.js").write_text(
        "// Natural Earth v5.1.2 (public domain); cropped physical geography, 1:50m.\n"
        + "const BASEMAP = " + json.dumps(data, separators=(",", ":")) + ";\n", encoding="utf-8"
    )


def build():
    html = (SRC / "page.html").read_text(encoding="utf-8")
    for marker, file in {"CSS": "style.css", "BASEMAP": "basemap.js", "JOURNEY": "journey.js", "APP": "app.js"}.items():
        token = f"/* INSERT {marker} */"
        if html.count(token) != 1:
            raise ValueError(f"Expected exactly one {marker} marker")
        html = html.replace(token, "\n" + (SRC / file).read_text(encoding="utf-8") + "\n")
    (ROOT / "index.html").write_text(html, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh-basemap", action="store_true")
    if parser.parse_args().refresh_basemap:
        refresh_basemap()
    build()
