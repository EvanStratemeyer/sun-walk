import pytest

from sunwalk.network import NETWORK_PATH

pytestmark = pytest.mark.skipif(not NETWORK_PATH.exists(), reason="network not built")


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient
    from sunwalk.app import app
    return TestClient(app)


def test_index_and_meta(client):
    assert "Sun Walk" in client.get("/").text
    assert client.get("/static/vendor/leaflet/leaflet.js").status_code == 200
    assert client.get("/static/vendor/leaflet/leaflet.css").status_code == 200
    m = client.get("/api/meta?date=2026-12-02").json()
    assert m["sunset"].startswith("16:1") and m["n_segments"] > 1000


def test_route_endpoint(client):
    body = {"start": [42.3495, -71.0780], "end": [42.3540, -71.0710], "date": "2026-12-02",
            "depart_time": "14:30", "sun_weight": 1.0}
    r = client.post("/route", json=body)
    assert r.status_code == 200, r.text
    j = r.json()
    R, S = j["route"], j["shortest"]
    for k in ("segments", "distance_m", "time_min", "sun_pct", "arrive"):
        assert k in R and k in S
    assert R["distance_m"] <= 1.6 * S["distance_m"] + 1e-6
    assert R["sun_pct"] >= S["sun_pct"]
    body["sun_weight"] = 0.0
    j0 = client.post("/route", json=body).json()
    assert j0["route"]["distance_m"] == j0["shortest"]["distance_m"]
    assert j0["same_as_shortest"] is True and "same_as_shortest" in j


def test_page_explains_identical_routes(client):
    page = client.get("/").text
    assert "same_as_shortest" in page and "No sunnier route within" in page


def test_route_rejects_outside_area(client):
    r = client.post("/route", json={"start": [42.30, -71.0], "end": [42.35, -71.08], "depart_time": "15:00"})
    assert r.status_code == 400


def test_sun_and_overlay(client):
    j = client.get("/api/sun?date=2026-12-02&time=15:12").json()
    assert len(j["sun"]) == client.get("/api/meta").json()["n_segments"]
    r = client.get("/api/overlay.png?date=2026-12-02&time=15:12")
    assert r.status_code == 200 and r.content[:4] == b"\x89PNG"
