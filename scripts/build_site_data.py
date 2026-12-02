"""Deploy step 2-3: static data for the browser app in site/data/.

  site/data/network.bin   walk network (gzip of little-endian typed arrays; layout in manifest.network.arrays)
  site/data/sun/MM-DD.bin one file per calendar day (gzip; see SunFile below)
  site/data/manifest.json dates, times, formats, projection fit, constants

Sun files are keyed by month-day and computed for REF_YEAR; times are stored relative to the day's UTC midnight,
so the same file serves that date in any year (sunset moves by < 1 min between years). Feb 29 uses Feb 28.

SunFile (after gunzip), little-endian:
  header  8 x int32: magic 0x314E5553 ('SUN1'), version 1, n_seg, n_times, first_s, step_s, levels, sunset_s
          first_s / sunset_s: seconds after 00:00 UTC of the date (sunset_s may exceed 86400)
  az      float32[n_times]   sun azimuth (deg)
  alt     float32[n_times]   sun apparent altitude (deg)
  sun     uint8[n_seg * n_times], SEGMENT-major: sun[s * n_times + k] = round(sun_fraction * levels)
Knot k is at first_s + k * step_s; the last knot is sunset (floored to the minute), the first is the first knot at or
after local noon. The router linearly interpolates between knots (and clamps outside them).

usage: python -m scripts.build_site_data [--network-only] [--days N] [--force]
"""
from __future__ import annotations

import datetime as dt
import gzip
import json
import sys
import time

import numpy as np
import pandas as pd

from sunwalk import area
from sunwalk.config import BBOX, CENTER, DATA, ROOT, TZ, WALK_SPEED, canopy_transmittance
from sunwalk.geo import to_lonlat, to_xy
from sunwalk.network import KIND_INDOOR, KIND_NAMES, Network
from sunwalk.router import BOUND_SLACK, MAX_DETOUR, load_k
from sunwalk.sun import sunset

SITE = ROOT / "site"
SITE_DATA = SITE / "data"
SUN_DIR = SITE_DATA / "sun"
REF_YEAR = 2027
STEP_S = 600          # 10-minute knots
LEVELS = 15           # 4-bit sun fraction: 0..15
WINDOW_START = "12:00"  # local
MAGIC = 0x314E5553
GEOM_SCALE = 1e6      # geometry stored as integer micro-degrees, delta-coded


def _gz(b: bytes) -> bytes:
    return gzip.compress(b, 9, mtime=0)


def projection_fit(net: Network) -> dict:
    """Quadratic fit (lat, lon) -> UTM x, y (relative to the network origin), for snapping in JS."""
    x, y = net.node_xy[:, 0], net.node_xy[:, 1]
    lon, lat = to_lonlat(x, y)
    la0, lo0 = CENTER
    a, b = (np.asarray(lat) - la0) * 100, (np.asarray(lon) - lo0) * 100   # ~11 km / 8 km per unit
    A = np.stack([np.ones_like(a), a, b, a * a, a * b, b * b, a ** 3, a * a * b, a * b * b, b ** 3], 1)
    ox, oy = float(np.floor(x.min())), float(np.floor(y.min()))
    cx = np.linalg.lstsq(A, x - ox, rcond=None)[0]
    cy = np.linalg.lstsq(A, y - oy, rcond=None)[0]
    err = np.hypot(A @ cx - (x - ox), A @ cy - (y - oy))
    return {"lat0": la0, "lon0": lo0, "scale": 100, "cx": cx.tolist(), "cy": cy.tolist(),
            "origin": [ox, oy], "max_err_m": float(err.max())}


def export_network(net: Network) -> dict:
    proj = projection_fit(net)
    ox, oy = proj["origin"]
    names = sorted(set(str(n) for n in net.name))
    name_idx = {n: i for i, n in enumerate(names)}
    lon, lat = to_lonlat(net.geom_xy[:, 0], net.geom_xy[:, 1])
    ll = np.stack([np.round(np.asarray(lat) * GEOM_SCALE), np.round(np.asarray(lon) * GEOM_SCALE)], 1).astype(np.int64)
    first = ll[0].copy()
    dl = np.diff(ll, axis=0, prepend=ll[:1]).astype(np.int32)   # first row 0; absolute start in the manifest
    arrays = {
        "node_x": (net.node_xy[:, 0] - ox).astype(np.float32),
        "node_y": (net.node_xy[:, 1] - oy).astype(np.float32),
        "u": net.u.astype(np.int32),
        "v": net.v.astype(np.int32),
        "len": net.length.astype(np.float32),
        "kind": net.kind.astype(np.uint8),
        "name": np.array([name_idx[str(n)] for n in net.name], np.uint16),
        "geom_off": net.geom_off.astype(np.uint32),
        "geom_dll": dl.ravel(),
    }
    buf, table, off = bytearray(), {}, 0
    for k, a in arrays.items():
        b = a.tobytes()
        pad = (-off) % 8
        buf += b"\0" * pad
        off += pad
        table[k] = {"dtype": a.dtype.name, "offset": off, "length": int(a.size)}
        buf += b
        off += len(b)
    raw = bytes(buf)
    z = _gz(raw)
    (SITE_DATA / "network.bin").write_bytes(z)
    print(f"network.bin: {len(raw) / 1e6:.1f} MB raw -> {len(z) / 1e6:.2f} MB gzip "
          f"({net.n_seg:,} segments, {net.n_nodes:,} nodes, {len(ll):,} geometry points); "
          f"projection fit max error {proj['max_err_m'] * 100:.1f} cm", flush=True)
    return {"file": "network.bin", "bytes": len(z), "raw_bytes": len(raw), "n_seg": int(net.n_seg),
            "n_nodes": int(net.n_nodes), "n_points": int(len(ll)), "arrays": table, "names": names,
            "geom_scale": GEOM_SCALE, "geom_first": first.tolist(), "kinds": {str(k): v for k, v in KIND_NAMES.items()},
            "kind_indoor": KIND_INDOOR, "projection": proj}


def day_times(md: str):
    """(first_s, n, sunset_s, date) for month-day md in REF_YEAR: knots every STEP_S from the first at/after local noon
    up to sunset floored to the minute, as seconds after the date's UTC midnight."""
    d = dt.date.fromisoformat(f"{REF_YEAR}-{md}")
    ss = sunset(d).floor("min")
    noon = pd.Timestamp(f"{d} {WINDOW_START}").tz_localize(TZ)
    k = int((ss - noon).total_seconds() // STEP_S)
    utc0 = pd.Timestamp(d.isoformat(), tz="UTC")
    ss_s = int((ss - utc0).total_seconds())
    return ss_s - k * STEP_S, k + 1, ss_s, d


def build_day(model, net: Network, md: str) -> dict:
    from sunwalk.sunmap import compute_slice
    first_s, n, ss_s, d = day_times(md)
    utc0 = pd.Timestamp(d.isoformat(), tz="UTC")
    az = np.zeros(n, np.float32)
    alt = np.zeros(n, np.float32)
    q = np.zeros((n, net.n_seg), np.uint8)
    for k in range(n):
        when = (utc0 + pd.Timedelta(seconds=first_s + k * STEP_S)).tz_convert(TZ)
        s, az[k], alt[k] = compute_slice(model, net, when)
        if alt[k] < 0.5:
            s = np.zeros_like(s)
        q[k] = np.round(np.clip(s, 0, 1) * LEVELS).astype(np.uint8)
    hdr = np.array([MAGIC, 1, net.n_seg, n, first_s, STEP_S, LEVELS, ss_s], np.int32)
    raw = hdr.tobytes() + az.tobytes() + alt.tobytes() + np.ascontiguousarray(q.T).tobytes()
    z = _gz(raw)
    (SUN_DIR / f"{md}.bin").write_bytes(z)
    import hashlib
    return {"md": md, "file": f"sun/{md}.bin", "n": n, "first_s": first_s, "sunset_s": ss_s, "bytes": len(z),
            "sha": hashlib.sha256(z).hexdigest()[:16]}


def read_day(md: str) -> dict:
    """Decode a site sun file (used by tests and the Python side of the consistency check)."""
    raw = gzip.decompress((SUN_DIR / f"{md}.bin").read_bytes())
    h = np.frombuffer(raw[:32], np.int32)
    assert h[0] == MAGIC
    n_seg, n = int(h[2]), int(h[3])
    o = 32
    az = np.frombuffer(raw[o:o + 4 * n], np.float32); o += 4 * n
    alt = np.frombuffer(raw[o:o + 4 * n], np.float32); o += 4 * n
    q = np.frombuffer(raw[o:o + n_seg * n], np.uint8).reshape(n_seg, n)
    return {"n_seg": n_seg, "n": n, "first_s": int(h[4]), "step_s": int(h[5]), "levels": int(h[6]),
            "sunset_s": int(h[7]), "az": az, "alt": alt, "q": q}


def month_days():
    d = dt.date(REF_YEAR, 1, 1)
    out = []
    while d.year == REF_YEAR:
        out.append(d.strftime("%m-%d"))
        d += dt.timedelta(days=1)
    return out


def _sha(path) -> str:
    import hashlib
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def write_manifest(net_info: dict, days: list[dict]):
    """manifest.json; data_version is a hash of every data file, used by the page as a cache-busting ?v= on data URLs."""
    import hashlib
    from sunwalk.terrain import source
    for r in days:
        if "sha" not in r and (SITE_DATA / r["file"]).exists():
            r["sha"] = _sha(SITE_DATA / r["file"])
    net_info.setdefault("sha", _sha(SITE_DATA / net_info["file"]))
    h = hashlib.sha256((net_info["sha"] + "".join(r.get("sha", "") for r in sorted(days, key=lambda r: r["md"]))).encode())
    m = {
        "version": 1,
        "generated": dt.date.today().isoformat(),
        "data_version": h.hexdigest()[:12],
        "ref_year": REF_YEAR,
        "tz": TZ,
        "bbox": BBOX,
        "center": CENTER,
        "outline": area.outline_latlng(),
        "data_source": source(),
        "router": {"K": load_k(), "max_detour": MAX_DETOUR, "bound_slack": BOUND_SLACK, "walk_speed": WALK_SPEED},
        "canopy_transmittance": {str(mo): canopy_transmittance(mo) for mo in range(1, 13)},
        "sun": {"format": "SUN1 gzip, header 8xint32, az/alt float32[n], uint8 segment-major [n_seg][n]",
                "step_s": STEP_S, "levels": LEVELS, "window_start_local": WINDOW_START,
                "days": sorted(days, key=lambda r: r["md"])},
        "network": net_info,
    }
    (SITE_DATA / "manifest.json").write_text(json.dumps(m, separators=(",", ":")))


def main(argv):
    SUN_DIR.mkdir(parents=True, exist_ok=True)
    net = Network.load()
    net_info = export_network(net)
    old = {}
    mp = SITE_DATA / "manifest.json"
    if mp.exists():
        old = {r["md"]: r for r in json.loads(mp.read_text())["sun"]["days"]}
    if "--network-only" in argv:
        write_manifest(net_info, list(old.values()))
        return
    from sunwalk.model import ShadeModel
    model = ShadeModel()
    assert model.patched, "run scripts.patch_buildings first"
    mds = month_days()
    if "--days" in argv:
        mds = mds[: int(argv[argv.index("--days") + 1])]
    force = "--force" in argv
    days = dict(old)
    t0 = time.time()
    for i, md in enumerate(mds):
        if not force and md in old and (SUN_DIR / f"{md}.bin").exists():
            continue
        days[md] = build_day(model, net, md)
        r = days[md]
        if i % 10 == 0 or i == len(mds) - 1:
            write_manifest(net_info, list(days.values()))
            tot = sum(v["bytes"] for v in days.values())
            print(f"{md}: {r['n']} knots, {r['bytes'] / 1e6:.2f} MB; {len(days)} days, {tot / 1e6:.0f} MB, "
                  f"{time.time() - t0:.0f}s", flush=True)
    write_manifest(net_info, list(days.values()))
    sizes = np.array([v["bytes"] for v in days.values()])
    print(f"done: {len(days)} days, total {sizes.sum() / 1e6:.1f} MB, per day {sizes.min() / 1e6:.2f}-{sizes.max() / 1e6:.2f} MB "
          f"(mean {sizes.mean() / 1e6:.2f}) in {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
