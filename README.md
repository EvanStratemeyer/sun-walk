# Sun Walk — sunniest walking route around sunset (Back Bay, BU, Allston & North Brookline)

Pick a start, a destination, a date and a departure time. Sun Walk finds the route, including
which side of the street to walk on, that keeps you in direct sun the longest. A slider sets how
much extra distance you'll accept for sun (capped at 1.6× the shortest route). Shadows come from
real USGS LiDAR (buildings and trees) ray-traced against the sun position for every minute of the walk.

Area: Back Bay, Fenway/Kenmore, Boston University's Charles River campus, Allston (incl. Lower Allston to the river)
and North Brookline (Coolidge Corner, Beacon St, Brookline Village): bbox lat 42.329–42.370, lon −71.140 to −71.068,
clipped to Boston + Brookline (no Cambridge). Route planning only (no live navigation), walks to a destination only.

## Setup (macOS / Linux, Python ≥ 3.11)

```bash
cd sun-walk
python3.12 -m venv .venv            # or python3.11
.venv/bin/pip install -r requirements.txt
```

> If pip fails with `SSLCertVerificationError` (seen inside a sandbox), add `--use-deprecated=legacy-certs`.

## Build the data (about 25 minutes, needs internet once; ~4 GB of cache, ~2.5 GB RAM peak)

```bash
# 1. OSM walking network (incl. riverside shared-use paths), buildings, street names, town boundaries
#    (not committed: ~30 MB; Overpass can take 5-15 min)
.venv/bin/python -m scripts.fetch_osm

# 2. 1 m DSM + DTM from USGS 3DEP LiDAR (MA_CentralEastern_1_2021, Entwine point tiles on AWS)
#    downloads ~18,000 LAZ octree nodes / 710 M points (cached in data/cache/ept/, ~3.5 GB), ~7 min;
#    prints a per-250 m coverage check (only Charles River water is sparse)
.venv/bin/python -m scripts.build_terrain_lidar
#    fallback if LiDAR is unavailable: OSM buildings extruded on flat ground
#    .venv/bin/python -m scripts.build_terrain_osm --use

# 3. Walk network with both sides of the street (~15 s) + sun maps (~2 s per date: today, the 21st of every month)
.venv/bin/python -m scripts.build_sunmap --rebuild-network
.venv/bin/python -m scripts.build_sunmap --monthly 2026

# 4. (optional) re-tune the router's K (~15 min)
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

Any date works. Dates without a precomputed sun map are computed on first use (~2.5 s); departures outside the
precomputed sunset−2 h window compute their 5-minute slices on first use (~1 s per walk).
When the sunny route comes out identical to the shortest one, the page says so ("No sunnier route within 1.6×
distance at this time"). That's common in December, when almost every walkway is in shade.

## API

`POST /route`
```json
{"start": [42.3478, -71.0873], "end": [42.3521, -71.0706],
 "date": "2026-12-02", "depart_time": "14:42", "sun_weight": 1.0}
```
returns `route` and `shortest`, each with `segments` (lat/lon polyline, `sun` fraction, length, kind, street name),
`distance_m`, `time_min`, `arrive`, `sun_pct`, `sun_m`, `shade_m`, plus `sunset`, `K`, the effective weight used,
`max_detour` and `same_as_shortest`.

Also: `GET /api/meta?date=`, `GET /api/segments`, `GET /api/sun?date=&time=HH:MM` (per-segment sun 0–100),
`GET /api/overlay.png?date=&time=[&s=&w=&n=&e=]` (shadow raster for a view, default the whole bbox; the exact
image bounds are in the `X-Bounds` header and `GET /api/overlay_bounds?s=&w=&n=&e=`).

## Scripts producing the pictures in `out/`

| command | output |
|---|---|
| `python -m scripts.m1_render [date] [min_before_sunset]` | `m1_backbay_shade.png/.html` (shade map, default today at sunset−60) |
| `python -m scripts.m2_render <date>` | `m2_sunmap_<date>.png` (sun map over the window) |
| `python -m scripts.sanity_m2 [dates]` | `m2_sanity.txt` (sun vs time; north vs south sidewalks) |
| `python -m scripts.tune_k` | `m3_tune_k.txt`, `data/router_k.json` |
| `python -m scripts.m4_demo` | `m4_route_*.png`, `m4_routes.txt` (example routes via the API) |
| `python -m scripts.m5_render` | `m5_*.png` (monthly sun curves, shadow overlay) |
| `python -m scripts.diag_slider` | slider check (`out/step0_diag_slider.txt`) |
| `python -m scripts.expand_render` | `expand_shade.png` (whole area, 20 Mar sunset−60), `expand_route_*.png`, `expand_routes.txt` |
| `python -m scripts.expand_sanity` | `expand_sanity.txt` (sun vs time by neighbourhood, street spot checks, routes × slider) |
| `python -m scripts.bench_router` | `expand_router_speed.txt` (old pure-Python vs numba router) |
| `python -m scripts.expand_perf` | `expand_perf.txt` (API timings, memory) |

The `m1`–`m5` pictures are from the original Back Bay build and were not re-rendered.

## Tests

```bash
.venv/bin/python -m pytest -q
```

## Layout

```
sunwalk/  sun.py (pvlib) · shadow.py (numba ray marcher) · terrain.py · ept.py (LiDAR reader)
          model.py (terrain + sun + tree season) · network.py (two-sided segment graph)
          sunmap.py (precomputed sun fractions) · router.py (time-aware Dijkstra, numba) · app.py (FastAPI)
          area.py (study-area outline)
static/   index.html (Leaflet UI), vendor/leaflet
scripts/  data builders, renders, tuning
data/     study_area.geojson, router_k.json (committed); OSM extracts, rasters, network, sun maps, caches (generated)
```

See DECISIONS.md for the choices made, PROGRESS.md for milestone notes and SUMMARY.md for the overview.
