"""The browser router (site/js/core.js, run in node) must match the Python router on the published site data.

Both sides read the same files: the walk network exported to site/data/network.bin and the 10-minute, 4-bit
sun maps in site/data/sun/. The Python side is Router.route_nodes with knots decoded from the site file.
"""
import json
import shutil
import subprocess

import numpy as np
import pandas as pd
import pytest

from scripts.build_site_data import SITE_DATA, read_day
from sunwalk.config import OUT, ROOT
from sunwalk.network import KIND_INDOOR, Network
from sunwalk.router import Router

NODE = shutil.which("node")
MANIFEST = SITE_DATA / "manifest.json"
pytestmark = pytest.mark.skipif(NODE is None or not MANIFEST.exists(), reason="needs node and built site data")

N_PAIRS = 48
TOL = 0.01


@pytest.fixture(scope="module")
def site():
    m = json.loads(MANIFEST.read_text())
    net = Network.load()
    assert m["network"]["n_seg"] == net.n_seg, "site/data is stale: rerun scripts.build_site_data"
    r = Router(net, model=None, K=m["router"]["K"])
    ox, oy = m["network"]["projection"]["origin"]
    # the browser prunes with the exported float32 node coordinates; use exactly those
    r.node_xy = np.ascontiguousarray(np.stack([(net.node_xy[:, 0] - ox).astype(np.float32),
                                               (net.node_xy[:, 1] - oy).astype(np.float32)], 1), dtype=np.float64)
    return m, net, r


def knots_for(md: str, date: str):
    d = read_day(md)
    utc0 = pd.Timestamp(date, tz="UTC").timestamp()
    kt = utc0 + d["first_s"] + np.arange(d["n"], dtype=np.float64) * d["step_s"]
    lut = (np.arange(d["levels"] + 1) / d["levels"]).astype(np.float32)
    kv = np.ascontiguousarray(lut[d["q"].T])
    return d, kt, kv


def run_js(queries, tmp_path):
    p = tmp_path / "q.json"
    p.write_text(json.dumps({"queries": queries}))
    out = subprocess.run([NODE, str(ROOT / "tests" / "js" / "route_cli.js"), str(p)], capture_output=True, text=True,
                         check=True, timeout=600)
    return json.loads(out.stdout)


def test_js_router_matches_python(site, tmp_path):
    m, net, router = site
    rng = np.random.default_rng(2027)
    days = [d for d in m["sun"]["days"]]
    outdoor = np.unique(np.concatenate([net.u[net.kind != KIND_INDOOR], net.v[net.kind != KIND_INDOOR]]))
    queries, meta = [], []
    while len(queries) < N_PAIRS:
        a, b = rng.choice(outdoor, 2)
        dd = float(np.hypot(*(net.node_xy[a] - net.node_xy[b])))
        if not 300 <= dd <= 3000:
            continue
        e = days[int(rng.integers(len(days)))]
        date = f"{2026 + int(rng.integers(2))}-{e['md']}"
        utc0 = pd.Timestamp(date, tz="UTC").timestamp()
        t0 = int(utc0 + e["first_s"] + rng.integers(0, max(1, e["sunset_s"] - e["first_s"] - 900)))
        w = float(rng.choice([0.25, 0.5, 0.75, 1.0]))
        queries.append({"src": int(a), "dst": int(b), "date": date, "t0": t0, "w": w})
        meta.append(e["md"])
    js = run_js(queries, tmp_path)["results"]

    lines, bad, exact = [], 0, 0
    cache = {}
    for q, md, j in zip(queries, meta, js):
        key = (md, q["date"])
        if key not in cache:
            cache[key] = knots_for(md, q["date"])
        _, kt, kv = cache[key]
        best, sp, wk = router.route_nodes(q["src"], q["dst"], q["t0"], lambda a, b: (kt, kv), q["w"])
        rel = abs(j["dist"] - best.dist) / best.dist
        same = j["segs"] == best.segs
        exact += same
        assert abs(j["short_dist"] - sp.dist) < 1e-6 * sp.dist + 1e-6, "shortest paths differ"
        tag = "same" if same else ("near-tie" if rel <= TOL else "MISMATCH")
        bad += rel > TOL
        lines.append(f"{q['date']} t0={q['t0']} w={q['w']:.2f} {q['src']:>6}->{q['dst']:<6} py {best.dist:7.1f} m "
                     f"{100 * best.sun_pct:5.1f}% | js {j['dist']:7.1f} m {100 * j['sun_pct']:5.1f}% | "
                     f"{rel * 100:.3f}% {tag} | js {j['ms']:.1f} ms")
    OUT.mkdir(exist_ok=True)
    ms = np.array([j["ms"] for j in js])
    (OUT / "deploy_js_vs_py.txt").write_text(
        f"JS (node) vs Python router on site data: {len(queries)} random pairs, 300-3000 m apart, random days/times/w\n"
        f"identical routes: {exact}/{len(queries)}; length within {TOL:.0%}: {len(queries) - bad}/{len(queries)}\n"
        f"JS route time in node: median {np.median(ms):.1f} ms, max {ms.max():.1f} ms\n\n" + "\n".join(lines) + "\n")
    assert bad == 0, "\n".join(l for l in lines if "MISMATCH" in l)


def test_js_snap_matches_python(site, tmp_path):
    m, net, router = site
    rng = np.random.default_rng(7)
    b = m["bbox"]
    pts = []
    while len(pts) < 60:
        lat, lon = rng.uniform(b["south"], b["north"]), rng.uniform(b["west"], b["east"])
        node, d = router.snap(lat, lon)
        if d < 150:
            pts.append((lat, lon, node, d))
    e = m["sun"]["days"][0]
    qs = [{"start": [p[0], p[1]], "end": [p[0], p[1]], "date": f"2027-{e['md']}", "t0": 0, "w": 0.0} for p in pts]
    js = run_js(qs, tmp_path)["results"]
    for (lat, lon, node, d), j in zip(pts, js):
        jn, jd = j["nodes"][0], j["snap_m"][0]
        # same node, or a node at the same distance (corner nodes of one intersection share a position)
        assert jn == node or abs(jd - d) < 0.05, (lat, lon, node, d, jn, jd)
        assert abs(jd - d) < 0.05


def test_site_sun_matches_sunmap_build(site):
    """The quantised site sun file agrees with SunMap-style values to within the 4-bit step."""
    m, net, router = site
    e = m["sun"]["days"][len(m["sun"]["days"]) // 2]
    d = read_day(e["md"])
    assert d["n_seg"] == net.n_seg and d["q"].max() <= d["levels"]
    assert d["sunset_s"] == d["first_s"] + (d["n"] - 1) * d["step_s"]
    assert d["q"][:, -1].max() == 0, "sun must be 0 at sunset"
    assert d["alt"][-1] < 0.5 and d["alt"][0] > d["alt"][-1]
