"""Build and load the 1 m DSM / DTM rasters."""
from __future__ import annotations

import numpy as np
import rasterio
from rasterio.transform import from_origin

from .config import CRS, DATA, GRID_XMAX, GRID_XMIN, GRID_YMAX, GRID_YMIN, RES
from .shadow import Grid

SHAPE = (int(round((GRID_YMAX - GRID_YMIN) / RES)), int(round((GRID_XMAX - GRID_XMIN) / RES)))

DSM_PATH = DATA / "dsm.tif"          # ground + buildings + vegetation (default for shading)
DSM_BLD_PATH = DATA / "dsm_bld.tif"  # ground + buildings only (no trees)
DTM_PATH = DATA / "dtm.tif"
# The same DSMs with OSM buildings newer than the 2021 LiDAR burned in (scripts/patch_buildings.py).
DSM_PATCHED_PATH = DATA / "dsm_patched.tif"
DSM_BLD_PATCHED_PATH = DATA / "dsm_bld_patched.tif"
SOURCE_PATH = DATA / "terrain_source.txt"


def write_grid(path, arr):
    with rasterio.open(path, "w", driver="GTiff", height=arr.shape[0], width=arr.shape[1], count=1,
                       dtype="float32", crs=CRS, transform=from_origin(GRID_XMIN, GRID_YMAX, RES, RES),
                       compress="deflate", predictor=3, tiled=True, nodata=np.nan) as dst:
        dst.write(arr.astype(np.float32), 1)


def read_grid(path) -> Grid:
    with rasterio.open(path) as src:
        a = src.read(1).astype(np.float32)
        t = src.transform
        return Grid(a, t.c, t.f, t.a)


def fill_nearest(a: np.ndarray) -> np.ndarray:
    from scipy import ndimage
    bad = ~np.isfinite(a)
    if not bad.any():
        return a
    idx = ndimage.distance_transform_edt(bad, return_distances=False, return_indices=True)
    return a[tuple(idx)]


def dsm_path(trees: bool = True, patched: bool = True):
    """DSM to shade with: the patched one (newer buildings burned in) when it exists."""
    if patched:
        p = DSM_PATCHED_PATH if trees else DSM_BLD_PATCHED_PATH
        if p.exists():
            return p
    return DSM_PATH if trees else DSM_BLD_PATH


def load(trees: bool = True, patched: bool = True):
    """Return (dsm, dtm) Grids."""
    dsm = read_grid(dsm_path(trees, patched))
    dtm = read_grid(DTM_PATH)
    return dsm, dtm


def source() -> str:
    return SOURCE_PATH.read_text().strip() if SOURCE_PATH.exists() else "unknown"
