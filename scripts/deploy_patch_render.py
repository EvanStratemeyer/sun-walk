"""Before/after shade around BU's Center for Computing & Data Sciences (patched DSM vs raw 2021 LiDAR).

usage: python -m scripts.deploy_patch_render [YYYY-MM-DD HH:MM]   -> out/deploy_patch_cds.png
"""
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap

from sunwalk import terrain
from sunwalk.config import OUT, TZ
from sunwalk.geo import to_xy
from sunwalk.model import ShadeModel
from sunwalk.network import Network
from sunwalk.sun import sunset

CDS = (42.350004, -71.102972)
HALF = 330  # m


def main(argv):
    if argv:
        when = pd.Timestamp(" ".join(argv[:2])).tz_localize(TZ)
    else:
        when = pd.Timestamp("2026-03-20 15:30").tz_localize(TZ)
    cx, cy = to_xy(CDS[1], CDS[0])
    xs = np.arange(cx - HALF, cx + HALF, 1.0) + 0.5
    ys = np.arange(cy + HALF, cy - HALF, -1.0) - 0.5
    X, Y = np.meshgrid(xs, ys)
    ext = (-HALF, HALF, -HALF, HALF)
    net = Network.load()
    sel = ((np.abs(net.smp_xy[:, 0] - cx) < HALF) & (np.abs(net.smp_xy[:, 1] - cy) < HALF))
    fig, axes = plt.subplots(1, 3, figsize=(20, 7.4))
    cmap = LinearSegmentedColormap.from_list("ss", ["#3b4a66", "#ffe9a8"])
    stats = []
    vs = []
    for ax, patched in zip(axes, (False, True)):
        m = ShadeModel(patched=patched)
        v, az, alt = m.sun_at(X.ravel(), Y.ravel(), when)
        v = v.reshape(X.shape)
        vs.append(v)
        h = m.dsm_bld.sample(X.ravel(), Y.ravel()).reshape(X.shape) - m.dtm.sample(X.ravel(), Y.ravel()).reshape(X.shape)
        ax.imshow(v, cmap=cmap, vmin=0, vmax=1, extent=ext, interpolation="nearest")
        ax.imshow(np.ma.masked_less(h, 2.5), cmap="Greys", alpha=0.6, extent=ext, vmin=-20, vmax=80)
        sv, _, _ = m.sun_at(net.smp_xy[sel, 0], net.smp_xy[sel, 1], when, ground_z=net.smp_z[sel])
        stats.append(float(np.mean(sv)))
        ax.scatter(net.smp_xy[sel, 0] - cx, net.smp_xy[sel, 1] - cy, s=0.3, c="#d04020", alpha=0.25)
        ax.set_title(("Patched: OSM buildings newer than the LiDAR burned in" if patched
                      else "Before: 2021 LiDAR only") + f"\nwalkway sun in view: {100 * stats[-1]:.0f}%", fontsize=11)
        ax.annotate("CDS", (0, 0), color="crimson", fontsize=12, ha="center", va="center", weight="bold")
        ax.set_xlabel("m east of CDS"); ax.set_ylabel("m north of CDS")
    ax = axes[2]
    m = ShadeModel(patched=True)
    h = m.dsm_bld.sample(X.ravel(), Y.ravel()).reshape(X.shape) - m.dtm.sample(X.ravel(), Y.ravel()).reshape(X.shape)
    ax.imshow(np.ma.masked_less(h, 2.5) * 0 + 1, cmap="Greys", vmin=0, vmax=3, extent=ext, interpolation="nearest")
    d = vs[0] - vs[1]
    ax.imshow(np.ma.masked_less(d, 0.2), cmap=LinearSegmentedColormap.from_list("d", ["#f0a080", "#c0202a"]),
              vmin=0.2, vmax=1, extent=ext, interpolation="nearest")
    ax.set_title(f"Newly shaded by patched buildings (red)\n{100 * np.mean(d > 0.2):.1f}% of the view", fontsize=11)
    ax.annotate("CDS", (0, 0), color="black", fontsize=12, ha="center", va="center", weight="bold")
    ax.set_xlabel("m east of CDS")
    fig.suptitle(f"BU Center for Computing & Data Sciences, {when:%d %b %Y %H:%M} "
                 f"(sun az {az:.0f}°, alt {alt:.1f}°). Yellow = sun, blue = shade, grey = roofs, red dots = walkways",
                 fontsize=11)
    fig.tight_layout()
    path = OUT / "deploy_patch_cds.png"
    fig.savefig(path, dpi=110)
    print(f"{path}: walkway sun in the {2 * HALF} m view {100 * stats[0]:.1f}% -> {100 * stats[1]:.1f}% at {when}")


if __name__ == "__main__":
    main(sys.argv[1:])
