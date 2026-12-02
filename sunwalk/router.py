"""Time-aware sunny-route search.

Label-setting Dijkstra over the segment graph. Each label carries the walked distance, so the
arrival time at every segment is known while the search expands (1.35 m/s); the segment's shade
is looked up in the sun map at the time the walker reaches the segment's midpoint.

    cost(segment) = length * (1 + w * shade_fraction * K)

w in [0, 1] is the user's slider, K is a global constant tuned (scripts/tune_k.py) so that at
w = 1 detours stay under ~1.6x the shortest distance. As a hard guarantee the router lowers the
effective weight for a query whose route would exceed MAX_DETOUR (any K*w <= MAX_DETOUR - 1 is
provably within the bound on a static map).

The search runs in numba (`_dijkstra_nb`): binary-heap Dijkstra over a CSR adjacency, reading sun from
5-minute knots of the sun map with exact linear interpolation at the walker's arrival time, and
pruning labels that can no longer reach the destination within MAX_DETOUR x the shortest distance
(walked + straight-line remaining > bound). The original pure-Python search is kept as
`Router._search_py` for benchmarking and cross-checks.
"""
from __future__ import annotations

import heapq
import json
import math
from collections import OrderedDict
from dataclasses import dataclass

import numpy as np
import pandas as pd
from numba import njit
from scipy.spatial import cKDTree

from .config import DATA, TZ, WALK_SPEED
from .geo import to_lonlat, to_xy
from .network import KIND_INDOOR, KIND_NAMES, Network
from .sunmap import SunMap

K_PATH = DATA / "router_k.json"
DEFAULT_K = 3.0
MAX_DETOUR = 1.6


def load_k() -> float:
    if K_PATH.exists():
        return float(json.loads(K_PATH.read_text())["K"])
    return DEFAULT_K


@dataclass
class Path:
    segs: list          # segment indices in walking order
    forward: list       # True if walked u->v
    dist: float
    time_s: float
    sun_frac: list      # sun fraction of each segment when walked
    cost: float

    @property
    def sun_pct(self):
        L = self.lengths
        return float(np.dot(L, self.sun_frac) / L.sum()) if len(L) and L.sum() > 0 else 0.0

    lengths: np.ndarray = None


@njit(cache=True)
def _interp(kt, kv, s, t):
    """Linear interpolation of knot values kv[:, s] at time t (clamped at the ends)."""
    n = kt.shape[0]
    if t <= kt[0]:
        return kv[0, s]
    if t >= kt[n - 1]:
        return kv[n - 1, s]
    lo, hi = 0, n - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if kt[mid] <= t:
            lo = mid
        else:
            hi = mid
    f = (t - kt[lo]) / (kt[hi] - kt[lo])
    return kv[lo, s] * (1.0 - f) + kv[hi, s] * f


@njit(cache=True)
def _dijkstra_nb(ptr, to, sg, L, nxy, src, dst, t0, kt, kv, wk, speed, bound,
                 best, dist, prev_seg, prev_node, done):
    """Label-setting Dijkstra on cost = len * (1 + wk * (1 - sun(t_mid))). Returns True if dst reached.
    bound > 0 prunes labels with walked + straight-line-to-dst > bound."""
    n = best.shape[0]
    for i in range(n):
        best[i] = math.inf
        dist[i] = 0.0
        prev_seg[i] = -1
        prev_node[i] = -1
        done[i] = False
    dx, dy = nxy[dst, 0], nxy[dst, 1]
    best[src] = 0.0
    heap = [(0.0, src)]
    while len(heap) > 0:
        c, a = heapq.heappop(heap)
        if done[a]:
            continue
        done[a] = True
        if a == dst:
            return True
        da = dist[a]
        for j in range(ptr[a], ptr[a + 1]):
            b = to[j]
            if done[b]:
                continue
            s = sg[j]
            ln = L[s]
            nd = da + ln
            if bound > 0.0:
                ex = nxy[b, 0] - dx
                ey = nxy[b, 1] - dy
                if nd + math.sqrt(ex * ex + ey * ey) > bound:
                    continue
            if wk > 0.0:
                sun = _interp(kt, kv, s, t0 + (da + 0.5 * ln) / speed)
                cost = ln * (1.0 + wk * (1.0 - sun))
            else:
                cost = ln
            nc = c + cost
            if nc < best[b] - 1e-9:
                best[b] = nc
                dist[b] = nd
                prev_seg[b] = s
                prev_node[b] = a
                heapq.heappush(heap, (nc, b))
    return False


BOUND_SLACK = 20.0  # m: synthetic street sides can be slightly shorter than the straight line between their nodes


class Router:
    def __init__(self, net: Network, model=None, K: float | None = None):
        self.net = net
        self.model = model
        self.K = load_k() if K is None else K
        n = net.n_nodes
        # CSR adjacency (undirected)
        a = np.concatenate([net.u, net.v])
        b = np.concatenate([net.v, net.u])
        s = np.concatenate([np.arange(net.n_seg), np.arange(net.n_seg)])
        order = np.argsort(a, kind="stable")
        self.adj_ptr = np.zeros(n + 1, np.int64)
        np.add.at(self.adj_ptr, a + 1, 1)
        self.adj_ptr = np.cumsum(self.adj_ptr)
        self.adj_to = b[order].astype(np.int64)
        self.adj_seg = s[order].astype(np.int64)
        self.length = net.length.astype(np.float64)
        # snap clicks only to outdoor nodes (not inside mall corridors)
        outdoor = np.zeros(n, bool)
        ok = net.kind != KIND_INDOOR
        outdoor[net.u[ok]] = True
        outdoor[net.v[ok]] = True
        self.snap_ids = np.nonzero(outdoor)[0]
        self.tree = cKDTree(net.node_xy[self.snap_ids])
        self._sunmaps: OrderedDict = OrderedDict()
        self.node_xy = np.ascontiguousarray(net.node_xy, dtype=np.float64)
        self._best = np.empty(n, np.float64)
        self._dist = np.empty(n, np.float64)
        self._prev_seg = np.empty(n, np.int64)
        self._prev_node = np.empty(n, np.int64)
        self._done = np.empty(n, np.bool_)
        self.use_numba = True

    # ---------------------------------------------------------------- sun lookup
    def sunmap(self, date) -> SunMap:
        d = pd.Timestamp(date).date().isoformat()
        if d not in self._sunmaps:
            sm = SunMap(d, self.net, self.model)
            if not sm.precomputed and self.model is not None:
                from .sunmap import build
                build(self.model, self.net, d, log=lambda *a: None)
                sm = SunMap(d, self.net, self.model)
            self._sunmaps[d] = sm
            while len(self._sunmaps) > 16:
                self._sunmaps.popitem(last=False)
        return self._sunmaps[d]

    def snap(self, lat, lon) -> tuple[int, float]:
        x, y = to_xy(lon, lat)
        d, i = self.tree.query([x, y])
        return int(self.snap_ids[i]), float(d)

    # ---------------------------------------------------------------- search
    def _search(self, src, dst, t0, kt, kv, wk, bound=0.0):
        """Dijkstra on cost (numba). kt/kv: sun-map knots (times, values (k, S)). Returns
        (cost, segs, fwd) or None."""
        if not self.use_numba:
            return self._search_py(src, dst, t0, kt, kv, wk, bound)
        kt = np.ascontiguousarray(kt, dtype=np.float64)
        kv = np.ascontiguousarray(kv, dtype=np.float32)
        ok = _dijkstra_nb(self.adj_ptr, self.adj_to, self.adj_seg, self.length, self.node_xy, int(src), int(dst),
                          float(t0), kt, kv, float(wk), float(WALK_SPEED), float(bound),
                          self._best, self._dist, self._prev_seg, self._prev_node, self._done)
        if not ok:
            return None
        return self._backtrack(src, dst, self._best[dst], self._prev_seg, self._prev_node)

    def _backtrack(self, src, dst, cost, prev_seg, prev_node):
        segs, fwd = [], []
        x = dst
        while x != src:
            s = int(prev_seg[x])
            segs.append(s)
            fwd.append(int(self.net.v[s]) == x)
            x = int(prev_node[x])
        segs.reverse(); fwd.reverse()
        return float(cost), segs, fwd

    def _search_py(self, src, dst, t0, kt, kv, wk, bound=0.0):
        """The original pure-Python heapq Dijkstra (reference implementation, same semantics)."""
        INF = float("inf")
        n = self.net.n_nodes
        best = np.full(n, INF)
        dist = np.zeros(n)
        prev_seg = np.full(n, -1, np.int64)
        prev_node = np.full(n, -1, np.int64)
        best[src] = 0.0
        pq = [(0.0, src)]
        ptr, to, sg, L = self.adj_ptr, self.adj_to, self.adj_seg, self.length
        nxy = self.node_xy
        dx, dy = nxy[dst]
        kt = np.asarray(kt, np.float64)
        done = np.zeros(n, bool)
        while pq:
            c, a = heapq.heappop(pq)
            if done[a]:
                continue
            done[a] = True
            if a == dst:
                break
            da = dist[a]
            for j in range(ptr[a], ptr[a + 1]):
                b = to[j]
                if done[b]:
                    continue
                s = sg[j]
                ln = L[s]
                if bound > 0 and da + ln + math.hypot(nxy[b, 0] - dx, nxy[b, 1] - dy) > bound:
                    continue
                if wk > 0:
                    t_mid = t0 + (da + ln / 2) / WALK_SPEED
                    shade = 1.0 - float(np.interp(t_mid, kt, kv[:, s]))
                    cost = ln * (1.0 + wk * shade)
                else:
                    cost = ln
                nc = c + cost
                if nc < best[b] - 1e-9:
                    best[b] = nc
                    dist[b] = da + ln
                    prev_seg[b] = s
                    prev_node[b] = a
                    heapq.heappush(pq, (nc, b))
        if not done[dst]:
            return None
        return self._backtrack(src, dst, best[dst], prev_seg, prev_node)

    def _evaluate(self, segs, fwd, t0, kt, kv, cost) -> Path:
        """Per-segment sun at the time the walker reaches each segment's midpoint (same interpolation
        as the search)."""
        segs = np.asarray(segs, np.int64)
        L = self.length[segs] if len(segs) else np.zeros(0)
        cum = np.concatenate([[0.0], np.cumsum(L)])
        sun = []
        if len(segs):
            t = t0 + (cum[:-1] + L / 2) / WALK_SPEED
            kt = np.asarray(kt, np.float64)
            i = np.clip(np.searchsorted(kt, t, side="right") - 1, 0, len(kt) - 1)
            j = np.minimum(i + 1, len(kt) - 1)
            span = np.where(j > i, kt[j] - kt[i], 1.0)
            f = np.clip((t - kt[i]) / span, 0.0, 1.0)
            sun = (kv[i, segs] * (1 - f) + kv[j, segs] * f).astype(float).tolist()
        p = Path(segs=segs.tolist(), forward=list(fwd), dist=float(cum[-1]), time_s=float(cum[-1] / WALK_SPEED),
                 sun_frac=sun, cost=float(cost))
        p.lengths = L
        return p

    def route(self, start, end, date, depart, w: float, max_detour: float = MAX_DETOUR) -> dict:
        """start/end: (lat, lon). date 'YYYY-MM-DD'. depart 'HH:MM' local. w in [0,1]."""
        w = float(min(max(w, 0.0), 1.0))
        sm = self.sunmap(date)
        t0 = int(pd.Timestamp(f"{pd.Timestamp(date).date()} {depart}").tz_localize(TZ).timestamp())
        src, ds = self.snap(*start)
        dst, dd = self.snap(*end)
        best, sp, wk = self.route_nodes(src, dst, t0, sm.knots, w, max_detour)
        sunset = sm.sunset
        same = best.segs == sp.segs
        return {
            "date": sm.date, "depart": pd.Timestamp(t0, unit="s", tz="UTC").tz_convert(TZ).strftime("%H:%M"),
            "sunset": sunset.strftime("%H:%M"), "sun_weight": w, "K": self.K, "effective_wk": wk,
            "snap_m": [round(ds, 1), round(dd, 1)], "max_detour": max_detour,
            # True when the sun-weighted search returned exactly the shortest path (the slider had
            # nothing to trade at this time/place), so the page can say so instead of looking broken.
            "same_as_shortest": bool(same),
            "route": self._to_json(best, t0),
            "shortest": self._to_json(sp, t0),
        }

    def route_nodes(self, src: int, dst: int, t0: float, knots, w: float, max_detour: float = MAX_DETOUR):
        """Core of route() between two node ids. knots(t_start, t_end) -> (kt, kv) sun-map knots.
        Returns (best Path, shortest Path, effective wk). The browser router (site/js/core.js) mirrors this."""
        dummy_t, dummy_v = np.array([float(t0)]), np.zeros((1, 1), np.float32)
        short = self._search(src, dst, t0, dummy_t, dummy_v, 0.0)
        if short is None:
            raise ValueError("no path between these points")
        horizon = short[0] / WALK_SPEED * max_detour * 1.15 + 120
        kt, kv = knots(t0, int(t0 + horizon))
        sp = self._evaluate(short[1], short[2], t0, kt, kv, short[0])
        # labels that can't reach the destination within max_detour x shortest are pruned in the search
        bound = max_detour * sp.dist + BOUND_SLACK if max_detour < 10 else 0.0

        wk = w * self.K
        best = None
        tries = 0
        while True:
            r = self._search(src, dst, t0, kt, kv, wk, bound) if wk > 0 else short
            if r is not None:
                path = self._evaluate(r[1], r[2], t0, kt, kv, r[0])
                tries += 1
                if path.dist <= max_detour * sp.dist + 1e-6 or wk <= (max_detour - 1) or tries > 8:
                    best = path
                    break
            elif wk <= (max_detour - 1):  # can't happen in practice (the shortest path is always feasible)
                best = sp
                break
            wk = max(wk / 2, max_detour - 1)
        return best, sp, wk

    def _to_json(self, p: Path, t0) -> dict:
        net = self.net
        feats = []
        for s, f, sun in zip(p.segs, p.forward, p.sun_frac):
            c = net.coords(s)
            if not f:
                c = c[::-1]
            lon, lat = to_lonlat(c[:, 0], c[:, 1])
            feats.append({"c": [[round(a, 6), round(b, 6)] for a, b in zip(lat, lon)],
                          "sun": round(sun, 3), "len": round(float(net.length[s]), 1),
                          "kind": KIND_NAMES[int(net.kind[s])], "name": str(net.name[s])})
        arrive = pd.Timestamp(t0 + p.time_s, unit="s", tz="UTC").tz_convert(TZ)
        sun_m = float(np.dot(p.lengths, p.sun_frac)) if len(p.segs) else 0.0
        return {"segments": feats, "distance_m": round(p.dist, 1), "time_min": round(p.time_s / 60, 1),
                "arrive": arrive.strftime("%H:%M"), "sun_pct": round(100 * p.sun_pct, 1),
                "sun_m": round(sun_m, 1), "shade_m": round(p.dist - sun_m, 1)}
