"""M2 picture: sun map small multiples over the sunset window. usage: python -m scripts.m2_render [date]"""
import os
import sys

os.environ.setdefault("MPLCONFIGDIR", "data/cache/mpl")
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.collections import LineCollection

from sunwalk.config import OUT, TZ
from sunwalk.geo import bbox_xy
from sunwalk.network import Network
from sunwalk.sunmap import SunMap

date = sys.argv[1] if len(sys.argv) > 1 else "2026-12-02"
net = Network.load()
sm = SunMap(date, net)
segs = [net.coords(i) for i in range(net.n_seg)]
x0, y0, x1, y1 = bbox_xy()
ks = [0, 6, 12, 18, 21, 24]
fig, axs = plt.subplots(2, 3, figsize=(18, 9.5))
cmap = matplotlib.colors.LinearSegmentedColormap.from_list("s", ["#5b6170", "#ffb000"])
for ax, k in zip(axs.ravel(), ks):
    t = pd.Timestamp(sm.times[k], unit="s", tz="UTC").tz_convert(TZ)
    s = sm.sun[k]
    ax.set_facecolor("#1d2230")
    ax.add_collection(LineCollection(segs, colors=cmap(s), linewidths=0.5 + 1.5 * s))
    ax.set_xlim(x0, x1); ax.set_ylim(y0, y1); ax.set_aspect("equal"); ax.set_xticks([]); ax.set_yticks([])
    mins = int(round((sm.sunset - t).total_seconds() / 60))
    ax.set_title(f"{t:%H:%M} (sunset −{mins} min): {np.average(s, weights=net.length):.0%} sun")
fig.suptitle(f"Sun map {date}: direct-sun fraction per ~10 m walkway segment (gold = sun)", fontsize=14)
plt.tight_layout()
plt.savefig(OUT / f"m2_sunmap_{date}.png", dpi=90)
print("wrote", OUT / f"m2_sunmap_{date}.png")
