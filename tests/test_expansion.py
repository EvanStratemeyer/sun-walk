"""Expanded study area (BU, Allston, North Brookline): coverage, routing, sun map and API checks."""
import numpy as np
import pytest

from sunwalk.config import BBOX, GRID_XMAX, GRID_XMIN, GRID_YMAX, GRID_YMIN, MAX_RAY_DIST
from sunwalk.geo import bbox_xy, to_lonlat
from sunwalk.network import KIND_SIDE, NETWORK_PATH, Network

needs_net = pytest.mark.skipif(not NETWORK_PATH.exists(), reason="network not built")

PLACES = {  # (lat, lon)
    "BU Marsh Plaza (Comm Ave)": (42.3503, -71.1054),
    "Kenmore Square": (42.3489, -71.0951),
    "Allston, Harvard Ave & Brighton Ave": (42.3529, -71.1318),
    "Packard's Corner": (42.3519, -71.1250),
    "Coolidge Corner": (42.3420, -71.1212),
    "Brookline Village": (42.3327, -71.1167),
    "Lower Allston riverside": (42.3647, -71.1195),
    "Esplanade (Hatch Shell)": (42.3568, -71.0742),
    "Copley Square": (42.3499, -71.0770),
}


def test_raster_buffers_cover_shadows_from_outside():
    x0, y0, x1, y1 = bbox_xy()
    assert GRID_XMIN <= x0 - MAX_RAY_DIST          # west: where the sun sets
    assert GRID_YMIN <= y0 - 600 and GRID_YMAX >= y1 + 400   # SW / NW
    assert GRID_XMAX >= x1 + 250
    assert BBOX["west"] <= -71.14 and BBOX["north"] >= 42.366 and BBOX["south"] <= 42.33


@pytest.fixture(scope="module")
def net():
    return Network.load()


@pytest.fixture(scope="module")
def router(net):
    from sunwalk.router import Router
    return Router(net)  # no shade model: precomputed dates only


@needs_net
@pytest.mark.parametrize("place", list(PLACES))
def test_places_are_on_the_network(router, place):
    _, d = router.snap(*PLACES[place])
    assert d < 30, f"{place} snaps {d:.0f} m away"


@needs_net
def test_riverside_paths_and_no_storrow_sidewalks(net):
    names = net.name.astype(str)
    assert net.length[names == "Dr. Paul Dudley White Path"].sum() > 5000
    # Storrow Drive / Soldiers Field Road carriageways must not get synthetic sidewalks
    for road in ("Storrow Drive", "Soldiers Field Road"):
        assert net.length[(names == road) & (net.kind == KIND_SIDE)].sum() < 50


@needs_net
@pytest.mark.parametrize("a,b", [("BU Marsh Plaza (Comm Ave)", "Coolidge Corner"),
                                 ("Allston, Harvard Ave & Brighton Ave", "Copley Square"),
                                 ("Brookline Village", "Kenmore Square")])
def test_routes_across_the_new_area(router, a, b):
    for w in (0.0, 0.5, 1.0):
        res = router.route(PLACES[a], PLACES[b], "2026-03-20", "17:20", w)
        R, S = res["route"], res["shortest"]
        assert 800 < S["distance_m"] < 6000
        assert R["distance_m"] <= 1.6 * S["distance_m"] + 1e-6
        if w == 0:
            assert res["same_as_shortest"] and R["distance_m"] == S["distance_m"]
        else:
            assert R["sun_pct"] >= S["sun_pct"] - 1e-6


@needs_net
def test_numba_search_matches_python_reference(router, net):
    rng = np.random.default_rng(5)
    ll = lambda i: tuple(reversed(to_lonlat(*net.node_xy[i])))
    for _ in range(6):
        a, b = rng.choice(router.snap_ids, 2)
        for w in (0.0, 0.7):
            router.use_numba = True
            A = router.route(ll(a), ll(b), "2026-03-20", "17:20", w)
            router.use_numba = False
            B = router.route(ll(a), ll(b), "2026-03-20", "17:20", w)
            router.use_numba = True
            assert A["route"]["distance_m"] == B["route"]["distance_m"]
            assert A["route"]["sun_pct"] == pytest.approx(B["route"]["sun_pct"], abs=0.05)


@needs_net
def test_knots_reproduce_sunmap_lookup(router):
    sm = router.sunmap("2026-03-20")
    assert sm.precomputed
    t0 = int(sm.times[3]) + 77
    kt, kv = sm.knots(t0, t0 + 1800)
    for t in (t0, t0 + 400, t0 + 1234):
        i = np.searchsorted(kt, t, side="right") - 1
        f = (t - kt[i]) / (kt[i + 1] - kt[i])
        np.testing.assert_allclose(kv[i] * (1 - f) + kv[i + 1] * f, sm.at(t), atol=1e-5)


@needs_net
def test_sun_drops_toward_sunset_everywhere(router, net):
    """Walkway sun fraction (length-weighted) falls from sunset-120 to sunset in every part of the area."""
    lon, lat = to_lonlat(net.node_xy[net.u, 0], net.node_xy[net.u, 1])
    lon, lat = np.asarray(lon), np.asarray(lat)
    parts = {"west (Allston/Brookline)": lon < -71.11, "east (Back Bay/Fenway)": lon >= -71.11}
    for date in ("2026-03-20", "2026-12-02"):
        sm = router.sunmap(date)
        S = sm.sun
        for name, m in parts.items():
            frac = (S[:, m] * net.length[m]).sum(1) / net.length[m].sum()
            assert frac[0] > frac[len(frac) // 2] > frac[-1] - 1e-9, (date, name, frac.round(3))
            assert frac[-1] < 0.01


@needs_net
def test_api_meta_outline_and_view_overlay():
    from fastapi.testclient import TestClient
    from sunwalk.app import app
    c = TestClient(app)
    m = c.get("/api/meta?date=2026-03-20").json()
    ring = np.array(m["outline"][0])
    assert ring[:, 0].min() >= BBOX["south"] - 1e-6 and ring[:, 1].min() >= BBOX["west"] - 1e-6
    r = c.get("/api/overlay.png?date=2026-03-20&time=17:56&s=42.340&w=-71.125&n=42.345&e=-71.115")
    assert r.status_code == 200 and r.content[:4] == b"\x89PNG"
    s, w, n, e = map(float, r.headers["x-bounds"].split(","))
    assert s <= 42.340 and n >= 42.345 and w <= -71.125 and e >= -71.115
    assert c.get("/api/overlay_bounds?s=40&w=-80&n=40.1&e=-79.9").status_code == 400
    body = {"start": list(PLACES["Allston, Harvard Ave & Brighton Ave"]), "end": list(PLACES["Coolidge Corner"]),
            "date": "2026-03-20", "depart_time": "17:20", "sun_weight": 0.5}
    assert c.post("/route", json=body).status_code == 200
