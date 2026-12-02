"""Deploy step 1: burn buildings that are newer than the 2021 LiDAR into a patched DSM.

For every OSM building footprint with a height (`height`, or `building:levels` x 3.2 m) compare that height
with the LiDAR surface height (full DSM - DTM, so buildings the LiDAR classifier labelled as vegetation still
count as present) inside the footprint. Where the OSM height exceeds the LiDAR by more than PATCH_MARGIN over
most (>= MOST) of the footprint, the LiDAR median there is under half the OSM height, and either
  (a) the lot was essentially empty in 2021 (LiDAR median <= EMPTY_SHARE x OSM height; tall points there are
      cranes or a partial frame), or
  (b) no sizeable part of it reaches 60% of the OSM height (95th percentile < P95_SHARE x OSM height: an older,
      lower building that has since been replaced),
the building is taken to be missing or only partly built in 2021, and `ground + OSM height` is burned into both DSMs (dsm_patched.tif, dsm_bld_patched.tif).
The original LiDAR rasters are left untouched; ShadeModel loads the patched ones when present.

usage: python -m scripts.patch_buildings            -> writes rasters + out/deploy_patched_buildings.csv
"""
from __future__ import annotations

import re
import sys

import geopandas as gpd
import numpy as np
import pandas as pd
from rasterio.features import rasterize
from rasterio.transform import from_origin

from sunwalk import terrain
from sunwalk.config import CRS, DATA, GRID_XMIN, GRID_YMAX, OUT, RES

LEVEL_H = 3.2
PATCH_MARGIN = 8.0     # m: OSM height must exceed the LiDAR by more than this ...
MOST = 0.8             # ... over this fraction of the footprint
MAX_LIDAR_SHARE = 0.5  # and the LiDAR's median height there must be under half the OSM height
EMPTY_SHARE = 0.15     # (a) LiDAR median at most this share of the OSM height: an empty lot / building site
P95_SHARE = 0.6        # (b) or LiDAR 95th percentile under this share: an older low building, since replaced
# Footprints that fail both are existing towers on podiums mapped as one polygon, or `building:levels` x 3.2 m
# overestimating a tall building (One Broadway, Longwood Galleria, MIT MacGregor House, ...).
MIN_CELLS = 40         # m^2: ignore tiny footprints (kiosks, sheds)
# Tags whose `height` usually describes a spire, tower or chimney rather than the roof over the whole footprint,
# or buildings that may not exist yet.
SKIP_TYPES = {"church", "cathedral", "chapel", "construction", "roof", "bridge", "transformer_tower"}


def parse_height(v) -> float:
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return np.nan
    s = str(v).strip().lower().replace(",", ".")
    m = re.match(r"^([0-9.]+)\s*(m|ft|')?", s)
    if not m:
        return np.nan
    try:
        h = float(m.group(1))
    except ValueError:
        return np.nan
    if m.group(2) in ("ft", "'"):
        h *= 0.3048
    return h


def osm_height(row) -> tuple[float, str]:
    h = parse_height(row.get("height"))
    if np.isfinite(h) and h > 0:
        return h, "height"
    lv = parse_height(row.get("building:levels"))
    if np.isfinite(lv) and lv > 0:
        return lv * LEVEL_H, "levels"
    return np.nan, ""


def main(argv=()):
    bld = gpd.read_file(DATA / "osm_buildings.gpkg").to_crs(CRS)
    hs = [osm_height(r) for r in bld.to_dict("records")]
    bld["osm_h"] = [h for h, _ in hs]
    bld["h_src"] = [s for _, s in hs]
    cand = bld[np.isfinite(bld["osm_h"])].reset_index(drop=True)
    print(f"{len(bld):,} OSM buildings, {len(cand):,} with a height or level count")

    dsm_bld = terrain.read_grid(terrain.DSM_BLD_PATH)
    dsm = terrain.read_grid(terrain.DSM_PATH)
    dtm = terrain.read_grid(terrain.DTM_PATH)
    shape = dtm.data.shape
    tr = from_origin(GRID_XMIN, GRID_YMAX, RES, RES)
    # Larger footprints first, so a small building drawn inside a big one keeps its own cells.
    order = np.argsort(-cand.geometry.area.to_numpy())
    lab = rasterize(((cand.geometry.iloc[i], int(i) + 1) for i in order), out_shape=shape, transform=tr,
                    fill=0, dtype="int32")
    ids = lab.ravel()
    m = ids > 0
    ids = ids[m] - 1
    lid = (np.maximum(dsm.data, dsm_bld.data) - dtm.data).ravel()[m]
    ground = dtm.data.ravel()[m]
    n = np.bincount(ids, minlength=len(cand))
    excess = cand["osm_h"].to_numpy()[ids] - lid
    over = np.bincount(ids, weights=(excess > PATCH_MARGIN).astype(float), minlength=len(cand))
    frac = over / np.maximum(n, 1)
    # median LiDAR height and ground per footprint
    df = pd.DataFrame({"b": ids, "lid": lid, "g": ground})
    grp = df.groupby("b")
    med = grp.median()
    p95 = grp["lid"].quantile(0.95)
    cand["cells"] = n
    cand["frac_over"] = frac
    cand["lidar_h"] = med["lid"].reindex(range(len(cand))).to_numpy()
    cand["lidar_p95"] = p95.reindex(range(len(cand))).to_numpy()
    cand["ground"] = med["g"].reindex(range(len(cand))).to_numpy()
    sel = ((cand["cells"] >= MIN_CELLS) & (cand["frac_over"] >= MOST)
           & (cand["lidar_h"] < MAX_LIDAR_SHARE * cand["osm_h"])
           & ((cand["lidar_h"] <= EMPTY_SHARE * cand["osm_h"]) | (cand["lidar_p95"] < P95_SHARE * cand["osm_h"])))
    near = ((cand["cells"] >= MIN_CELLS) & (cand["frac_over"] >= MOST)
            & (cand["lidar_h"] < MAX_LIDAR_SHARE * cand["osm_h"]) & ~sel)
    cand[near][["id", "name", "building", "osm_h", "lidar_h", "lidar_p95", "frac_over", "cells"]].to_csv(
        OUT / "deploy_patch_rejected.csv", index=False, float_format="%.1f")
    print("rejected (existing tower + podium, or levels x 3.2 m too tall):")
    print(cand[near][["id", "name", "osm_h", "lidar_h", "lidar_p95"]].to_string(index=False))
    skipped = cand[sel & cand["building"].isin(SKIP_TYPES)]
    patch = cand[sel & ~cand["building"].isin(SKIP_TYPES)].copy()
    print(f"{int(sel.sum())} footprints where OSM exceeds LiDAR by > {PATCH_MARGIN} m over >= {MOST:.0%} of the area "
          f"and LiDAR median < {MAX_LIDAR_SHARE:.0%} of it; "
          f"{len(skipped)} skipped by type ({', '.join(sorted(set(skipped['building'])))})")

    a_bld = dsm_bld.data.copy()
    a_dsm = dsm.data.copy()
    labr = lab.ravel()
    for i, r in patch.iterrows():
        cells = np.nonzero(labr == i + 1)[0]
        top = np.float32(r["ground"] + r["osm_h"])
        a_bld.ravel()[cells] = np.maximum(a_bld.ravel()[cells], top)
        a_dsm.ravel()[cells] = np.maximum(a_dsm.ravel()[cells], top)
    terrain.write_grid(terrain.DSM_BLD_PATCHED_PATH, a_bld)
    terrain.write_grid(terrain.DSM_PATCHED_PATH, a_dsm)

    patch["lon"], patch["lat"] = zip(*[(c.x, c.y) for c in patch.geometry.to_crs(4326).centroid])
    cols = ["id", "name", "building", "osm_h", "h_src", "lidar_h", "lidar_p95", "frac_over", "cells", "lat", "lon"]
    out = patch[cols].sort_values("osm_h", ascending=False).round(
        {"osm_h": 1, "lidar_h": 1, "lidar_p95": 1, "frac_over": 2, "lat": 5, "lon": 5})
    out.to_csv(OUT / "deploy_patched_buildings.csv", index=False)
    sk = skipped[["id", "name", "building", "osm_h", "h_src", "lidar_h", "frac_over", "cells"]]
    sk.to_csv(OUT / "deploy_patch_skipped.csv", index=False, float_format="%.1f")
    print(f"patched {len(patch)} buildings, {int(patch['cells'].sum()):,} m^2 of footprint -> "
          f"{terrain.DSM_PATCHED_PATH.name}, {terrain.DSM_BLD_PATCHED_PATH.name}")
    with pd.option_context("display.width", 200, "display.max_rows", 500):
        print(out.to_string(index=False))
        if len(sk):
            print("skipped:\n" + sk.to_string(index=False))


if __name__ == "__main__":
    main(sys.argv[1:])
