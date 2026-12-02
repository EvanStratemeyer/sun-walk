"""Expansion pictures.

out/expand_shade.png   whole study area, sun and shade one hour before sunset on 20 March (ground raster at 2 m
                       plus every walkway segment coloured from the sun map)
out/expand_route_*.png example routes in the new neighbourhoods (same code path as POST /route)
"""
import os
import time

os.environ.setdefault("MPLCONFIGDIR", "data/cache/mpl")
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.collections import LineCollection
from matplotlib.colors import LinearSegmentedColormap

from scripts.m4_demo import render_cases
from sunwalk import area, terrain
from sunwalk.config import OUT, canopy_transmittance
from sunwalk.geo import bbox_xy, to_xy
from sunwalk.model import ShadeModel
from sunwalk.network import Network
from sunwalk.sunmap import SunMap
from sunwalk.sun import azimuth_altitude, sunset

DATE = "2026-03-20"
LABELS = {"Back Bay": (42.3505, -71.0800), "BU": (42.3510, -71.1060), "Kenmore": (42.3485, -71.0955),
          "Allston": (42.3545, -71.1300), "Lower Allston": (42.3640, -71.1250), "Coolidge Corner": (42.3420, -71.1212),
          "Brookline Village": (42.3327, -71.1167), "Fenway": (42.3430, -71.0960), "Longwood": (42.3375, -71.1050),
          "Charles River": (42.3560, -71.0950)}

PLACES = {
    "BU (Marsh Plaza)": (42.3503, -71.1054), "Coolidge Corner": (42.3420, -71.1212),
    "Allston (Harvard & Brighton Aves)": (42.3529, -71.1318), "Copley Square": (42.3499, -71.0770),
    "Brookline Village": (42.3327, -71.1167), "Kenmore Square": (42.3489, -71.0951),
    "Lower Allston (Western Ave)": (42.3627, -71.1300), "Esplanade (Hatch Shell)": (42.3568, -71.0742),
}
CASES = [
    ("mar_bu_to_coolidge", "BU (Marsh Plaza)", "Coolidge Corner", "2026-03-20", 90),
    ("mar_allston_to_copley", "Allston (Harvard & Brighton Aves)", "Copley Square", "2026-03-20", 90),
    ("jun_lowerallston_to_esplanade", "Lower Allston (Western Ave)", "Esplanade (Hatch Shell)", "2026-06-21", 120),
    ("dec_brooklinevillage_to_kenmore", "Brookline Village", "Kenmore Square", "2026-12-02", 120),
]


def shade_map():
    ss = sunset(DATE)
    t = ss - pd.Timedelta(minutes=60)
    az, alt = azimuth_altitude(t)
    model = ShadeModel()
    x0, y0, x1, y1 = bbox_xy()
    res = 2.0
    X, Y = np.meshgrid(np.arange(x0, x1, res) + res / 2, np.arange(y1, y0, -res) - res / 2)
    t1 = time.time()
    lit, _, _ = model.sun_at(X.ravel(), Y.ravel(), t)
    print(f"raster {X.size:,} rays in {time.time() - t1:.1f}s")
    lit = lit.reshape(X.shape)
    h = (model.dsm.sample(X.ravel(), Y.ravel()) - model.dtm.sample(X.ravel(), Y.ravel())).reshape(X.shape)

    net = Network.load()
    sm = SunMap(DATE, net, model)
    sun = sm.at(t)
    pct = float(np.average(sun, weights=net.length)) * 100

    fig, ax = plt.subplots(figsize=(22, 22 * (y1 - y0) / (x1 - x0) + 1.6))
    ext = (x0, x1, y0, y1)
    ax.imshow(lit, cmap=LinearSegmentedColormap.from_list("ss", ["#3b4a66", "#ffe9a8"]), vmin=0, vmax=1, extent=ext,
              interpolation="nearest")
    ax.imshow(np.ma.masked_less(np.clip(h, 0, 40), 2.5), cmap="Greys", alpha=0.55, extent=ext, vmin=-20, vmax=40,
              interpolation="nearest")
    segs = [net.coords(i) for i in range(net.n_seg)]
    col = np.where(sun[:, None] >= 0.5, [[0.98, 0.70, 0.0, 1]], [[0.30, 0.30, 0.36, 0.9]])
    ax.add_collection(LineCollection(segs, colors=col, linewidths=np.where(sun >= 0.5, 1.3, 0.7)))
    for ring in area.outline_latlng():
        r = np.array(ring)
        ox_, oy_ = to_xy(r[:, 1], r[:, 0])
        ax.plot(ox_, oy_, color="white", lw=2.2, ls="--")
    for name, (la, lo) in LABELS.items():
        px, py = to_xy(lo, la)
        ax.text(px, py, name, color="white", fontsize=15, weight="bold", ha="center", va="center",
                bbox=dict(facecolor="#1f2430", alpha=0.6, edgecolor="none", boxstyle="round,pad=0.25"))
    ax.annotate("", xy=(x0 + 250 + 200 * np.sin(np.radians(az)), y1 - 250 + 200 * np.cos(np.radians(az))),
                xytext=(x0 + 250, y1 - 250), arrowprops=dict(arrowstyle="->", color="orange", lw=4))
    ax.text(x0 + 250, y1 - 90, "to sun", color="orange", ha="center", fontsize=15, weight="bold")
    ax.set_xlim(x0, x1); ax.set_ylim(y0, y1); ax.set_aspect("equal"); ax.set_xticks([]); ax.set_yticks([])
    ax.set_title(f"Sun Walk expanded area: sun & shade {DATE} {t:%H:%M} = sunset−60 min (sunset {ss:%H:%M}; sun az {az:.0f}°, "
                 f"alt {alt:.1f}°)\nground: light = direct sun, dark blue = shade (bare trees pass "
                 f"{canopy_transmittance(t.month):.0%} per crown); grey = buildings/trees > 2.5 m; dashed = study area "
                 f"(Boston + Brookline)\nwalkways: gold = sunny ({pct:.0f}% of {net.length.sum() / 1000:.0f} km), "
                 f"dark = shady — data: {terrain.source().split('(')[0].strip()}", fontsize=15)
    plt.tight_layout()
    plt.savefig(OUT / "expand_shade.png", dpi=80)
    plt.close(fig)
    print(f"wrote out/expand_shade.png ({pct:.1f}% of walkways sunny)")


def main():
    shade_map()
    render_cases(CASES, PLACES, "expand_route_", "expand_routes.txt", weights=(0.0, 0.25, 0.5, 1.0))


if __name__ == "__main__":
    main()
