"""Minimal Entwine Point Tile (EPT) reader for the USGS 3DEP public bucket on AWS.

Fetches every octree node intersecting a query box (EPSG:3857 x/y) and returns the points.
No PDAL needed: EPT nodes are plain LAZ files, decoded here with laspy + lazrs.
"""
from __future__ import annotations

import io
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import laspy
import numpy as np
import requests

BASE = "https://s3-us-west-2.amazonaws.com/usgs-lidar-public"

_session = requests.Session()


def _get(url, cache: Path | None = None, tries: int = 5) -> bytes:
    if cache is not None and cache.exists():
        return cache.read_bytes()
    last = None
    for _ in range(tries):
        try:
            r = _session.get(url, timeout=120)
            r.raise_for_status()
            if cache is not None:
                cache.parent.mkdir(parents=True, exist_ok=True)
                tmp = cache.with_suffix(cache.suffix + ".part")
                tmp.write_bytes(r.content)
                os.replace(tmp, cache)
            return r.content
        except Exception as e:  # transient network errors: retry
            last = e
    raise RuntimeError(f"failed to fetch {url}: {last}")


def _node_bounds(root, key):
    d, x, y, z = key
    size = (root[3] - root[0]) / 2 ** d
    return (root[0] + x * size, root[1] + y * size, root[2] + z * size,
            root[0] + (x + 1) * size, root[1] + (y + 1) * size, root[2] + (z + 1) * size)


def _intersects(b, q):
    return not (b[3] < q[0] or b[0] > q[2] or b[4] < q[1] or b[1] > q[3])


def list_nodes(dataset: str, query_xy, cache_dir: Path):
    """Return [(key, count)] of all nodes whose x/y extent intersects query_xy (xmin,ymin,xmax,ymax)."""
    meta = json.loads(_get(f"{BASE}/{dataset}/ept.json", cache_dir / "ept.json"))
    root = meta["bounds"]
    out = []
    pending = ["0-0-0-0"]
    while pending:
        hk = pending.pop()
        h = json.loads(_get(f"{BASE}/{dataset}/ept-hierarchy/{hk}.json",
                            cache_dir / "hierarchy" / f"{hk}.json"))
        for k, cnt in h.items():
            key = tuple(int(v) for v in k.split("-"))
            if not _intersects(_node_bounds(root, key), query_xy):
                continue
            if cnt == -1:
                if k != hk:
                    pending.append(k)
            elif cnt > 0:
                out.append((k, cnt))
    return meta, out


def fetch_points(dataset: str, query_xy, cache_dir: Path, workers: int = 16, log=print):
    """Download (with on-disk cache) and decode all points inside query_xy.

    Returns dict of numpy arrays: x, y, z, cls, rn (return number), nr (number of returns).
    """
    meta, nodes = list_nodes(dataset, query_xy, cache_dir)
    total = sum(c for _, c in nodes)
    log(f"EPT {dataset}: {len(nodes)} nodes, {total:,} points intersect the query box")

    def load(item):
        k, _ = item
        raw = _get(f"{BASE}/{dataset}/ept-data/{k}.laz", cache_dir / "data" / f"{k}.laz")
        las = laspy.read(io.BytesIO(raw))
        x = np.asarray(las.x); y = np.asarray(las.y)
        m = (x >= query_xy[0]) & (x <= query_xy[2]) & (y >= query_xy[1]) & (y <= query_xy[3])
        return dict(x=x[m], y=y[m], z=np.asarray(las.z)[m].astype(np.float32),
                    cls=np.asarray(las.classification)[m].astype(np.uint8),
                    rn=np.asarray(las.return_number)[m].astype(np.uint8),
                    nr=np.asarray(las.number_of_returns)[m].astype(np.uint8))

    parts = []
    done = 0
    with ThreadPoolExecutor(workers) as ex:
        for p in ex.map(load, nodes):
            parts.append(p)
            done += 1
            if done % 200 == 0:
                log(f"  {done}/{len(nodes)} nodes")
    return {k: np.concatenate([p[k] for p in parts]) for k in parts[0]}
