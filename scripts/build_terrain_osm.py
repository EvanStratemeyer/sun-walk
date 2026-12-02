"""Fallback terrain: OSM buildings extruded over flat ground (no trees).

height tag, else building:levels * 3.2 m, else 4 levels. Writes to data/fallback/ unless --use
is given, in which case it replaces data/dsm.tif etc.
"""
import re
import sys

import geopandas as gpd
import numpy as np
from rasterio.features import rasterize
from rasterio.transform import from_origin

from sunwalk import terrain
from sunwalk.config import CRS, DATA, GRID_XMIN, GRID_YMAX, RES

LEVEL_H = 3.2
DEFAULT_LEVELS = 4


def parse_num(v):
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return None
    m = re.search(r"[-+]?\d*\.?\d+", str(v))
    return float(m.group()) if m else None


def building_height(row):
    h = parse_num(row.get("height"))
    if h and h > 0:
        return h
    lv = parse_num(row.get("building:levels"))
    if lv and lv > 0:
        return lv * LEVEL_H
    return DEFAULT_LEVELS * LEVEL_H


def main(use=False):
    b = gpd.read_file(DATA / "osm_buildings.gpkg").to_crs(CRS)
    b["h"] = b.apply(building_height, axis=1)
    b = b.sort_values("h")  # taller drawn last
    shape = terrain.SHAPE
    tr = from_origin(GRID_XMIN, GRID_YMAX, RES, RES)
    hgt = rasterize(((g, h) for g, h in zip(b.geometry, b.h)), out_shape=shape, transform=tr,
                    fill=0.0, dtype="float32", merge_alg=__import__("rasterio").enums.MergeAlg.replace)
    ground = 5.0  # Back Bay is flat and ~5 m above NAVD88; the absolute value is irrelevant
    dtm = np.full(shape, ground, np.float32)
    dsm = dtm + hgt
    if use:
        terrain.write_grid(terrain.DTM_PATH, dtm)
        terrain.write_grid(terrain.DSM_PATH, dsm)
        terrain.write_grid(terrain.DSM_BLD_PATH, dsm)
        terrain.SOURCE_PATH.write_text("FALLBACK: OSM buildings (height / levels*3.2 m / default 4 levels), flat ground, no trees\n")
    else:
        out = DATA / "fallback"; out.mkdir(exist_ok=True)
        terrain.write_grid(out / "dtm.tif", dtm)
        terrain.write_grid(out / "dsm.tif", dsm)
    print(f"{len(b)} buildings; tagged height {b['height'].notna().mean():.0%}, "
          f"levels {b['building:levels'].notna().mean():.0%}; max {b.h.max():.0f} m")


if __name__ == "__main__":
    main(use="--use" in sys.argv)
