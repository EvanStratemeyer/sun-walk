"""M2 sanity checks: sun fraction vs time, north vs south side of east-west streets.

usage: python -m scripts.sanity_m2 [dates...]   -> prints a report and writes out/m2_sanity.txt
"""
import os
import sys

os.environ.setdefault("MPLCONFIGDIR", "data/cache/mpl")
import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import Point

from sunwalk import sunmap
from sunwalk.config import CRS, DATA, OUT, TZ
from sunwalk.geo import bbox_xy
from sunwalk.model import ShadeModel
from sunwalk.network import KIND_PATH, KIND_SIDE, Network

STREETS = ["Commonwealth Avenue", "Boylston Street", "Newbury Street", "Beacon Street", "Marlborough Street"]


def side_labels(net: Network):
    """For sidewalk segments along the named E-W streets: +1 north side, -1 south side, 0 neither."""
    st = gpd.read_file(DATA / "osm_streets.gpkg").to_crs(CRS)
    mids = np.array([net.coords(i).mean(0) for i in range(net.n_seg)])
    walk = np.isin(net.kind, [KIND_PATH, KIND_SIDE])
    out = {}
    for name in STREETS:
        lines = list(st[st["name"] == name].geometry)
        lab = np.zeros(net.n_seg, np.int8)
        for i in np.nonzero(walk)[0]:
            c = net.coords(i)
            d = c[-1] - c[0]
            if np.hypot(*d) < 3:
                continue
            p = Point(mids[i])
            signs = []
            for ln in lines:
                dist = ln.distance(p)
                if dist > 30:
                    continue
                t = ln.project(p)
                a, b = ln.interpolate(max(0, t - 2)), ln.interpolate(min(ln.length, t + 2))
                tx, ty = b.x - a.x, b.y - a.y
                tn = np.hypot(tx, ty) or 1
                # parallel to the street?
                if abs((d[0] * tx + d[1] * ty) / (np.hypot(*d) * tn)) < 0.94:
                    continue
                q = ln.interpolate(t)
                signs.append(np.sign(p.y - q.y) if dist > 2 else 0)
            if signs and all(s > 0 for s in signs):
                lab[i] = 1
            elif signs and all(s < 0 for s in signs):
                lab[i] = -1
        out[name] = lab
    return out


def main(dates):
    model = ShadeModel()
    net = Network.load()
    x0, y0, x1, y1 = bbox_xy()
    mids = np.array([net.coords(i).mean(0) for i in range(net.n_seg)])
    inside = (mids[:, 0] > x0) & (mids[:, 0] < x1) & (mids[:, 1] > y0) & (mids[:, 1] < y1)
    L = net.length.astype(float)
    labels = side_labels(net)
    lines = []
    p = lambda s="": (print(s), lines.append(s))
    for date in dates:
        if not (sunmap.SUNMAP_DIR / f"{date}.npz").exists():
            sunmap.build(model, net, date)
        sm = sunmap.SunMap(date, net)
        p(f"== {date}  (sunset {sm.sunset:%H:%M}) — length-weighted sun fraction of walkways in the bbox")
        ts = pd.to_datetime(sm.times, unit="s", utc=True).tz_convert(TZ)
        row = []
        prev = None
        mono = True
        for k in range(0, len(ts), 3):
            f = float((sm.sun[k] * L)[inside].sum() / L[inside].sum())
            if prev is not None and f > prev + 0.005:
                mono = False
            prev = f
            row.append(f"{ts[k]:%H:%M} {f:5.1%}")
        p("   " + " | ".join(row))
        p(f"   monotone decrease toward sunset: {'YES' if mono else 'NO'}")
        early = slice(0, len(ts) // 2)
        for name, lab in labels.items():
            n, s = lab == 1, lab == -1
            if n.sum() < 5 or s.sum() < 5:
                continue
            sn = (sm.sun[:, n] * L[n]).sum(1) / L[n].sum()
            ss = (sm.sun[:, s] * L[s]).sum(1) / L[s].sum()
            p(f"   {name:20s} north side {sn.mean():5.1%} vs south side {ss.mean():5.1%} (window mean; "
              f"first hour {sn[early].mean():5.1%} vs {ss[early].mean():5.1%}; {n.sum()}/{s.sum()} segs)"
              f"  -> {'north sunnier ✔' if sn.mean() > ss.mean() else 'south sunnier ✘'}")
    OUT.mkdir(exist_ok=True)
    (OUT / "m2_sanity.txt").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main(sys.argv[1:] or ["2026-12-02", "2026-03-20", "2026-06-21", "2026-09-21"])
