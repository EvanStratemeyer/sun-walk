"""Router speed: the original pure-Python router (git commit 3668171, loaded from git) vs the numba router.

Random start/end pairs whose shortest walking route is 2.8-3.2 km ("3 km") or 1.0-1.5 km, at w = 0.5 and 1,
on 20 Mar at sunset-90 (inside the precomputed window). Writes out/expand_router_speed.txt.

usage: python -m scripts.bench_router [N_PAIRS]
"""
import importlib.util
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import pandas as pd

from sunwalk.config import OUT, ROOT
from sunwalk.geo import to_lonlat
from sunwalk.model import ShadeModel
from sunwalk.network import Network
from sunwalk.router import Router
from sunwalk.sun import sunset

OLD_COMMIT = "3668171"


def load_old_router():
    src = subprocess.run(["git", "show", f"{OLD_COMMIT}:sunwalk/router.py"], cwd=ROOT, capture_output=True,
                         text=True, check=True).stdout
    path = Path(tempfile.mkdtemp()) / "router_v1.py"
    path.write_text(src)
    spec = importlib.util.spec_from_file_location("sunwalk._router_v1", path)  # relative imports -> sunwalk
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod.Router


def main(n_pairs=12):
    net = Network.load()
    model = ShadeModel()
    new = Router(net, model)
    old = load_old_router()(net, model)
    old._sunmaps = new._sunmaps  # share the loaded sun maps
    date = "2026-03-20"
    dep = (sunset(date) - pd.Timedelta(minutes=90)).strftime("%H:%M")
    ll = lambda i: tuple(reversed(to_lonlat(*net.node_xy[i])))
    rng = np.random.default_rng(11)
    new.route(ll(new.snap_ids[0]), ll(new.snap_ids[1]), date, dep, 0.5)  # warm up (numba compile, sun map)
    rows = []
    for band, (lo, hi) in (("~1.2 km", (1000, 1500)), ("~3 km", (2800, 3200))):
        got = 0
        while got < n_pairs:
            a, b = rng.choice(new.snap_ids, 2)
            if not (lo * 0.7 < np.hypot(*(net.node_xy[a] - net.node_xy[b])) < hi):
                continue
            r0 = new.route(ll(a), ll(b), date, dep, 0.0)
            if not (lo <= r0["shortest"]["distance_m"] <= hi):
                continue
            got += 1
            for w in (0.5, 1.0):
                t = time.perf_counter(); rn = new.route(ll(a), ll(b), date, dep, w); tn = time.perf_counter() - t
                t = time.perf_counter(); ro = old.route(ll(a), ll(b), date, dep, w); to = time.perf_counter() - t
                rows.append(dict(band=band, w=w, short_m=rn["shortest"]["distance_m"], new_ms=tn * 1000,
                                 old_ms=to * 1000, new_m=rn["route"]["distance_m"], old_m=ro["route"]["distance_m"],
                                 new_sun=rn["route"]["sun_pct"], old_sun=ro["route"]["sun_pct"]))
    df = pd.DataFrame(rows)
    summ = df.groupby(["band", "w"]).agg(pairs=("new_ms", "size"), shortest_m=("short_m", "median"),
                                         old_ms_median=("old_ms", "median"), old_ms_max=("old_ms", "max"),
                                         new_ms_median=("new_ms", "median"), new_ms_max=("new_ms", "max"),
                                         old_sun=("old_sun", "mean"), new_sun=("new_sun", "mean"))
    txt = (f"Router speed on the expanded network ({net.n_seg:,} segments, {net.n_nodes:,} nodes), {date} depart {dep}\n"
           f"old = pure-Python router from commit {OLD_COMMIT} (per-minute slice stack, no pruning)\n"
           f"new = numba Dijkstra, sun-map knots, labels pruned outside the 1.6x ellipse\n"
           f"times are full /route work (snap, shortest, sun lookup, search incl. guard retries, JSON)\n\n"
           f"{summ.round(1).to_string()}\n\n"
           f"identical sunny-route distance in {np.mean(np.isclose(df.new_m, df.old_m)):.0%} of queries; "
           f"mean sun new {df.new_sun.mean():.1f}% vs old {df.old_sun.mean():.1f}%\n")
    print(txt)
    (OUT / "expand_router_speed.txt").write_text(txt)


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 12)
