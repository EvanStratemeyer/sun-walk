"""M1 output: sun/shade map of Back Bay for a date at N minutes before sunset.

Writes out/m1_backbay_shade.png and out/m1_backbay_shade.html.
usage: python -m scripts.m1_render [YYYY-MM-DD] [minutes_before_sunset]
"""
import datetime as dt
import json
import os
import sys
import time

os.environ.setdefault("MPLCONFIGDIR", "data/cache/mpl")
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import osmnx as ox
import pandas as pd
from matplotlib.collections import LineCollection
from matplotlib.colors import ListedColormap
from shapely.ops import substring

from sunwalk import terrain
from sunwalk.config import CRS, DATA, OUT
from sunwalk.geo import bbox_xy, sample_line, to_lonlat
from sunwalk.model import ShadeModel
from sunwalk.shadow import Grid
from sunwalk.config import canopy_transmittance
from sunwalk.sun import azimuth_altitude, sunset


def main():
    date = sys.argv[1] if len(sys.argv) > 1 else dt.date.today().isoformat()
    before = int(sys.argv[2]) if len(sys.argv) > 2 else 60
    ss = sunset(date)
    t = ss - pd.Timedelta(minutes=before)
    az, alt = azimuth_altitude(t)
    print(f"{date}: sunset {ss:%H:%M:%S}, map time {t:%H:%M}, sun az {az:.1f} alt {alt:.2f}")

    model = ShadeModel()
    dsm, dtm = model.dsm, model.dtm
    ct = canopy_transmittance(t.month)
    x0, y0, x1, y1 = bbox_xy()
    # crop a view window over the study bbox for the raster image
    c0, c1 = int((x0 - dsm.xmin) / dsm.res), int((x1 - dsm.xmin) / dsm.res)
    r0, r1 = int((dsm.ymax - y1) / dsm.res), int((dsm.ymax - y0) / dsm.res)
    t0 = time.time()
    view = Grid(dsm.data[r0:r1, c0:c1], dsm.xmin + c0, dsm.ymax - r0, dsm.res)
    X, Y = view.cell_centers()
    lit, _, _ = model.sun_at(X.ravel(), Y.ravel(), t)
    lit = lit.reshape(X.shape)
    print(f"raster: {lit.size:,} cells in {time.time() - t0:.1f}s; mean direct sun on ground {lit.mean():.1%}")

    # streets: every walkable way, split into ~10 m pieces, sampled every 2 m
    G = ox.project_graph(ox.load_graphml(DATA / "osm_walk.graphml"), to_crs=CRS)
    edges = ox.graph_to_gdfs(ox.convert.to_undirected(G), nodes=False)
    pieces, fr = [], []
    allx, ally, owner = [], [], []
    for geom in edges.geometry:
        n = max(1, int(round(geom.length / 10)))
        for i in range(n):
            p = substring(geom, geom.length * i / n, geom.length * (i + 1) / n)
            xs, ys = sample_line(p, 2.0)
            allx.append(xs); ally.append(ys); owner.append(np.full(len(xs), len(pieces)))
            pieces.append(p)
    allx, ally, owner = map(np.concatenate, (allx, ally, owner))
    v, _, _ = model.sun_at(allx, ally, t)
    sun = np.bincount(owner, weights=v, minlength=len(pieces)) / np.bincount(owner, minlength=len(pieces))
    inside = np.array([(x0 <= p.centroid.x <= x1) and (y0 <= p.centroid.y <= y1) for p in pieces])
    lens = np.array([p.length for p in pieces])
    pct = (sun * lens)[inside].sum() / lens[inside].sum()
    print(f"walkways: {len(pieces):,} pieces, {pct:.1%} of walkable length in sun")

    # ---- PNG
    h = np.clip(view.data - dtm.data[r0:r1, c0:c1], 0, 40)
    fig, ax = plt.subplots(figsize=(14, 9.5))
    ext = (view.xmin, view.xmax, view.ymin, view.ymax)
    from matplotlib.colors import LinearSegmentedColormap
    ax.imshow(lit, cmap=LinearSegmentedColormap.from_list("ss", ["#3b4a66", "#ffe9a8"]), vmin=0, vmax=1, extent=ext, interpolation="nearest")
    ax.imshow(np.ma.masked_less(h, 2.5), cmap="Greys", alpha=0.55, extent=ext, vmin=-20, vmax=40)
    segs = [np.asarray(p.coords) for p in pieces]
    lc = LineCollection(segs, colors=np.where(sun[:, None] >= 0.5, [[0.98, 0.70, 0.0, 1]], [[0.35, 0.35, 0.40, 1]]),
                        linewidths=1.4)
    ax.add_collection(lc)
    ax.set_xlim(x0, x1); ax.set_ylim(y0, y1); ax.set_aspect("equal")
    # sun direction arrow
    ax.annotate("", xy=(x0 + 120 + 90 * np.sin(np.radians(az)), y1 - 120 + 90 * np.cos(np.radians(az))),
                xytext=(x0 + 120, y1 - 120), arrowprops=dict(arrowstyle="->", color="orange", lw=3))
    ax.text(x0 + 120, y1 - 40, "to sun", color="orange", ha="center", fontsize=11, weight="bold")
    ax.set_title(f"Back Bay sun & shade — {date} {t:%H:%M} (sunset {ss:%H:%M}, sun az {az:.0f}°, alt {alt:.1f}°)\n"
                 f"ground: light = sun, dark blue = shade (bare trees pass {ct:.0%} per crown); grey = buildings/trees > 2.5 m\n"
                 f"walkways: gold = sunny ({pct:.0%} of length), grey = shady  —  data: {terrain.source().split('(')[0].strip()}",
                 fontsize=11)
    ax.set_xticks([]); ax.set_yticks([])
    plt.tight_layout()
    OUT.mkdir(exist_ok=True)
    plt.savefig(OUT / "m1_backbay_shade.png", dpi=110)
    print("wrote", OUT / "m1_backbay_shade.png")

    # ---- HTML (Leaflet, vendored, OSM tiles)
    feats = []
    for p, s in zip(pieces, sun):
        lon, lat = to_lonlat(*np.asarray(p.coords).T)
        feats.append({"type": "Feature", "properties": {"sun": round(float(s), 2)},
                      "geometry": {"type": "LineString", "coordinates": [[round(a, 6), round(b, 6)] for a, b in zip(lon, lat)]}})
    gj = json.dumps({"type": "FeatureCollection", "features": feats}, separators=(",", ":"))
    html = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Sun Walk M1 — {date} {t:%H:%M}</title>
<link rel="stylesheet" href="../static/vendor/leaflet/leaflet.css"><script src="../static/vendor/leaflet/leaflet.js"></script>
<style>html,body,#map{{height:100%;margin:0}} .box{{position:absolute;z-index:1000;top:10px;right:10px;background:#fff;padding:8px 12px;font:14px sans-serif;border-radius:6px;box-shadow:0 1px 4px #0004}}</style>
</head><body><div id="map"></div><div class="box"><b>{date} {t:%H:%M}</b> (sunset {ss:%H:%M})<br>sun az {az:.0f}°, alt {alt:.1f}°<br>
<span style="color:#f5b300">■</span> sunny &nbsp; <span style="color:#555">■</span> shady<br>{pct:.0%} of walkways in sun</div>
<script>
const map = L.map('map').setView([42.350, -71.080], 16);
L.tileLayer('https://tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png', {{maxZoom: 19, attribution: '&copy; OpenStreetMap contributors'}}).addTo(map);
const data = {gj};
L.geoJSON(data, {{style: f => ({{color: f.properties.sun >= 0.5 ? '#f5b300' : '#555', weight: 4, opacity: 0.9}})}}).addTo(map);
</script></body></html>"""
    (OUT / "m1_backbay_shade.html").write_text(html)
    print("wrote", OUT / "m1_backbay_shade.html")


if __name__ == "__main__":
    main()
