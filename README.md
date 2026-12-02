# ☀ Sun Walk

**Find the sunniest walking route** through Back Bay, Fenway & Kenmore, Boston University, Allston and North Brookline.
Pick a start and a destination and Sun Walk picks the streets, and the side of the street, that keep you in the sun,
using the real shadows of every building and tree.

**Open it:** `https://YOUR-USERNAME.github.io/sun-walk/` (see [DEPLOY.md](DEPLOY.md)). It's an installable web app:
add it to your home screen and it works offline for the days you've opened.

![Sun Walk on a phone: first open, and a planned route](out/deploy_mobile_mock.png)

*Phone layout (390 × 844), drawn from the real walkway network, sun map and router output. A layout render, not a
browser screenshot: the live app has OpenStreetMap tiles underneath. On 20 March at 17:00 the BU → Coolidge Corner walk
gets 43% sun instead of 29% for 95 extra metres.*

## How to use it

1. Tap **◎ Use my location** (or tap the map) to set the start **A**, then tap the destination **B**.
2. Choose **Shortest**, **Some sun** or **Max sun**. Some sun takes the cheap sunny detours, about 70% of the possible extra sun
   for ~2.5% more distance on average (Max sun: ~8%). Max sun goes further but never beyond 1.6× the shortest distance.
3. The route is drawn gold where you'll be in sun and grey in shade, over the shortest route in faded blue. The card
   compares the two: distance, minutes, arrival time and % in sun.
4. The time defaults to now (or, after sunset, an hour before tomorrow's sunset). Change the date and time to plan ahead:
   any day of the year, from noon to sunset. Yellow lines show every walkway in sun at that moment.

When there is nothing to gain (common near sunset in December) it says **"No sunnier route within 1.6× distance at this time"**.

## How it works

- **3D model.** USGS 3DEP airborne LiDAR (2021, ~15 points/m²) gives a 1 m surface of buildings, trees and ground over
  ~40 km². Buildings finished after 2021 (BU's Center for Computing & Data Sciences, Raffles, The Lyra, …) are added from
  OpenStreetMap heights.
- **Walkways.** OpenStreetMap sidewalks, paths and crossings, plus both sides of streets whose sidewalks aren't mapped:
  96,165 pieces of ~10 m, 939 km in total.
- **Sun maps.** For every day of the year, every 10 minutes from noon to sunset, rays are traced from points every 2 m
  along each walkway toward the sun (sun position by NREL SPA). Buildings block the sun fully. Tree crowns pass 60% of it
  when bare (Nov–Apr) and 15% in leaf. Results are stored as 4-bit values in one ~0.5–1 MB file per day.
- **Routing, on the phone.** A time-aware Dijkstra search with cost `length × (1 + w·K·shade)`, with the sun looked up at
  the moment you'd reach each piece of walkway. Routes are capped at 1.6× the shortest. It runs in JavaScript in the
  browser in a few milliseconds and matches the Python reference router exactly (automated test on 48 random walks).
- **No server.** GitHub Pages serves static files; a service worker keeps the app, the network and the days you've
  opened for offline use.

Details: [DECISIONS.md](DECISIONS.md) (every modelling choice), [PERFORMANCE.md](PERFORMANCE.md), [SUMMARY.md](SUMMARY.md).

## Credits and limits

- Map data and walkways © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), ODbL. Map tiles: OpenStreetMap.
- Buildings, trees and terrain: USGS 3D Elevation Program, `MA_CentralEastern_1_2021` LiDAR (public domain).
- Sun position: pvlib (NREL SPA). Map library: Leaflet (BSD-2).
- Limits: LiDAR from 2021 plus OSM-patched newer buildings; tree transparency is a guess; direct sun only (no reflections,
  awnings or scaffolding); no Cambridge yet; mid-block crossings aren't checked for legality.

A fun personal project, not a navigation product. Watch the traffic, not the sun.

## Run it locally

```bash
python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt

# the static app exactly as published (any static file server works)
cd site && python3 -m http.server 8000          # → http://localhost:8000

# or the original FastAPI app (server-side routing, shadow raster overlay), which also serves the static app at /app/
.venv/bin/uvicorn sunwalk.app:app --port 8000   # → http://localhost:8000 and http://localhost:8000/app/
```

The FastAPI app needs the rasters and network built locally (below); the static app only needs what's in `site/`.

### Rebuilding the data (needs internet once, ~1 h, ~4 GB of cache)

```bash
.venv/bin/python -m scripts.fetch_osm                     # OSM walk network, buildings, streets, town outlines
.venv/bin/python -m scripts.build_terrain_lidar           # 1 m DSM/DTM from USGS 3DEP LiDAR (~7 min)
.venv/bin/python -m scripts.patch_buildings               # burn post-2021 OSM buildings into the DSM
.venv/bin/python -m scripts.build_sunmap --rebuild-network --monthly 2026   # network + server sun maps
.venv/bin/python -m scripts.build_site_data               # site/data: network.bin + 365 daily sun maps (~25 min)
.venv/bin/python -m scripts.make_icons                    # app icons
```

### Tests

```bash
.venv/bin/python -m pytest -q        # Python tests, incl. the JS-vs-Python router check (needs node ≥ 18)
node tests/js/page_smoke.js          # drives the page's JavaScript (load, locate, plan, switch day, offline)
node tests/js/bench.js               # browser-router speed in node
```

## Layout

```
site/      the published app: index.html, js/core.js (data decoding + router), js/app.js (UI), sw.js,
           manifest.webmanifest, icons/, vendor/leaflet, data/ (manifest.json, network.bin, sun/MM-DD.bin)
sunwalk/   Python: sun position, LiDAR reader, ray marcher, walk network, sun maps, router, FastAPI app
scripts/   data builders, renders, tuning and benchmarks
tests/     pytest suite; tests/js/ node harnesses
out/       renders and reports referenced from the docs
```
