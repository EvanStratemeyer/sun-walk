"""Tune K so that at w = 1 detours stay under ~1.6x the shortest distance.

Random start/end pairs (400-2500 m apart; equal numbers of starts in each of five regions, ends anywhere), three dates,
two departure times. Writes data/router_k.json and out/expand_tune_k.txt (the original Back Bay run is
out/m3_tune_k.txt).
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

N_PAIRS = int(sys.argv[1]) if len(sys.argv) > 1 else 80
REGIONS = {  # rough neighbourhood boxes (lat0, lat1, lon0, lon1) for reporting where pairs start
    "Back Bay": (42.344, 42.356, -71.092, -71.068), "BU / Kenmore": (42.346, 42.356, -71.120, -71.092),
    "Allston": (42.349, 42.370, -71.140, -71.112), "N. Brookline": (42.329, 42.349, -71.140, -71.108),
}


def region(lat, lon):
    for k, (a, b, c, d) in REGIONS.items():
        if a <= lat < b and c <= lon < d:
            return k
    return "other (Fenway, Longwood, ...)"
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
    ll = lambda i: tuple(reversed(to_lonlat(*net.node_xy[i])))
    # stratified: the same number of start points in each region (end anywhere 400-2500 m away)
    node_reg = np.array([region(*ll(i)) for i in nodes])
    names = sorted(set(node_reg))
    per = int(np.ceil(N_PAIRS / len(names)))
    pairs = []
    for name in names:
        pool = nodes[node_reg == name]
        got = 0
        while got < per:
            a, b = rng.choice(pool), rng.choice(nodes)
            d = np.hypot(*(net.node_xy[a] - net.node_xy[b]))
            if 400 < d < 2500:
                pairs.append((a, b)); got += 1
    regions = pd.Series([region(*ll(a)) for a, _ in pairs]).value_counts()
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
                    rows.append(dict(region=region(*ll(a)), date=date, before=before, K=K, ratio=R["distance_m"] / S["distance_m"],
                                     sun=R["sun_pct"], sun0=S["sun_pct"], dist0=S["distance_m"]))
    df = pd.DataFrame(rows)
    df["gain"] = df.sun - df.sun0
    summ = df.groupby("K").agg(median_ratio=("ratio", "median"), p95_ratio=("ratio", lambda s: s.quantile(.95)),
                               max_ratio=("ratio", "max"), over_1p6=("ratio", lambda s: (s > 1.6).mean()),
                               mean_sun=("sun", "mean"), mean_sun_shortest=("sun0", "mean"),
                               mean_gain_pts=("gain", "mean"))
    ok = summ[summ.max_ratio <= 1.6]
    K = float(ok.index.max()) if len(ok) else 0.6
    reg = (df[df.K == K].groupby("region").agg(routes=("ratio", "size"), max_ratio=("ratio", "max"),
                                               mean_sun_shortest=("sun0", "mean"), mean_sun=("sun", "mean")).round(2))
    txt = (f"K tuning (expanded area): {len(pairs)} OD pairs x {len(DATES)} dates x 2 departures (sunset-120, sunset-60), "
           f"w=1, no detour guard\npair starts by region: {regions.to_dict()}\n"
           f"{summ.round(3).to_string()}\n\nrule: largest K with no sampled route over 1.6x  ->  K = {K}\n"
           f"(at query time the router additionally halves the effective weight if a route exceeds 1.6x; "
           f"K*w <= 0.6 is provably within 1.6x)\n"
           f"\nat K = {K}, by start region:\n{reg.to_string()}\n")
    print(txt)
    OUT.mkdir(exist_ok=True)
    (OUT / "expand_tune_k.txt").write_text(txt)
    K_PATH.write_text(json.dumps({"K": K, "summary": json.loads(summ.round(4).to_json(orient="index"))}, indent=1))


if __name__ == "__main__":
    main()
