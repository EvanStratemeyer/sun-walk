# Sun Walk — morning summary

All five milestones are done and committed (M1 → M5, one commit each). 18 tests pass. Everything runs on
**real USGS 3DEP LiDAR (2021)**; the OSM-buildings fallback is built but not used.

## What works

- **Sun/shade engine (M1).** pvlib sun position plus a numba ray marcher over a 1 m DSM/DTM built from
  101 M LiDAR points (buildings, trees, bridge decks). It applies the spec's rule exactly. On top of
  that, trees let some sun through by season (bare branches pass 60% per crown Nov–Apr, leaves 15%
  May–Oct). Tested against the NREL SPA reference and a synthetic 30 m box (shadow length and direction).
- **Sun map (M2).** 14,951 ten-metre walkway segments covering both sides of every street. Back Bay's
  sidewalks are mapped separately in OSM, so those are used directly; roads without mapped sidewalks
  get synthetic ±6 m sides with crossings. Sun fraction is computed every 5 min from sunset−2 h to
  sunset, at 0.3 s per date.
- **Router (M3).** Time-aware Dijkstra with cost `length·(1 + w·shade·K)`, **K = 20** (tuned), and a
  hard 1.6× detour guard. Each query takes ~75 ms. w = 0 gives exactly the shortest path (verified
  against networkx).
- **App (M4).** FastAPI `POST /route` plus a Leaflet page: click A and B, choose date and time, set
  the sun slider, press Plan walk. The route is drawn gold/grey for sun/shade over the faded
  shortest route, with a stats box and a minute-by-minute shade scrubber.
- **Extras (M5).** Sun maps for the 21st of every month with a date picker (any other date is computed
  on demand), a semi-transparent shadow-raster overlay, and performance notes with a plan for all
  of Boston (`PERFORMANCE.md`).

Example (`out/m4_routes.txt`), Hynes → Public Garden:
- **20 Mar, 17:16:** the sunny route is 1,916 m with **74% sun**, versus 1,458 m and 14% sun for the shortest route (+31% distance).
- **2 Dec, 14:42:** the sunny route is 36% sun versus 8% for the shortest; it detours to the Southwest Corridor, which lines up with the low December sun.

## How to run

```bash
cd ~/sun-walk
.venv/bin/uvicorn sunwalk.app:app --port 8000      # then open http://localhost:8000
.venv/bin/python -m pytest -q                      # tests
```
Everything is already built in this checkout. On a fresh clone, follow README.md: `pip install -r
requirements.txt`, then `scripts.build_terrain_lidar` (~1 min), then `scripts.build_sunmap`.

## Pictures in `out/`

| file | what |
|---|---|
| `m1_backbay_shade.png` / `.html` | shade map, today (2 Dec) 15:12 = sunset−60 min |
| `m2_sunmap_2026-12-02.png`, `m2_sunmap_2026-03-20.png` | per-segment sun over the 2 h window |
| `m4_route_*.png` | four example routes (Dec, Mar, Jun, Sep) through the real `/route` code |
| `m5_monthly_sun.png` | % of walkways in sun vs minutes before sunset, per month; Comm Ave north vs south side |
| `m5_overlay_*.png` | the shadow-raster overlay as served to the map |
| `m2_sanity.txt`, `m3_tune_k.txt`, `m4_routes.txt`, `m5_monthly.txt` | numbers behind the checks |

These are matplotlib renderings, **not browser screenshots** (see known issues).

## Sanity checks (details in PROGRESS.md)

- ✅ **Sunny fraction drops toward sunset** on every date tested. On 2 Dec: 13.3% → 5.9% → 0.6% → 0%.
- ✅ **w = 0 equals the shortest path.**
- ✅/⚠️ **North side of east–west streets sunnier late in the day: true in December** for Comm Ave,
  Boylston, Newbury, Beacon and Marlborough (Comm Ave 7.3% vs 1.6%). **From March to September it
  reverses, and that is real geometry, not a bug.** The Back Bay grid runs at 252–255°. When the
  late sun is south of that axis (Oct–Feb, azimuth 216–257°), the north sidewalk is lit. When it
  is north of it (Mar–Sep, 250–303°), the north side sits in its own buildings' shadow.

## Data status

- **Buildings and terrain: real LiDAR**, USGS 3DEP `MA_CentralEastern_1_2021`. rockyweb.usgs.gov
  rate-limited the tile downloads (HTTP 429), so I read the same dataset from its Entwine (EPT)
  copy on AWS with a small reader I wrote (`sunwalk/ept.py`; PDAL isn't pip-installable).
- **Trees: modelled from the LiDAR, not missing.** Their transmittance values (0.6 / 0.15) are
  educated guesses.
- **OSM-buildings fallback**: implemented (`scripts/build_terrain_osm.py`) but unused. Only 2% of
  OSM buildings here have a height tag.

## Known issues

1. **I haven't clicked through the UI in a real browser.** The build sandbox blocks local ports
   and Chrome. The API is tested with TestClient. The page's JavaScript was run in node against
   real API responses with a stubbed DOM and Leaflet (load → scrub → click → plan → stats all
   worked), but please open it and look.
2. **December is bleak.** At sunset−60 min the sun is 8° high and ~20° off the street grid, so
   only about 6% of walkways are sunny. Routes find what sun there is, usually along the Pike or
   the Southwest Corridor.
3. **The slider is front-loaded.** With K = 20, most of the gain arrives by w ≈ 0.2–0.5. In the
   examples, w = 0.5 and w = 1 often give the same route. That follows from the spec's linear
   formula; a nonlinear slider mapping would feel better.
4. **"Sun" means direct beam only.** No diffuse light or glass reflections. LiDAR class 1 (awnings,
   scaffolding, bus shelters, cars) is ignored. The LiDAR is from 2021, so newer buildings are missing.
5. **Network quirks.** Start and end snap to the nearest node (up to ~30 m away near big plazas). Synthetic
   mid-block crossings aren't checked for legality. Indoor mall corridors are routable (always shade).
   Rays that leave the raster (~300–400 m beyond the bbox) count as unobstructed.
6. **Time-dependent search is approximate.** Dijkstra on cost with times derived from distance is
   the usual heuristic, not an exact time-dependent optimum.
7. **Install inside a sandbox.** pip needed `--use-deprecated=legacy-certs` there; a normal shell shouldn't.
   The LiDAR cache in `data/cache/ept` (515 MB, gitignored) can be deleted once the rasters are built.

## Three next steps I'd recommend

1. **Ground-truth and calibrate.** Walk Comm Ave, Newbury and Boylston with phone photos at a few
   timestamps, or compare against aerial/street imagery with visible shadows. Calibrate the tree
   transmittance and check edge cases (awnings, the Pike bridges, the Prudential podium).
2. **Make the trade-off legible.** Use a nonlinear slider, or present options like "+2 min → +6 min
   of sun". Add partial-segment start/end snapping and address search. Then add the time-budget
   loop mode, which reuses the same router and sun map.
3. **Scale out.** Index sun tables by (azimuth, altitude) instead of date, so one table covers every
   day. Add A* with a 1.6× ellipse bound, vector tiles for the UI, and tiled LiDAR processing. Then
   the same pipeline covers all of Boston (`PERFORMANCE.md` estimates ~2 h of compute and ~2 GB
   of tables).
