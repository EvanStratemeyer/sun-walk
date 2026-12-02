"""Walkable segment graph with both sides of the street.

Source: the OSM walking network (OSMnx). In Back Bay most sidewalks are mapped as separate
`footway=sidewalk` ways with `footway=crossing` links, so they are used as-is ("single-sided"
ways). Roads that still appear in the walk network without separately mapped sidewalks
(residential/primary/... centrelines) are expanded into two synthetic sides, offset ~6 m left
and right of the centreline, joined by crossing edges at every intersection and mid-block
every ~100 m.

Intersections use a "corner" model: incident ways at an OSM node are sorted by angle and each
gap between two consecutive ways is a corner. A side of a two-sided road attaches to the corner
on its side; crossing a two-sided road links the two corners either side of it; single-sided
ways (sidewalks, paths) merge the corners around them.

Every walkable piece is cut into ~10 m segments; each segment carries sample points every ~2 m
used for the sun map.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import osmnx as ox
from shapely.geometry import LineString, Point
from shapely.ops import substring

from .config import CRS, DATA, MIDBLOCK_CROSSING, SEGMENT_LEN, SIDE_OFFSET

NETWORK_PATH = DATA / "network" / "segments.npz"

ROAD_TYPES = {"residential", "primary", "secondary", "tertiary", "unclassified", "living_street",
              "trunk", "primary_link", "secondary_link", "tertiary_link", "trunk_link", "road"}
INDOOR_TYPES = {"corridor"}

KIND_PATH, KIND_SIDE, KIND_CROSS, KIND_INDOOR = 0, 1, 2, 3
KIND_NAMES = {KIND_PATH: "sidewalk/path", KIND_SIDE: "street side", KIND_CROSS: "crossing", KIND_INDOOR: "indoor"}

SAMPLE_SPACING = 2.0


def _as_list(v):
    if isinstance(v, list):
        return v
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return []
    return [v]


def _is_two_sided(d) -> bool:
    hw = _as_list(d.get("highway"))
    if not hw or not all(h in ROAD_TYPES for h in hw):
        return False
    if set(_as_list(d.get("sidewalk"))) & {"no", "none"}:   # walk the road itself (one centreline)
        return False
    return not _as_list(d.get("footway"))


def _is_indoor(d) -> bool:
    hw = _as_list(d.get("highway"))
    if any(h in INDOOR_TYPES for h in hw):
        return True
    if "indoor" in _as_list(d.get("footway")):
        return True
    tun = _as_list(d.get("tunnel"))
    return any(t in ("yes", "building_passage") for t in tun)


FOOT_OK = {"yes", "designated", "permissive"}


def _excluded(d, street_names=frozenset()) -> bool:
    """Ways in the OSM walk graph that pedestrians shouldn't be routed along (see DECISIONS.md)."""
    hw = _as_list(d.get("highway"))
    foot = set(_as_list(d.get("foot")))
    if foot & FOOT_OK:
        return False
    if "busway" in hw:                       # bus-only roads (Kenmore, Ruggles, Nubian busways)
        return True
    if any(h in ("trunk", "trunk_link") for h in hw):
        # Storrow Drive, the Fenway/Jamaicaway parkways...: no sidewalk unless tagged; the paths beside
        # them are mapped separately.
        sw = set(_as_list(d.get("sidewalk")))
        return not (sw & {"yes", "both", "left", "right"})
    if "cycleway" in hw:
        # Shared-use paths (foot=designated) are kept above. A cycleway named after a street is a
        # sidepath / cycle track next to that street's sidewalk; unnamed untagged ones are ambiguous.
        n = _name(d)
        return (not n) or n in street_names
    return False


def _name(d) -> str:
    n = _as_list(d.get("name"))
    return str(n[0]) if n else ""


class _UF:
    def __init__(self):
        self.p = {}

    def find(self, a):
        self.p.setdefault(a, a)
        while self.p[a] != a:
            self.p[a] = self.p[self.p[a]]
            a = self.p[a]
        return a

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[rb] = ra


@dataclass
class Network:
    u: np.ndarray            # (S,) int32 node index
    v: np.ndarray            # (S,) int32
    length: np.ndarray       # (S,) float32 metres
    kind: np.ndarray         # (S,) uint8
    name: np.ndarray         # (S,) object street name ('' if none)
    geom_off: np.ndarray     # (S+1,) int32 offsets into geom_xy
    geom_xy: np.ndarray      # (P, 2) float64 projected coordinates
    node_xy: np.ndarray      # (N, 2)
    smp_seg: np.ndarray      # (M,) int32 segment of each sample point
    smp_xy: np.ndarray       # (M, 2)
    smp_z: np.ndarray        # (M,) ground elevation

    @property
    def n_seg(self):
        return len(self.u)

    @property
    def n_nodes(self):
        return len(self.node_xy)

    def coords(self, i) -> np.ndarray:
        return self.geom_xy[self.geom_off[i]:self.geom_off[i + 1]]

    def save(self, path: Path = NETWORK_PATH):
        path.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(path, **{k: getattr(self, k) for k in self.__dataclass_fields__})

    @classmethod
    def load(cls, path: Path = NETWORK_PATH) -> "Network":
        z = np.load(path, allow_pickle=True)
        return cls(**{k: z[k] for k in cls.__dataclass_fields__})


def build(model=None, log=print) -> Network:
    """Build the segment graph from data/osm_walk.graphml. `model` (ShadeModel) supplies ground
    heights and is used to pull synthetic sides out of buildings."""
    import networkx as nx
    G = ox.load_graphml(DATA / "osm_walk.graphml")
    street_names = frozenset()
    if (DATA / "osm_streets.gpkg").exists():
        import geopandas as gpd
        street_names = frozenset(n for n in gpd.read_file(DATA / "osm_streets.gpkg")["name"].dropna() if n)
    drop = [(u, v, k) for u, v, k, d in G.edges(keys=True, data=True) if _excluded(d, street_names)]
    G.remove_edges_from(drop)
    log(f"excluded {len(drop)} directed OSM edges (busways, trunk roads without sidewalks, street-side cycle tracks)")
    G = ox.convert.to_undirected(ox.project_graph(G, to_crs=CRS))
    drop, why = _separately_walked_roads(G)
    G.remove_edges_from(drop)
    log(f"dropped {len(drop)} road centrelines walked on separately mapped ways: {why}")
    G = G.subgraph(max(nx.connected_components(G), key=len)).copy()

    pos = {n: (d["x"], d["y"]) for n, d in G.nodes(data=True)}
    edges = []  # (u, v, geom oriented u->v, data)
    for u, v, k, d in G.edges(keys=True, data=True):
        g = d.get("geometry")
        if g is None:
            g = LineString([pos[u], pos[v]])
        else:
            c = np.asarray(g.coords)
            if np.hypot(*(c[0] - pos[u])) > np.hypot(*(c[-1] - pos[u])):
                g = LineString(c[::-1])
        if g.length < 0.05:
            continue
        edges.append((u, v, g, d))

    # bulding mask to keep synthetic sides out of buildings
    def in_building(x, y):
        if model is None:
            return np.zeros(np.shape(x), bool)
        return (model.dsm_bld.sample(x, y) - model.dtm.sample(x, y)) > 2.5

    # ---- choose side offsets for two-sided edges
    offsets = {}
    for ei, (u, v, g, d) in enumerate(edges):
        if not _is_two_sided(d):
            continue
        xs, ys = _sample(g, 4.0)
        best = None
        for off in (SIDE_OFFSET, 4.5, 3.0):
            bad = 0
            for sgn in (1, -1):
                o = g.offset_curve(sgn * off)
                if o.is_empty or o.length == 0:
                    bad += 1
                    continue
                ox_, oy_ = _sample(o, 4.0)
                bad += in_building(ox_, oy_).mean()
            if best is None or bad < best[1] - 1e-9:
                best = (off, bad)
            if bad < 0.1:
                break
        offsets[ei] = best[0]

    # ---- incident lists and corners
    inc = {n: [] for n in G.nodes}
    for ei, (u, v, g, d) in enumerate(edges):
        c = np.asarray(g.coords)
        inc[u].append((_bearing_out(g, True), ei, "u"))
        inc[v].append((_bearing_out(g, False), ei, "v"))

    uf = _UF()
    attach = {}     # (ei, end, side) -> corner key ; side in ('L','R','S')
    node_cross = []  # (corner_a, corner_b, ei, end, n)
    for n, lst in inc.items():
        lst.sort()
        k = len(lst)
        for j, (_, ei, end) in enumerate(lst):
            cj, cprev = (n, j), (n, (j - 1) % k)
            uf.find(cj)
            if ei in offsets:
                left, right = (cj, cprev) if end == "u" else (cprev, cj)
                attach[(ei, end, "L")] = left
                attach[(ei, end, "R")] = right
                node_cross.append((cprev, cj, ei, end, n))
            else:
                uf.union(cprev, cj)
                attach[(ei, end, "S")] = cj

    node_ids: dict = {}
    node_xy: list = []

    def nid(key, xy):
        if key not in node_ids:
            node_ids[key] = len(node_xy)
            node_xy.append(xy)
        return node_ids[key]

    def corner(key):
        r = uf.find(key)
        return nid(("c", r), pos[r[0]])

    S_u, S_v, S_len, S_kind, S_name, S_geom = [], [], [], [], [], []

    def add_seg(a, b, geom: LineString, kind, name, length=None):
        if a == b and (length or geom.length) < 0.5:
            return
        S_u.append(a); S_v.append(b); S_kind.append(kind); S_name.append(name)
        S_len.append(float(length if length is not None else geom.length))
        S_geom.append(np.asarray(geom.coords))

    for ei, (u, v, g, d) in enumerate(edges):
        L = g.length
        n = max(1, int(round(L / SEGMENT_LEN)))
        cuts = [L * i / n for i in range(n + 1)]
        pieces = [substring(g, cuts[i], cuts[i + 1]) for i in range(n)]
        name = _name(d)
        if ei not in offsets:
            kind = KIND_INDOOR if _is_indoor(d) else KIND_PATH
            a = corner(attach[(ei, "u", "S")])
            for i, p in enumerate(pieces):
                b = corner(attach[(ei, "v", "S")]) if i == n - 1 else nid(("e", ei, i + 1), tuple(p.coords[-1]))
                add_seg(a, b, p, kind, name)
                a = b
            continue
        off = offsets[ei]
        side_nodes = {}
        for side, sgn in (("L", 1.0), ("R", -1.0)):
            a = corner(attach[(ei, "u", side)])
            ids = [a]
            for i, p in enumerate(pieces):
                o = p.offset_curve(sgn * off)
                if o.is_empty or o.geom_type != "LineString" or o.length == 0:
                    o = p
                if i == n - 1:
                    b = corner(attach[(ei, "v", side)])
                else:
                    b = nid(("e", ei, side, i + 1), tuple(o.coords[-1]))
                add_seg(a, b, o, KIND_SIDE, name, length=p.length)
                ids.append(b)
                a = b
            side_nodes[side] = ids
        # mid-block crossings every ~100 m (not within 40 m of either end)
        target = MIDBLOCK_CROSSING
        while target < L - 40:
            i = int(round(target / (L / n)))
            if 0 < i < n and cuts[i] > 40:
                pt = g.interpolate(cuts[i])
                nb = _normal(g, cuts[i])
                geom = LineString([(pt.x + nb[0] * off, pt.y + nb[1] * off), (pt.x - nb[0] * off, pt.y - nb[1] * off)])
                add_seg(side_nodes["L"][i], side_nodes["R"][i], geom, KIND_CROSS, name)
            target += MIDBLOCK_CROSSING

    # crossings of two-sided roads at intersections
    for ca, cb, ei, end, n in node_cross:
        a, b = corner(ca), corner(cb)
        if a == b:
            continue
        u, v, g, d = edges[ei]
        off = offsets[ei]
        s = min(3.0, g.length / 2)
        t = s if end == "u" else g.length - s
        pt = g.interpolate(t)
        nb = _normal(g, t)
        geom = LineString([(pt.x + nb[0] * off, pt.y + nb[1] * off), (pt.x - nb[0] * off, pt.y - nb[1] * off)])
        add_seg(a, b, geom, KIND_CROSS, _name(d), length=2 * off)

    # samples
    smp_seg, smp_x, smp_y = [], [], []
    for i, c in enumerate(S_geom):
        xs, ys = _sample(LineString(c), SAMPLE_SPACING)
        smp_seg.append(np.full(len(xs), i, np.int32)); smp_x.append(xs); smp_y.append(ys)
    smp_seg = np.concatenate(smp_seg)
    smp_xy = np.column_stack([np.concatenate(smp_x), np.concatenate(smp_y)])
    smp_z = model.ground(smp_xy[:, 0], smp_xy[:, 1]) if model is not None else np.zeros(len(smp_seg))

    off = np.zeros(len(S_geom) + 1, np.int64)
    off[1:] = np.cumsum([len(c) for c in S_geom])
    net = Network(u=np.array(S_u, np.int32), v=np.array(S_v, np.int32), length=np.array(S_len, np.float32),
                  kind=np.array(S_kind, np.uint8), name=np.array(S_name, dtype=object), geom_off=off,
                  geom_xy=np.concatenate(S_geom), node_xy=np.array(node_xy, float),
                  smp_seg=smp_seg, smp_xy=smp_xy, smp_z=smp_z.astype(np.float32))
    log(f"network: {len(edges)} OSM ways ({len(offsets)} two-sided), {net.n_seg:,} segments, "
        f"{net.n_nodes:,} nodes, {len(smp_seg):,} sample points, {net.length.sum() / 1000:.1f} km")
    return net


MAJOR_ROADS = {"primary", "secondary", "trunk", "primary_link", "secondary_link", "trunk_link"}
# DCR parkways along the Charles with no sidewalks anywhere on the carriageway. OSM tags parts of them as plain
# `primary` without foot/sidewalk tags, and in Lower Allston the river path is up to ~350 m away, so the geometric
# rule below can't catch every piece. Pedestrians use the river paths and the mapped crossings (crossing nodes
# stay in the graph when the carriageway is dropped).
NO_SIDEWALK_PARKWAYS = {"Soldiers Field Road", "Storrow Drive", "James J. Storrow Memorial Drive"}


def _separately_walked_roads(G):
    """Road centrelines (would-be two-sided) whose pedestrians actually use separately mapped ways, but which
    lack the `sidewalk=separate` tag that would have kept them out of the walk graph:
      * parkway carriageways: a major road with no sidewalk tag running alongside a shared-use path
        (cycleway/path with foot=designated) for >= 60% of its length, e.g. Soldiers Field Road beside the
        Dr. Paul Dudley White path. Pedestrians aren't on the carriageway at all;
      * roads whose both sides have a mapped footway within 12 m of the +-6 m side line for >= 60% of their
        length (sidewalks mapped, tag missing): the synthetic sides would only duplicate them.
    Returns (edge keys to drop, counts by reason)."""
    from shapely import STRtree
    from shapely.geometry import LineString as LS
    shared, walk = [], []
    for u, v, k, d in G.edges(keys=True, data=True):
        if _is_two_sided(d) or _is_indoor(d):
            continue
        hw = set(_as_list(d.get("highway")))
        if "crossing" in _as_list(d.get("footway")):
            continue
        g = d.get("geometry") or LS([(G.nodes[u]["x"], G.nodes[u]["y"]), (G.nodes[v]["x"], G.nodes[v]["y"])])
        walk.append(g)
        if hw & {"cycleway", "path", "footway"} and set(_as_list(d.get("foot"))) & {"designated"}:
            shared.append(g)
    t_shared, t_walk = STRtree(shared), STRtree(walk)

    def near_frac(tree, geoms, line, dmax):
        if line.is_empty or line.length == 0 or not len(geoms):
            return 0.0
        xs, ys = _sample(line, 8.0)
        from shapely import points
        pts = points(xs, ys)
        idx, dist = tree.query_nearest(pts, max_distance=dmax, return_distance=True, all_matches=False)
        return len(np.unique(idx[0])) / len(pts)

    drop, why = [], {"parkway carriageway": 0, "sidewalks mapped separately": 0}
    for u, v, k, d in G.edges(keys=True, data=True):
        if not _is_two_sided(d):
            continue
        g = d.get("geometry") or LS([(G.nodes[u]["x"], G.nodes[u]["y"]), (G.nodes[v]["x"], G.nodes[v]["y"])])
        if g.length < 20:
            continue
        hw = set(_as_list(d.get("highway")))
        if _name(d) in NO_SIDEWALK_PARKWAYS:
            drop.append((u, v, k)); why["parkway carriageway"] += 1
            continue
        no_sw_tag = not any(_as_list(d.get(t)) for t in ("sidewalk", "sidewalk:both", "sidewalk:left", "sidewalk:right"))
        if hw & MAJOR_ROADS and no_sw_tag and near_frac(t_shared, shared, g, 40.0) >= 0.6:
            drop.append((u, v, k)); why["parkway carriageway"] += 1
            continue
        if all(near_frac(t_walk, walk, g.offset_curve(sg * SIDE_OFFSET), 12.0) >= 0.6 for sg in (1, -1)):
            drop.append((u, v, k)); why["sidewalks mapped separately"] += 1
    return drop, why


def _sample(line, spacing):
    L = line.length
    n = max(1, int(round(L / spacing)))
    d = (np.arange(n) + 0.5) * L / n
    pts = [line.interpolate(t) for t in d]
    return np.array([p.x for p in pts]), np.array([p.y for p in pts])


def _bearing_out(g: LineString, from_start: bool) -> float:
    """Math angle (rad, CCW from east) of the way leaving its start (or end) node."""
    L = g.length
    s = min(5.0, L)
    if from_start:
        a, b = g.interpolate(0), g.interpolate(s)
    else:
        a, b = g.interpolate(L), g.interpolate(L - s)
    return math.atan2(b.y - a.y, b.x - a.x)


def _normal(g: LineString, t: float):
    """Unit left normal of the line at distance t."""
    L = g.length
    a, b = g.interpolate(max(0, t - 1)), g.interpolate(min(L, t + 1))
    dx, dy = b.x - a.x, b.y - a.y
    h = math.hypot(dx, dy) or 1.0
    return -dy / h, dx / h
