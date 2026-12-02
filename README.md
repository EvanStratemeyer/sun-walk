# Sun Walk — sunniest walking route around sunset (Back Bay, Boston)

Pick a start, a destination, a date and a departure time. Sun Walk finds the route, including
which side of the street to walk on, that keeps you in direct sun the longest. A slider sets how
much extra distance you'll accept for sun (capped at 1.6× the shortest route). Shadows come from
real USGS LiDAR (buildings and trees) ray-traced against the sun position for every minute of the walk.

Prototype scope: Back Bay only (lat 42.344–42.356, lon −71.092 to −71.068), route planning only
(no live navigation), walks to a destination only.

## Setup (macOS / Linux, Python ≥ 3.11)

```bash
cd sun-walk
python3.12 -m venv .venv            # or python3.11
.venv/bin/pip install -r requirements.txt
```

> If pip fails with `SSLCertVerificationError` (seen inside a sandbox), add `--use-deprecated=legacy-certs`.

## Build the data (about 2–3 minutes, needs internet once)

```bash
# 1. OSM walking network, buildings and street names (already committed in data/; re-run to refresh)
.venv/bin/python -m scripts.fetch_osm

# 2. 1 m DSM + DTM from USGS 3DEP LiDAR (MA_CentralEastern_1_2021, Entwine point tiles on AWS)
#    downloads ~2,900 small LAZ tiles (cached in data/cache/ept/), ~1 min
.venv/bin/python -m scripts.build_terrain_lidar
#    fallback if LiDAR is unavailable: OSM buildings extruded on flat ground
#    .venv/bin/python -m scripts.build_terrain_osm --use

# 3. Walk network with both sides of the street + sun maps (today, and the 21st of every month)
.venv/bin/python -m scripts.build_sunmap
.venv/bin/python -m scripts.build_sunmap --monthly 2026

# 4. (optional) re-tune the router's K (~5 min)
.venv/bin/python -m scripts.tune_k
```

## Run the app

```bash
.venv/bin/uvicorn sunwalk.app:app --port 8000
```

Open **http://localhost:8000**.

1. Click the map for the start (A), click again for the destination (B). Drag the markers to adjust; a third click starts over.
2. Pick a date (or a precomputed one from the list) and a departure time. The default is 60 min before sunset.
3. Set the sun slider: 0 is the shortest route, 1 is the most sun within 1.6× the distance.
4. Press **Plan walk**. The route is drawn gold where you'll be in sun and grey where in shade; the shortest route is the faded blue line underneath. The stats box compares the two.
5. Drag the **shade preview** scrubber at the bottom to see every walkway's sun state for any minute. Tick "shadow raster" for a semi-transparent shadow overlay.

Any date works. Dates without a precomputed sun map are computed on first use (~0.5 s).

## API

`POST /route`
```json
{"start": [42.3478, -71.0873], "end": [42.3521, -71.0706],
 "date": "2026-12-02", "depart_time": "14:42", "sun_weight": 1.0}
```
returns `route` and `shortest`, each with `segments` (lat/lon polyline, `sun` fraction, length, kind, street name),
`distance_m`, `time_min`, `arrive`, `sun_pct`, `sun_m`, `shade_m`, plus `sunset`, `K` and the effective weight used.

Also: `GET /api/meta?date=`, `GET /api/segments`, `GET /api/sun?date=&time=HH:MM` (per-segment sun 0–100),
`GET /api/overlay.png?date=&time=` (shadow raster for the bbox).

## Scripts producing the pictures in `out/`

| command | output |
|---|---|
| `python -m scripts.m1_render [date] [min_before_sunset]` | `m1_backbay_shade.png/.html` (shade map, default today at sunset−60) |
| `python -m scripts.m2_render <date>` | `m2_sunmap_<date>.png` (sun map over the window) |
| `python -m scripts.sanity_m2 [dates]` | `m2_sanity.txt` (sun vs time; north vs south sidewalks) |
| `python -m scripts.tune_k` | `m3_tune_k.txt`, `data/router_k.json` |
| `python -m scripts.m4_demo` | `m4_route_*.png`, `m4_routes.txt` (example routes via the API) |
| `python -m scripts.m5_render` | `m5_*.png` (monthly sun curves, shadow overlay) |

## Tests

```bash
.venv/bin/python -m pytest -q
```

## Layout

```
sunwalk/  sun.py (pvlib) · shadow.py (numba ray marcher) · terrain.py · ept.py (LiDAR reader)
          model.py (terrain + sun + tree season) · network.py (two-sided segment graph)
          sunmap.py (precomputed sun fractions) · router.py (time-aware Dijkstra) · app.py (FastAPI)
static/   index.html (Leaflet UI), vendor/leaflet
scripts/  data builders, renders, tuning
data/     OSM extracts (committed); rasters, network, sun maps, caches (generated)
```

See DECISIONS.md for the choices made, PROGRESS.md for milestone notes and SUMMARY.md for the overview.
