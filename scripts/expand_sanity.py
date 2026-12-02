"""Expansion sanity checks -> out/expand_sanity.txt

1. Walkway sun (length-weighted) from sunset-120 to sunset, per neighbourhood, on three dates.
2. Spot checks: Comm Ave through BU, Beacon St in Brookline, Harvard Ave in Allston. Walkway segments within
   25 m of the named street centreline, split by side of the street.
3. Routes BU -> Coolidge Corner and Allston -> Back Bay at several slider values (through POST /route).
"""
import numpy as np
import pandas as pd

from sunwalk.config import OUT
from sunwalk.geo import to_lonlat, to_xy
from sunwalk.model import ShadeModel
from sunwalk.network import Network
from sunwalk.router import Router
from sunwalk.sun import sunset

DATES = ["2026-03-20", "2026-06-21", "2026-12-02"]
REGIONS = {"Back Bay": (42.344, 42.356, -71.092, -71.068), "BU / Kenmore": (42.346, 42.356, -71.120, -71.092),
           "Allston": (42.349, 42.370, -71.140, -71.112)}
PLACES = {"BU (Marsh Plaza)": (42.3503, -71.1054), "Coolidge Corner": (42.3420, -71.1212),
          "Allston (Harvard & Brighton Aves)": (42.3529, -71.1318), "Back Bay (Copley Sq)": (42.3499, -71.0770),
          "Brookline Village": (42.3327, -71.1167), "Esplanade (Hatch Shell)": (42.3568, -71.0742)}
ROUTES = [("BU (Marsh Plaza)", "Coolidge Corner"), ("Allston (Harvard & Brighton Aves)", "Back Bay (Copley Sq)")]
SPOTS = [  # street, lon range, "side" split: 'ns' for an east-west street, 'ew' for a north-south one, town filter
    ("Commonwealth Avenue", "Comm Ave through BU", (-71.1175, -71.0960), "ns", "Boston"),
    ("Beacon Street", "Beacon St in Brookline", (-71.1400, -71.1050), "ns", "Brookline"),
    ("Harvard Avenue", "Harvard Ave in Allston", (-71.1400, -71.1200), "ew", "Boston"),
]


def regions_of(net):
    import geopandas as gpd
    from shapely import contains_xy
    mid = np.array([net.coords(i).mean(0) for i in range(net.n_seg)])
    lon, lat = map(np.asarray, to_lonlat(mid[:, 0], mid[:, 1]))
    towns = gpd.read_file("data/osm_towns.gpkg")
    brook = contains_xy(towns[towns.name == "Brookline"].geometry.iloc[0], lon, lat)
    reg = np.full(net.n_seg, "rest of Boston (Fenway, Longwood, ...)", dtype=object)
    for k, (a, b, c, d) in REGIONS.items():
        reg[(lat >= a) & (lat < b) & (lon >= c) & (lon < d) & ~brook] = k
    reg[brook] = "North Brookline"
    return reg, mid, lon, lat, brook


def side_split(net, mid, street, lon_rng, mode, town_mask):
    """Segments within 25 m of the named centreline; returns (masks for the two sides, side labels)."""
    import geopandas as gpd
    from shapely import STRtree, points
    st = gpd.read_file("data/osm_streets.gpkg")
    st = st[st.name == street].to_crs("EPSG:6348")
    lines = list(st.geometry)
    tree = STRtree(lines)
    pts = points(mid[:, 0], mid[:, 1])
    idx, d = tree.query_nearest(pts, max_distance=25, return_distance=True, all_matches=False)
    seg_i, line_i = idx
    lon, _ = to_lonlat(mid[:, 0], mid[:, 1])
    lon = np.asarray(lon)
    keep = (lon[seg_i] > lon_rng[0]) & (lon[seg_i] < lon_rng[1]) & town_mask[seg_i]
    seg_i, line_i = seg_i[keep], line_i[keep]
    side = np.zeros(len(seg_i))
    for k, (s, li) in enumerate(zip(seg_i, line_i)):
        g = lines[li]
        t = g.project(pts[s])
        a, b = g.interpolate(max(t - 2, 0)), g.interpolate(min(t + 2, g.length))
        dx, dy = b.x - a.x, b.y - a.y
        px, py = mid[s, 0] - a.x, mid[s, 1] - a.y
        cross = dx * py - dy * px  # >0: left of the line's direction
        # turn left/right into north/south (or east/west) using the line direction
        if mode == "ns":
            side[k] = np.sign(cross) * (1 if dx > 0 else -1)   # +1 north
        else:
            side[k] = np.sign(cross) * (-1 if dy > 0 else 1)   # +1 east
    labels = ("north", "south") if mode == "ns" else ("east", "west")
    m1 = np.zeros(net.n_seg, bool); m1[seg_i[side > 0]] = True
    m2 = np.zeros(net.n_seg, bool); m2[seg_i[side < 0]] = True
    return (m1, m2), labels


def main():
    net = Network.load()
    model = ShadeModel()
    router = Router(net, model)
    reg, mid, lon, lat, brook = regions_of(net)
    L = net.length
    out = []
    P = lambda s="": (print(s), out.append(s))

    P("# 1. Walkway sun (% of walkway length, direct beam) vs minutes before sunset, by neighbourhood")
    for date in DATES:
        sm = router.sunmap(date)
        S = sm.sun
        mins = ((sm.times - sm.times[-1]) // 60).astype(int)
        pick = [0, 6, 12, 18, 22, 24]  # -120, -90, -60, -30, -10, 0
        rows = {}
        for r in sorted(set(reg)):
            m = reg == r
            frac = (S[:, m] * L[m]).sum(1) / L[m].sum() * 100
            rows[f"{r} ({L[m].sum() / 1000:.0f} km)"] = [round(float(frac[i]), 1) for i in pick]
            assert all(np.diff(frac[pick]) <= 0.5), (date, r, frac[pick])
        frac = (S * L).sum(1) / L.sum() * 100
        rows["WHOLE AREA"] = [round(float(frac[i]), 1) for i in pick]
        df = pd.DataFrame(rows, index=[f"{mins[i]:+d} min" for i in pick]).T
        P(f"\n{date} (sunset {sm.sunset:%H:%M})\n{df.to_string()}")
    P("\n-> sun falls toward sunset in every neighbourhood on every date (checked: never rises by >0.5 pt between samples)")

    P("\n# 2. Spot checks: % of the street's walkways in sun (side by side), sunset-120 .. sunset")
    for street, label, lon_rng, mode, town in SPOTS:
        town_mask = brook if town == "Brookline" else ~brook
        (m1, m2), labels = side_split(net, mid, street, lon_rng, mode, town_mask)
        P(f"\n{label}: {L[m1].sum():.0f} m {labels[0]} side, {L[m2].sum():.0f} m {labels[1]} side")
        for date in DATES:
            sm = router.sunmap(date)
            S = sm.sun
            sp = model  # noqa
            from sunwalk.sun import sun_position
            pos = sun_position(pd.to_datetime(sm.times, unit="s", utc=True).tz_convert("America/New_York"))
            cells = []
            for i in (0, 12, 18, 22):
                a = (S[i, m1] * L[m1]).sum() / max(L[m1].sum(), 1) * 100
                b = (S[i, m2] * L[m2]).sum() / max(L[m2].sum(), 1) * 100
                cells.append(f"{(i - 24) * 5:+d}min az{pos.azimuth.iloc[i]:.0f} alt{pos.altitude.iloc[i]:.0f}: "
                             f"{labels[0][0].upper()} {a:4.0f}% / {labels[1][0].upper()} {b:4.0f}%")
            P(f"  {date}: " + " | ".join(cells))

    P("\n# 3. Routes through POST /route (distance m, % in sun; shortest in brackets)")
    from fastapi.testclient import TestClient
    from sunwalk.app import app
    client = TestClient(app)
    for date, before in (("2026-03-20", 90), ("2026-06-21", 120), ("2026-12-02", 60), ("2026-12-02", 150)):
        dep = (sunset(date) - pd.Timedelta(minutes=before)).strftime("%H:%M")
        for a, b in ROUTES:
            cells, short = [], None
            for w in (0.0, 0.1, 0.25, 0.5, 1.0):
                j = client.post("/route", json={"start": PLACES[a], "end": PLACES[b], "date": date,
                                                "depart_time": dep, "sun_weight": w}).json()
                R, S_ = j["route"], j["shortest"]
                short = S_
                cells.append(f"w={w}: {R['distance_m']:.0f} m {R['sun_pct']:.0f}%" + (" =shortest" if j["same_as_shortest"] else ""))
                assert R["distance_m"] <= 1.6 * S_["distance_m"] + 1e-6
            P(f"{date} dep {dep} (sunset-{before}) {a} -> {b} [{short['distance_m']:.0f} m, {short['sun_pct']:.0f}%]\n   "
              + " | ".join(cells))
    (OUT / "expand_sanity.txt").write_text("\n".join(out) + "\n")


if __name__ == "__main__":
    main()
