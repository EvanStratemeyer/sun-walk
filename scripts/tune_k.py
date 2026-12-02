"""M3: tune K so that at w = 1 detours stay under ~1.6x the shortest distance.

Random start/end pairs (400-1800 m apart, inside the bbox), three dates, two departure times.
Writes data/router_k.json and out/m3_tune_k.txt.
"""
import json
import sys

import numpy as np
import pandas as pd

from sunwalk.config import OUT
from sunwalk.geo import bbox_xy, to_lonlat
from sunwalk.model import ShadeModel
from sunwalk.network import Network
from sunwalk.router import K_PATH, Router
from sunwalk.sun import sunset

N_PAIRS = int(sys.argv[1]) if len(sys.argv) > 1 else 60
KS = [0.6, 1, 2, 4, 8, 12, 20, 30, 50]
DATES = ["2026-12-02", "2026-03-20", "2026-06-21"]


def main():
    net = Network.load()
    model = ShadeModel()
    r = Router(net, model)
    rng = np.random.default_rng(7)
    x0, y0, x1, y1 = bbox_xy()
    nodes = np.nonzero((net.node_xy[:, 0] > x0) & (net.node_xy[:, 0] < x1) &
                       (net.node_xy[:, 1] > y0) & (net.node_xy[:, 1] < y1))[0]
    pairs = []
    while len(pairs) < N_PAIRS:
        a, b = rng.choice(nodes, 2)
        d = np.hypot(*(net.node_xy[a] - net.node_xy[b]))
        if 400 < d < 1800:
            pairs.append((a, b))
    ll = lambda i: tuple(reversed(to_lonlat(*net.node_xy[i])))
    rows = []
    for date in DATES:
        ss = sunset(date)
        for before in (120, 60):
            dep = (ss - pd.Timedelta(minutes=before)).strftime("%H:%M")
            for a, b in pairs:
                for K in KS:
                    r.K = K
                    res = r.route(ll(a), ll(b), date, dep, 1.0, max_detour=99)
                    R, S = res["route"], res["shortest"]
                    rows.append(dict(date=date, before=before, K=K, ratio=R["distance_m"] / S["distance_m"],
                                     sun=R["sun_pct"], sun0=S["sun_pct"], dist0=S["distance_m"]))
    df = pd.DataFrame(rows)
    df["gain"] = df.sun - df.sun0
    summ = df.groupby("K").agg(median_ratio=("ratio", "median"), p95_ratio=("ratio", lambda s: s.quantile(.95)),
                               max_ratio=("ratio", "max"), over_1p6=("ratio", lambda s: (s > 1.6).mean()),
                               mean_sun=("sun", "mean"), mean_sun_shortest=("sun0", "mean"),
                               mean_gain_pts=("gain", "mean"))
    ok = summ[summ.max_ratio <= 1.6]
    K = float(ok.index.max()) if len(ok) else 0.6
    txt = (f"K tuning: {len(pairs)} OD pairs x {len(DATES)} dates x 2 departures (sunset-120, sunset-60), w=1, no detour guard\n"
           f"{summ.round(3).to_string()}\n\nrule: largest K with no sampled route over 1.6x  ->  K = {K}\n"
           f"(at query time the router additionally halves the effective weight if a route exceeds 1.6x; "
           f"K*w <= 0.6 is provably within 1.6x)\n")
    print(txt)
    OUT.mkdir(exist_ok=True)
    (OUT / "m3_tune_k.txt").write_text(txt)
    K_PATH.write_text(json.dumps({"K": K, "summary": json.loads(summ.round(4).to_json(orient="index"))}, indent=1))


if __name__ == "__main__":
    main()
