"""Deploy step 6: a phone-size (390 x 844 CSS px) mock of the page layout -> out/deploy_mobile_mock.png.

There is no browser in the build sandbox, so this is drawn with matplotlib, not a screenshot: the map part uses the
real walkway network, the real sun map from site/data and a real route from the same router the page runs (via
Router.route_nodes on the site's sun file); the bottom sheet mirrors site/index.html + css/app.css. No map tiles
(the page shows OpenStreetMap tiles underneath).

usage: python -m scripts.deploy_mobile_mock
"""
import json

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.collections import LineCollection
from matplotlib.patches import Circle, FancyBboxPatch
from PIL import Image

from scripts.build_site_data import SITE_DATA, read_day
from sunwalk.config import OUT, ROOT, TZ
from sunwalk.geo import to_lonlat
from sunwalk.network import Network
from sunwalk.router import Router

W, H = 390, 844
DATE, TIME = "2027-03-20", "17:00"
A, B = (42.3505, -71.1050), (42.3420, -71.1215)     # BU Marsh Plaza -> Coolidge Corner
SUN, SHADE, INK = "#f5b300", "#6b7280", "#1f2430"


def main():
    m = json.loads((SITE_DATA / "manifest.json").read_text())
    net = Network.load()
    r = Router(net, None, K=m["router"]["K"])
    md = DATE[5:]
    d = read_day(md)
    utc0 = pd.Timestamp(DATE, tz="UTC").timestamp()
    kt = utc0 + d["first_s"] + np.arange(d["n"]) * d["step_s"]
    lut = (np.arange(d["levels"] + 1) / d["levels"]).astype(np.float32)
    kv = np.ascontiguousarray(lut[d["q"].T])
    t0 = pd.Timestamp(f"{DATE} {TIME}").tz_localize(TZ).timestamp()
    src, _ = r.snap(*A)
    dst, _ = r.snap(*B)
    best, sp, _ = r.route_nodes(src, dst, t0, lambda a, b: (kt, kv), 1.0)
    sun_now = np.array([np.interp(t0, kt, kv[:, s]) for s in range(net.n_seg)])
    sunset = pd.Timestamp(utc0 + d["sunset_s"], unit="s", tz="UTC").tz_convert(TZ)

    lon, lat = to_lonlat(net.geom_xy[:, 0], net.geom_xy[:, 1])
    lon, lat = np.asarray(lon), np.asarray(lat)

    def phone(ax, planned):
        """planned=False: first open (sheet expanded, no route). True: after planning (sheet collapsed, route fitted)."""
        # map view: route bbox, padded, in a local equirectangular frame; the sheet covers the bottom 45%
        rl = np.concatenate([np.arange(net.geom_off[s], net.geom_off[s + 1]) for s in best.segs])
        sh_h = 262 if planned else 400
        clon = 0.5 * (lon[rl].min() + lon[rl].max())
        span_lon = (lon[rl].max() - lon[rl].min()) * (1.35 if planned else 2.6)
        band = (H - 80 - sh_h) / H                          # share of the screen height above the sheet
        rlat = 0.5 * (lat[rl].min() + lat[rl].max())
        clat = rlat - (sh_h + (H - 80 - sh_h) / 2 - H / 2) / (W / span_lon / np.cos(np.radians(rlat)))
        ppd_x = W / span_lon                                    # px per degree lon
        ppd_y = ppd_x / np.cos(np.radians(clat))                # px per degree lat
        X = (lon - clon) * ppd_x + W / 2
        Y = (lat - clat) * ppd_y + H / 2                        # y up

        ax.set_xlim(0, W); ax.set_ylim(0, H); ax.axis("off")
        ax.add_patch(FancyBboxPatch((0, 0), W, H, boxstyle="square,pad=0", fc="#ece8df", ec="none"))

        def segs_of(ids):
            out = []
            for s in ids:
                a, b = net.geom_off[s], net.geom_off[s + 1]
                out.append(np.c_[X[a:b], Y[a:b]])
            return out

        vis = np.nonzero((X[net.geom_off[:-1]] > -20) & (X[net.geom_off[:-1]] < W + 20) &
                         (Y[net.geom_off[:-1]] > -20) & (Y[net.geom_off[:-1]] < H + 20))[0]
        ax.add_collection(LineCollection(segs_of(vis), colors="#ffffff", linewidths=1.6, zorder=1))
        ax.add_collection(LineCollection(segs_of(vis), colors="#c9c4b8", linewidths=0.5, zorder=1))
        for lo, hi, a, lw in ((0.5, 0.75, 0.55, 1.2), (0.75, 0.9, 0.75, 1.2), (0.9, 2, 0.95, 1.4)):
            ids = vis[(sun_now[vis] >= lo) & (sun_now[vis] < hi)]
            ax.add_collection(LineCollection(segs_of(ids), colors=SUN, linewidths=lw, alpha=a, zorder=2))
        if planned:
          sh = np.concatenate([np.c_[X[net.geom_off[s]:net.geom_off[s + 1]], Y[net.geom_off[s]:net.geom_off[s + 1]]] for s in sp.segs])
          ax.plot(sh[:, 0], sh[:, 1], color="#2563eb", lw=4.5, alpha=0.28, solid_capstyle="round", zorder=3)
          rt = segs_of(best.segs)
          ax.add_collection(LineCollection(rt, colors=INK, linewidths=4.2, alpha=0.8, zorder=4))
          ax.add_collection(LineCollection(rt, colors=[SUN if v >= 0.5 else SHADE for v in best.sun_frac], linewidths=2.4, zorder=5))
        for (la, lo_), lab, col in (((A, "A", "#16a34a"), (B, "B", "#dc2626")) if planned else ()):
            px, py = (lo_ - clon) * ppd_x + W / 2, (la - clat) * ppd_y + H / 2
            ax.add_patch(Circle((px, py), 12, fc=col, ec="white", lw=1.5, zorder=6))
            ax.text(px, py, lab, color="white", ha="center", va="center", fontsize=6.5, weight="bold", zorder=7)

        def box(x, y, w, h, r, fc, ec="none", z=10, lw=0.6):
            ax.add_patch(FancyBboxPatch((x + r, y + r), w - 2 * r, h - 2 * r, boxstyle=f"round,pad={r}", fc=fc, ec=ec, lw=lw, zorder=z))

        def txt(x, y, s, size=7, z=12, **kw):
            kw.setdefault("family", "DejaVu Sans")
            ax.text(x, y, s, fontsize=size * 0.6, zorder=z, va="center", **kw)

        # top bar (status bar area ~47 px on an iPhone)
        box(10, H - 47 - 10 - 38, 120, 38, 19, "#fffffff0", z=10)
        icon = Image.open(ROOT / "site" / "icons" / "icon-192.png")
        ax.imshow(icon, extent=(20, 40, H - 47 - 10 - 29, H - 47 - 10 - 9), zorder=12)
        txt(46, H - 47 - 10 - 19, "Sun Walk", 15, weight="bold", color=INK)
        ax.add_patch(Circle((160, H - 47 - 10 - 19), 21, fc="#fffffff0", ec="none", zorder=10))
        txt(160, H - 47 - 10 - 19, "i", 17, weight="bold", ha="center", family="serif")
        txt(W - 6, H - 47 - 4, "Leaflet | © OpenStreetMap · LiDAR USGS 3DEP", 6.5, ha="right", color="#333")

        # bottom sheet
        box(0, -30, W, sh_h + 30, 18, "white", z=9)
        ax.add_patch(FancyBboxPatch((0, sh_h - 2), W, 4, boxstyle="square,pad=0", fc="#00000010", ec="none", zorder=8))
        ax.add_patch(FancyBboxPatch((W / 2 - 22, sh_h - 12), 44, 5, boxstyle="round,pad=0,rounding_size=2.5", fc="#cfd3da", ec="none", zorder=12))
        y = sh_h - 34
        txt(16, y, "Route planned in 12 ms. Tap the map to move B." if planned
            else "Tap the map to set your start, or use your location.", 13.5, color=INK)
        # result card
        y -= 22
        if not planned:
            y += 96 + 12
        if planned:
          box(14, y - 96, W - 28, 96, 12, "#fff8e6", z=11)
          extra = best.dist - sp.dist
          txt(26, y - 16, "MAX SUN", 10.5, weight="bold", color="#7a4b00")
          txt(26, y - 42, f"{round(100 * best.sun_pct)}%", 25, weight="bold", color=INK)
          txt(26 + 66, y - 45, "in sun", 11.5, color="#6b7280")
          arrive = pd.Timestamp(t0 + best.time_s, unit="s", tz="UTC").tz_convert(TZ)
          txt(26, y - 66, f"{best.dist / 1000:.2f} km · {round(best.time_s / 60)} min · arrive {arrive:%H:%M}", 12.5, color="#374151")
          ax.plot([W / 2 + 18, W / 2 + 18], [y - 8, y - 74], color="#f0dca8", lw=0.8, zorder=12)
          txt(W / 2 + 30, y - 16, "SHORTEST", 10.5, weight="bold", color="#7a4b00")
          txt(W / 2 + 30, y - 42, f"{round(100 * sp.sun_pct)}%", 25, weight="bold", color="#4b5563")
          txt(W / 2 + 30 + 66, y - 45, "in sun", 11.5, color="#6b7280")
          txt(W / 2 + 30, y - 66, f"{sp.dist / 1000:.2f} km · {round(sp.time_s / 60)} min", 12.5, color="#374151")
          txt(26, y - 86, f"+{round(extra)} m (+{round(100 * extra / sp.dist)}%) for +{round(100 * (best.sun_pct - sp.sun_pct))} points of sun", 12.5, color=INK)
        # segmented control
        y -= 96 + 12
        box(14, y - 54, W - 28, 54, 12, "#f1f2f4", z=11)
        bw = (W - 28 - 8 - 8) / 3
        for i, lab in enumerate(["Shortest", "Some sun", "Max sun"]):
            x = 18 + i * (bw + 4)
            if i == 2:
                box(x, y - 50, bw, 46, 9, SUN, z=12)
            txt(x + bw / 2, y - 27, lab, 14, weight="bold", ha="center", color=INK, z=13)
        if planned:
            return
        # buttons
        y -= 54 + 10
        box(14, y - 46, (W - 36) / 2, 46, 11, INK, z=11)
        txt(14 + (W - 36) / 4, y - 23, "◎ Use my location", 14, weight="bold", ha="center", color="white", z=13)
        box(22 + (W - 36) / 2, y - 46, (W - 36) / 2, 46, 11, "#f1f2f4", z=11)
        txt(22 + 3 * (W - 36) / 4, y - 23, "Set start on map", 14, weight="bold", ha="center", color=INK, z=13)
        # date / time
        y -= 46 + 12
        txt(16, y - 6, "Date", 12, color="#6b7280"); txt(16 + 142, y - 6, "Leave at", 12, color="#6b7280")
        box(14, y - 62, 136, 46, 10, "white", ec="#d5d8de", z=11)
        txt(24, y - 39, "Mar 20, 2027", 15, color=INK, z=13)
        box(158, y - 62, 136, 46, 10, "white", ec="#d5d8de", z=11)
        txt(168, y - 39, TIME, 15, color=INK, z=13)
        box(302, y - 62, 74, 46, 11, "#f1f2f4", z=11)
        txt(339, y - 39, "Now", 14, weight="bold", ha="center", color=INK, z=13)
        y -= 62 + 14
        txt(16, y, f"Sunset {sunset:%H:%M} · sun maps 12:00–sunset · sun {round(float(np.interp(t0, kt, d['alt'])))}° high · trees bare", 12, color="#6b7280")
        y -= 26
        box(16, y - 9, 18, 18, 3, SUN, z=11)
        txt(40, y, "Sunny walkways", 14, color=INK)
        box(302, y - 20, 74, 40, 11, "#f1f2f4", z=11)
        txt(339, y, "Clear", 14, weight="bold", ha="center", color=INK, z=13)

    fig = plt.figure(figsize=(2 * W / 100 + 0.4, H / 100), dpi=300)
    fig.patch.set_facecolor("white")
    phone(fig.add_axes([0, 0, W / (2 * W + 40), 1]), False)
    phone(fig.add_axes([(W + 40) / (2 * W + 40), 0, W / (2 * W + 40), 1]), True)
    path = OUT / "deploy_mobile_mock.png"
    fig.savefig(path, dpi=300 * 1.0)
    print(f"{path}: route {best.dist:.0f} m {100 * best.sun_pct:.0f}% sun vs shortest {sp.dist:.0f} m {100 * sp.sun_pct:.0f}%")


if __name__ == "__main__":
    main()
