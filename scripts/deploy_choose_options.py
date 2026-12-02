"""Deploy step 4: choose the sun weights behind Shortest / Some sun / Max sun from a sweep over w.

Random walks 500-3000 m apart (straight line), random days in the site data and random departures between the
window start and 20 min before sunset. For each w: mean extra distance vs shortest and mean sun gain (sunny metres
and percentage points). Writes out/deploy_options.txt.
"""
import json

import numpy as np
import pandas as pd

from scripts.build_site_data import SITE_DATA, read_day
from sunwalk.config import OUT
from sunwalk.network import KIND_INDOOR, Network
from sunwalk.router import Router

WS = [0.0, 0.1, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5, 0.75, 1.0]
N = 150


def main():
    m = json.loads((SITE_DATA / "manifest.json").read_text())
    net = Network.load()
    r = Router(net, None, K=m["router"]["K"])
    rng = np.random.default_rng(11)
    out_nodes = np.unique(np.concatenate([net.u[net.kind != KIND_INDOOR], net.v[net.kind != KIND_INDOOR]]))
    days = m["sun"]["days"]
    rows = []
    cache = {}
    while len(rows) < N * len(WS):
        a, b = rng.choice(out_nodes, 2)
        if not 500 <= np.hypot(*(net.node_xy[a] - net.node_xy[b])) <= 3000:
            continue
        e = days[int(rng.integers(len(days)))]
        if e["md"] not in cache:
            d = read_day(e["md"])
            lut = (np.arange(d["levels"] + 1) / d["levels"]).astype(np.float32)
            cache[e["md"]] = (d, np.ascontiguousarray(lut[d["q"].T]))
        d, kv = cache[e["md"]]
        utc0 = pd.Timestamp(f"2027-{e['md']}", tz="UTC").timestamp()
        kt = utc0 + d["first_s"] + np.arange(d["n"]) * d["step_s"]
        t0 = utc0 + d["first_s"] + rng.integers(0, max(1, d["sunset_s"] - d["first_s"] - 1200))
        for w in WS:
            best, sp, _ = r.route_nodes(int(a), int(b), float(t0), lambda x, y: (kt, kv), w)
            rows.append(dict(pair=len(rows) // len(WS), w=w, dist=best.dist, short=sp.dist, sun=best.sun_pct,
                             sun0=sp.sun_pct, sun_m=float(np.dot(best.lengths, best.sun_frac)),
                             sun_m0=float(np.dot(sp.lengths, sp.sun_frac)), same=best.segs == sp.segs))
    df = pd.DataFrame(rows)
    df["extra_pct"] = 100 * (df.dist / df.short - 1)
    df["gain_pts"] = 100 * (df.sun - df.sun0)
    df["gain_m"] = df.sun_m - df.sun_m0
    g = df.groupby("w").agg(extra_pct=("extra_pct", "mean"), extra_p90=("extra_pct", lambda x: np.percentile(x, 90)),
                            max_ratio=("extra_pct", "max"), sun=("sun", "mean"), gain_pts=("gain_pts", "mean"),
                            gain_m=("gain_m", "mean"), changed=("same", lambda s: 1 - s.mean()))
    g["sun"] *= 100
    g["changed"] *= 100
    gmax = g.gain_pts.max()
    g["share_of_max_gain"] = 100 * g.gain_pts / gmax
    g["gain_per_extra"] = g.gain_pts / g.extra_pct.replace(0, np.nan)
    txt = (f"{N} random walks (500-3000 m straight line), random days and departures (noon .. sunset-20 min), K={r.K}\n"
           + g.round(2).to_string() + "\n")
    (OUT / "deploy_options.txt").write_text(txt)
    print(txt)


if __name__ == "__main__":
    main()
