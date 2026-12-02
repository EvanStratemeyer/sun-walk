"""Build DSM/DTM from USGS 3DEP LiDAR (MA_CentralEastern_1_2021, EPT on AWS).

Streams octree nodes, reprojects EPSG:3857 -> EPSG:6348 and bins into 1 m grids with numba.
"""
import io
import time
from concurrent.futures import ThreadPoolExecutor

import laspy
import numpy as np
from numba import njit
from pyproj import Transformer

from sunwalk import terrain
from sunwalk.config import CRS, DATA, GRID_XMAX, GRID_XMIN, GRID_YMAX, GRID_YMIN, RES
from sunwalk.ept import BASE, _get, list_nodes

DATASET = "MA_CentralEastern_1_2021"
CACHE = DATA / "cache" / "ept"
SURFACE_CLASSES = np.array([2, 3, 4, 5, 6, 9, 17], dtype=np.uint8)  # ground, veg, building, water, bridge
VEG = (3, 4, 5)
NR, NC = terrain.SHAPE


@njit(cache=True)
def accumulate(r, c, z, cls, dsm, bld, gsum, gcnt, brg):
    for i in range(r.shape[0]):
        ri, ci, k = r[i], c[i], cls[i]
        if ri < 0 or ri >= dsm.shape[0] or ci < 0 or ci >= dsm.shape[1]:
            continue
        zi = z[i]
        if k == 2:
            gsum[ri, ci] += zi
            gcnt[ri, ci] += 1
        if k == 17 and zi > brg[ri, ci]:
            brg[ri, ci] = zi
        if k == 2 or k == 3 or k == 4 or k == 5 or k == 6 or k == 9 or k == 17:
            if zi > dsm[ri, ci]:
                dsm[ri, ci] = zi
        if k == 2 or k == 6 or k == 9 or k == 17:
            if zi > bld[ri, ci]:
                bld[ri, ci] = zi


def main():
    t0 = time.time()
    to3857 = Transformer.from_crs(CRS, 3857, always_xy=True)
    to_utm = Transformer.from_crs(3857, CRS, always_xy=True)
    xs, ys = to3857.transform([GRID_XMIN, GRID_XMAX, GRID_XMIN, GRID_XMAX],
                              [GRID_YMIN, GRID_YMIN, GRID_YMAX, GRID_YMAX])
    q = (min(xs) - 5, min(ys) - 5, max(xs) + 5, max(ys) + 5)
    meta, nodes = list_nodes(DATASET, q, CACHE)
    print(f"{len(nodes)} nodes, {sum(c for _, c in nodes):,} points", flush=True)

    dsm = np.full((NR, NC), -np.inf, np.float32)
    bld = np.full((NR, NC), -np.inf, np.float32)
    gsum = np.zeros((NR, NC), np.float64)
    gcnt = np.zeros((NR, NC), np.int32)
    brg = np.full((NR, NC), -np.inf, np.float32)  # bridge decks: walking surface where present

    def fetch(item):
        k, _ = item
        return _get(f"{BASE}/{DATASET}/ept-data/{k}.laz", CACHE / "data" / f"{k}.laz")

    n_pts = 0
    with ThreadPoolExecutor(16) as ex:
        for i, raw in enumerate(ex.map(fetch, nodes)):
            las = laspy.read(io.BytesIO(raw))
            x, y = np.asarray(las.x), np.asarray(las.y)
            m = (x >= q[0]) & (x <= q[2]) & (y >= q[1]) & (y <= q[3])
            if not m.any():
                continue
            ux, uy = to_utm.transform(x[m], y[m])
            c = np.floor((ux - GRID_XMIN) / RES).astype(np.int64)
            r = np.floor((GRID_YMAX - uy) / RES).astype(np.int64)
            z = np.asarray(las.z)[m].astype(np.float32)
            cls = np.asarray(las.classification)[m].astype(np.uint8)
            accumulate(r, c, z, cls, dsm, bld, gsum, gcnt, brg)
            n_pts += int(m.sum())
            if (i + 1) % 250 == 0:
                print(f"  {i + 1}/{len(nodes)} nodes, {n_pts:,} pts, {time.time() - t0:.0f}s", flush=True)

    print(f"binned {n_pts:,} points in {time.time() - t0:.0f}s", flush=True)
    dtm = np.where(gcnt > 0, gsum / np.maximum(gcnt, 1), np.nan).astype(np.float32)
    from scipy import ndimage as ndi
    brg = np.where(np.isfinite(brg), brg, ndi.maximum_filter(brg, 3))  # close 1-cell gaps in decks
    dtm = np.where(np.isfinite(brg), brg, dtm).astype(np.float32)
    print(f"bridge-deck cells {np.isfinite(brg).sum():,}", flush=True)
    print(f"ground coverage {np.mean(gcnt > 0):.1%}", flush=True)
    dtm = terrain.fill_nearest(dtm)
    from scipy import ndimage
    dtm = ndimage.uniform_filter(dtm, 3).astype(np.float32)  # light smoothing of ground noise
    for name, a in (("dsm", dsm), ("bld", bld)):
        a[~np.isfinite(a)] = np.nan
        print(f"{name} coverage {np.mean(np.isfinite(a)):.1%}", flush=True)
    dsm = np.maximum(terrain.fill_nearest(dsm), dtm)
    bld = np.maximum(terrain.fill_nearest(bld), dtm)
    terrain.write_grid(terrain.DTM_PATH, dtm)
    terrain.write_grid(terrain.DSM_PATH, dsm)
    terrain.write_grid(terrain.DSM_BLD_PATH, bld)
    terrain.SOURCE_PATH.write_text(f"USGS 3DEP LiDAR {DATASET} (EPT, s3://usgs-lidar-public)\n")
    h = dsm - dtm
    print(f"DTM range {np.nanmin(dtm):.1f}..{np.nanmax(dtm):.1f} m; max height above ground {np.nanmax(h):.1f} m; "
          f"done in {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
