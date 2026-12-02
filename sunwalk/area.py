"""Study-area outline: (Boston + Brookline) inside the bbox, as used to clip the walk network."""
from __future__ import annotations

import json
from functools import lru_cache

from .config import BBOX, DATA

AREA_PATH = DATA / "study_area.geojson"


def build() -> dict:
    """Make data/study_area.geojson from data/osm_towns.gpkg (written by scripts/fetch_osm.py)."""
    import geopandas as gpd
    from shapely.geometry import box, mapping
    from shapely.ops import unary_union

    towns = gpd.read_file(DATA / "osm_towns.gpkg")
    poly = unary_union(list(towns.geometry)).intersection(
        box(BBOX["west"], BBOX["south"], BBOX["east"], BBOX["north"]))
    poly = poly.simplify(0.0001)
    gj = {"type": "Feature", "properties": {"towns": sorted(towns["name"])}, "geometry": mapping(poly)}
    AREA_PATH.write_text(json.dumps(gj, separators=(",", ":")))
    return gj


@lru_cache(maxsize=1)
def outline_latlng() -> list:
    """Outer rings as [[lat, lon], ...] lists for Leaflet (falls back to the bbox rectangle)."""
    if not AREA_PATH.exists():
        try:
            build()
        except Exception:
            b = BBOX
            return [[[b["south"], b["west"]], [b["south"], b["east"]], [b["north"], b["east"]], [b["north"], b["west"]]]]
    g = json.loads(AREA_PATH.read_text())["geometry"]
    polys = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
    return [[[round(lat, 5), round(lon, 5)] for lon, lat in p[0]] for p in polys]
