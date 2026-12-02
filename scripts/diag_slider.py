"""Does the sun slider change routes? Runs random start/end pairs at several slider values."""
import sys
import numpy as np
import pandas as pd
sys.path.insert(0, ".")
from sunwalk.model import ShadeModel
from sunwalk.network import Network
from sunwalk.router import Router
from sunwalk.sun import sunset
from sunwalk.config import BBOX

net = Network.load()
router = Router(net, ShadeModel())
print("K =", router.K)
rng = np.random.default_rng(1)
WS = [0.0, 0.1, 0.25, 0.5, 1.0]

def pts(n):
    lat = rng.uniform(BBOX["south"] + 0.001, BBOX["north"] - 0.001, n)
    lon = rng.uniform(BBOX["west"] + 0.001, BBOX["east"] - 0.001, n)
    return list(zip(lat, lon))

for date, depart in [("2026-12-02", None), ("2026-12-02", "13:30"), ("2026-03-20", "17:16")]:
    if depart is None:
        depart = (sunset(date) - pd.Timedelta(minutes=60)).strftime("%H:%M")
    print(f"\n=== {date} depart {depart} (sunset {sunset(date).strftime('%H:%M')}) ===")
    changed = 0
    starts, ends = pts(12), pts(12)
    for i, (a, b) in enumerate(zip(starts, ends)):
        rows, keys = [], []
        for w in WS:
            r = router.route(a, b, date, depart, w)
            rt = r["route"]
            keys.append((rt["distance_m"], rt["sun_pct"]))
            rows.append(f"w={w}: {rt['distance_m']:.0f} m, {rt['sun_pct']:.0f}% sun (wk {r['effective_wk']:.2f})")
        diff = len(set(keys)) > 1
        changed += diff
        print(f"pair {i:2d} {'CHANGES' if diff else 'same   '} | " + " | ".join(rows))
    print(f"-> slider changed the route for {changed}/12 pairs")
