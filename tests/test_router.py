import numpy as np
import pandas as pd
import pytest

from sunwalk.config import TZ
from sunwalk.geo import to_lonlat
from sunwalk.network import NETWORK_PATH, Network
from sunwalk.router import Router


class FakeSunMap:
    """Constant-in-time sun fractions."""
    def __init__(self, sun, date="2026-12-02"):
        self.sun_vec = np.asarray(sun, np.float32)
        self.date = date
        self.sunset = pd.Timestamp(f"{date} 16:12").tz_localize(TZ)

    def at(self, when):
        return self.sun_vec

    def slices(self, t0, t1, step=60):
        ts = np.arange(t0, t1 + step, step)
        return ts, np.tile(self.sun_vec, (len(ts), 1))

    def knots(self, t0, t1):
        return np.array([t0, t1], np.float64), np.tile(self.sun_vec, (2, 1))


def two_route_net(detour=1.3):
    """A -> B directly (100 m, shady) or via C (100*detour m, sunny)."""
    x0, y0 = 328500.0, 4690500.0
    nodes = np.array([[x0, y0], [x0 + 100, y0], [x0 + 50, y0 + 50]])
    half = 100 * detour / 2
    u = np.array([0, 0, 2], np.int32); v = np.array([1, 2, 1], np.int32)
    length = np.array([100, half, half], np.float32)
    geom = [nodes[[0, 1]], nodes[[0, 2]], nodes[[2, 1]]]
    off = np.array([0, 2, 4, 6])
    return Network(u=u, v=v, length=length, kind=np.zeros(3, np.uint8), name=np.array(["", "", ""], dtype=object),
                   geom_off=off, geom_xy=np.concatenate(geom), node_xy=nodes, smp_seg=np.zeros(0, np.int32),
                   smp_xy=np.zeros((0, 2)), smp_z=np.zeros(0, np.float32))


def ll(net, i):
    lon, lat = to_lonlat(*net.node_xy[i])
    return (lat, lon)


@pytest.mark.parametrize("w,expect_sunny", [(0.0, False), (1.0, True)])
def test_weight_switches_route(w, expect_sunny):
    net = two_route_net(1.3)
    r = Router(net, K=4.0)
    r._sunmaps["2026-12-02"] = FakeSunMap([0.0, 1.0, 1.0])
    res = r.route(ll(net, 0), ll(net, 1), "2026-12-02", "15:00", w)
    R = res["route"]
    assert (R["sun_pct"] == 100.0) == expect_sunny
    assert R["distance_m"] == pytest.approx(130.0 if expect_sunny else 100.0, abs=0.5)
    assert res["shortest"]["distance_m"] == pytest.approx(100.0, abs=0.5)


def test_detour_guard_caps_at_1p6():
    net = two_route_net(2.0)  # sunny alternative is 2x longer
    r = Router(net, K=50.0)
    r._sunmaps["2026-12-02"] = FakeSunMap([0.0, 1.0, 1.0])
    res = r.route(ll(net, 0), ll(net, 1), "2026-12-02", "15:00", 1.0)
    assert res["route"]["distance_m"] <= 1.6 * res["shortest"]["distance_m"] + 1e-6


@pytest.mark.skipif(not NETWORK_PATH.exists(), reason="network not built")
def test_w0_equals_shortest_path_real_network():
    import networkx as nx
    net = Network.load()
    r = Router(net)
    G = nx.Graph()
    for u, v, l in zip(net.u, net.v, net.length):
        if not G.has_edge(u, v) or G[u][v]["w"] > l:
            G.add_edge(int(u), int(v), w=float(l))
    rng = np.random.default_rng(1)
    for _ in range(25):
        a, b = rng.choice(r.snap_ids, 2)
        if not nx.has_path(G, a, b):
            continue
        # search on node ids (several corner nodes of one intersection share a coordinate, so snapping a
        # node's own lat/lon may pick a sibling corner)
        cost, segs, _ = r._search(a, b, 0, np.array([0.0]), np.zeros((1, 1), np.float32), 0.0)
        assert cost == pytest.approx(nx.shortest_path_length(G, a, b, weight="w"), abs=0.2)
        assert float(net.length[segs].sum()) == pytest.approx(cost, abs=0.2)
        res = r.route(ll(net, a), ll(net, b), "2026-12-02", "15:00", 0.0)
        assert res["route"]["distance_m"] == res["shortest"]["distance_m"] and res["same_as_shortest"]


def test_same_as_shortest_flag():
    net = two_route_net(1.3)
    r = Router(net, K=4.0)
    r._sunmaps["2026-12-02"] = FakeSunMap([0.0, 1.0, 1.0])
    assert r.route(ll(net, 0), ll(net, 1), "2026-12-02", "15:00", 0.0)["same_as_shortest"] is True
    assert r.route(ll(net, 0), ll(net, 1), "2026-12-02", "15:00", 1.0)["same_as_shortest"] is False
    # everything in shade (e.g. December near sunset): nothing to trade, the page must be told
    r._sunmaps["2026-12-02"] = FakeSunMap([0.0, 0.0, 0.0])
    res = r.route(ll(net, 0), ll(net, 1), "2026-12-02", "15:00", 1.0)
    assert res["same_as_shortest"] is True and res["max_detour"] == 1.6
