# Decisions log

Choices made while building unattended, newest at the bottom of each section.

## Environment
- **Python 3.12** (3.11 not installed; 3.12.16 was the newest available). venv in `.venv/`, pinned `requirements.txt` from `pip freeze`.
- pip inside the sandbox fails with macOS trust errors (`SSLCertVerificationError OSStatus -26276`); install with
  `pip install --use-deprecated=legacy-certs ...` (uses certifi instead of the system keychain). On a normal machine plain `pip install -r requirements.txt` should work.
- **No PDAL**: it isn't pip-installable. LiDAR is read with `laspy` + `lazrs` and gridded with numpy/numba.
- Leaflet 1.9.4 is vendored in `static/vendor/leaflet/` (no CDN). Map tiles come from tile.openstreetmap.org at view time.

## Data
- **LiDAR source: USGS 3DEP `MA_CentralEastern_1_2021`** (newest coverage of Back Bay; ~15 pts/m², classified).
  TNM Access lists the tiles on rockyweb.usgs.gov, but rockyweb answered HTTP 429 (rate limiting) after the first request, so
  the same dataset is read from the **Entwine/EPT copy on AWS** (`s3-us-west-2.amazonaws.com/usgs-lidar-public/MA_CentralEastern_1_2021`).
  `sunwalk/ept.py` is a small EPT reader: walk the octree hierarchy, fetch every node intersecting the box, decode with laspy. 2,887 nodes / 101M points in the grid, ~60 s, cached in `data/cache/ept/`.
- **Fallback not needed**, but implemented anyway (`scripts/build_terrain_osm.py`, OSM building heights, 3.2 m/level, default 4 levels, flat ground, no trees) and written to `data/fallback/`. Only 2% of OSM buildings carry `height`, 14% `building:levels`, so LiDAR is far better.
- Raster grid: 1 m, EPSG:6348 (NAD83(2011) / UTM 19N, the LiDAR's native CRS), E 327200–330000, N 4689650–4691800. That is the study bbox (lat 42.344–42.356, lon −71.092–−71.068, unchanged) plus ~400 m on the west/south (where low sun comes from) and ~300 m on the east/north. Shadows from objects further than the buffer are missed (rays leaving the raster count as unobstructed).
- **DSM** = highest return per cell among classes 2 ground, 3/4/5 vegetation, 6 building, 9 water, 17 bridge. Class 1 (unclassified: cars, poles, clutter) and 7/18 (noise: some points at +1.8 km) excluded. Empty cells (7%) filled from the nearest cell.
- **DTM** = mean of class-2 ground per cell, except bridge decks (class 17) which replace ground so sidewalks on the Mass Ave / Pike bridges are at deck level; holes (49% — under buildings) filled by nearest neighbour, then a 3×3 mean.
- A second **building-only DSM** (classes 2, 6, 9, 17) is kept so vegetation can be treated separately.

## Shade model
- Spec rule implemented exactly in `shadow.in_shade` (binary, observer 1.5 m above DTM, 1 m step (0.5 m in tests), 800 m max, stop above tallest object, sun < 0.5° = shade). Used in the unit tests.
- **Trees are not solid walls.** With every LiDAR tree crown treated as opaque only 3% of walkways are sunny at sunset−60 min on 2 Dec, versus 14% without trees, and Boston street trees are bare in December. Routing uses `shadow.sun_transmittance`: buildings/ground block fully, each tree crown the ray crosses multiplies the direct sun by **0.6 in leaf-off months (Nov–Apr)** and **0.15 in leaf-on months (May–Oct)**. Setting the factor to 0 reproduces the spec rule exactly (tested). These numbers are educated guesses, not calibrated.
- Sun position: pvlib SPA at a single point (42.350, −71.080), apparent (refraction-corrected) elevation. Sunset from `sun_rise_set_transit_spa`.
- "Sun fraction" of a piece of walkway = mean direct-sun transmittance over sample points every ~2 m.

## Network (M2)
- **OSM sidewalks used where mapped.** OSMnx's `walk` network for Back Bay is dominated by separately mapped `footway=sidewalk` ways (129 km incl. paths) and `footway=crossing` links; the roads that have them (`sidewalk=separate`) are already excluded. So mapped sidewalks are used as-is and only road centrelines still in the walk network (7.5 km: Huntington Ave, courts, small streets, `residential/primary/secondary/tertiary/...` with no `footway` tag) are expanded into two synthetic sides.
- Synthetic sides: ±6 m offset, reduced to 4.5 m or 3 m when 6 m puts the side inside a building (LiDAR building height > 2.5 m). Corner model at intersections (ways sorted by angle; a side attaches to the corner on its side; crossing a two-sided road links the corners either side, length 2×offset; single-sided ways merge the corners around them). Mid-block crossings every ~100 m, none within 40 m of an end. No check whether a crossing is legal or signalised.
- `service` ways (Back Bay's public alleys, parking aisles), footways, paths, steps are single-sided.
- `highway=corridor`, `footway=indoor` and tunnels/building passages are indoor: routable, always shade.
- Only the largest connected component is kept. Segments are ~10 m (edge length / round(L/10)); sun is sampled every ~2 m along each segment and averaged.
- Sun map stored as uint8 (sun × 255) per (5-min time, segment) in `data/sunmap/<date>.npz`; times outside the stored sunset−120…sunset window are computed on demand in 5-min slices and cached.

## Router (M3)
- Label-setting Dijkstra on cost with time tracked from walked distance (not cost). With time-dependent costs this is a heuristic (a cheaper-but-later label can't be revisited), which is standard and fine at walking timescales. Sun is read at the time the walker reaches each segment's midpoint, from per-minute slices linearly interpolated between the 5-minute samples.
- **K = 20**: the largest tested K for which none of 360 sampled routes (60 OD pairs × 3 dates × 2 departure times, w = 1) exceeded 1.6× the shortest distance. Lower K wastes most of the slider; higher K (30, 50) produced some routes at 1.67×.
- Hard guard on top: if a route exceeds 1.6×, halve the effective weight (floor K·w = 0.6, which mathematically guarantees ≤ 1.6× on a fixed map, since cost ≥ length and cost ≤ 1.6 × length) and search again.
- Clicks snap to the nearest outdoor network node (≤ ~10 m spacing along walkways). There are no partial-segment starts.
- The cost formula is exactly the spec's (linear in w). Because K is large, most of the gain arrives by w ≈ 0.2–0.5; above that routes rarely change.

## API / UI (M4–M5)
- Endpoint is exactly `POST /route` with `{start:[lat,lon], end:[lat,lon], date, depart_time:"HH:MM", sun_weight}`; `date` defaults to today. Times are America/New_York local.
- Points must lie in the study bbox (+~300 m margin), otherwise HTTP 400.
- The UI loads all segment geometry once (`/api/segments`, 0.16 MB gzipped) and recolours it per minute from `/api/sun` (32 kB), so scrubbing is cheap.
- The shadow overlay is ray-traced on a lat/lon grid instead of reprojecting the UTM raster: simpler, and the overlay lines up exactly.
- Monthly sun maps use the 21st of each month (solstice/equinox-aligned).
- Screenshots: the sandbox blocks local port binding and Chrome, so `out/` holds matplotlib renderings produced through the same `/route` code path (FastAPI TestClient), not browser screenshots.

## Expansion (PROMPT_EXPAND.md)
- **Step 0 slider: no code bug found**, so no regression test of a fix; added the `same_as_shortest` flag + page
  message instead. The early saturation of the slider (no change above w ≈ 0.25) is left as-is because the spec
  defines cost as linear in w; documented as a known issue.
- **Bbox 42.329–42.370 / −71.140 to −71.068** (slightly larger than asked: whole Brookline Village, Lower Allston to the
  river bank). Network clipped to Boston ∪ Brookline (no Cambridge: not asked for, and it would add ~5 km² of MIT/
  Cambridgeport). Fenway, Longwood, Mission Hill and the western South End/Roxbury edge fall inside the box and are kept.
- **Raster buffers** 800 m W / 650 m S / 450 m N / 300 m E. These follow from where an 800 m ray can go between the December
  (az ~218°) and June (az ~303°) sunset azimuths. Rays still leaving the raster count as unobstructed, as before.
- `CENTER` (sun position point) moved to the middle of the new box (42.3495, −71.104). Across 6 km the sun's azimuth changes by
  <0.05° and sunset by a few seconds, so a single point is still fine.
- Large OSM extracts (walk graph 22 MB, buildings 7 MB) are no longer tracked in git (`.gitignore`); `study_area.geojson`
  (1 kB) is.
- **Page at 10× the segments**: walkways are drawn as 4 multi-polylines (shade, and sun ≥50/75/90%) on one canvas and regrouped per
  scrub, instead of one Leaflet layer per segment. The shadow raster covers only the visible part of the area (snapped to a
  0.0005° grid, ≤1400 px a side) and refreshes on pan/zoom.
- **LiDAR per area: 2021 3DEP (`MA_CentralEastern_1_2021`) everywhere.** It covers Brookline and Allston; the only low-coverage
  250 m blocks are Charles River water. The OSM-buildings fallback is not used anywhere.
- **Walk network additions/removals**: cycleways where `foot` isn't `no` are fetched. Kept: `foot=yes/designated/permissive`, or
  a named path whose name isn't a street name. Dropped: unnamed untagged cycleways (ambiguous) and ones named after a street
  (sidepath cycle tracks next to a sidewalk). Also dropped: `highway=busway` and `trunk`/`trunk_link` without a sidewalk tag
  (all unless `foot=yes/designated`). Roads with `sidewalk=no` get one centreline, not two synthetic sides.
  `sidewalk=left/right` roads still get both synthetic sides (simplification).
- The terrain build prefetches LiDAR in chunks of 256 nodes, so downloaded-but-undecoded tiles can't pile up in memory
  (7× more data than before).
- **Roads walked on separately mapped ways are dropped from the walk graph** (found by a new test: Soldiers Field
  Road had 2.8 km of synthetic "sidewalks" along the river). (a) Major roads with no sidewalk tag that run beside a
  `foot=designated` path for ≥60% of their length (within 40 m) are parkway carriageways. (b) Soldiers Field Road and
  Storrow Drive are named explicitly as DCR parkways without sidewalks (in Lower Allston the river path is up to
  350 m from the carriageway, so (a) misses them). (c) Roads with a mapped footway within 12 m of *both* ±6 m side lines
  for ≥60% of their length already have mapped sidewalks (missing `sidewalk=separate` tag), so synthetic sides would only
  duplicate them. 19 + 320 centrelines dropped; network 102 k → 96 k segments. Crossing nodes stay, so mapped
  crossings still connect.
- **Router in numba**, with sun read from 5-minute sun-map knots by exact linear interpolation at each segment's
  midpoint arrival time (the pure-Python version rounded to the minute and built a full per-minute stack per query), and
  1.6×-ellipse pruning of labels (walked + straight line to destination > 1.6 × shortest + 20 m). The pruning
  turns the 1.6× limit into a search constraint, so the halve-the-weight guard is now a fallback that rarely fires.
  Results match the old router's route lengths in 39/40 benchmark queries (the other is a near-tie flipped by the finer sun interpolation); sun % differs by ≤0.3 pt.
- Sun maps are held as uint8 in memory (2.4 MB per date instead of 9.6 MB float32).
- `/api/segments` pre-serialised and pre-gzipped; GZip middleware at level 5 (level 9 took 130 ms per `/api/sun`).
- **K = 4** for the expanded area: the same rule as M3 (largest tested K with no sampled w = 1 route over 1.6×), now with
  starts stratified across five regions. Lower K also spreads the slider's effect over its whole range.

## Deploy (PROMPT_DEPLOY.md)

### Step 1: buildings newer than the 2021 LiDAR
- `scripts/patch_buildings.py` compares each OSM footprint's height (`height`, else `building:levels` x 3.2 m; 5,848 of
  24,161 buildings have one) with the **full** LiDAR surface (max of the two DSMs minus DTM, so houses the LiDAR classifier
  labelled as vegetation, common in Cambridgeport, count as present). A footprint is **patched** when, over >= 40 m²:
  1. OSM height - LiDAR > 8 m over >= 80% of the footprint (the prompt's rule; "most" = 80%), and
  2. the LiDAR median is < 50% of the OSM height, and
  3. either (a) the lot was essentially empty (LiDAR median <= 15% of the OSM height; tall points there are cranes or a
     partial frame, e.g. CDS and Northeastern EXP have a 95th percentile of ~76 m) or (b) no sizeable part reaches 60% of
     the OSM height (95th percentile < 60%: an older low building since replaced, e.g. The Lyra).
  Rules 2-3 were added after the plain rule flagged 70+ footprints, mostly old towers on podiums mapped as one polygon
  (Longwood Galleria, MIT MacGregor House, Boston Marriott Cambridge) and `levels x 3.2 m` overestimating tall towers.
  Church/chapel/roof/construction/bridge footprints are never patched (Trinity Church's 64 m is its tower).
- Patched cells get `median ground + OSM height` in both DSMs, written to **`data/dsm_patched.tif` / `dsm_bld_patched.tif`**;
  the raw LiDAR rasters stay. `ShadeModel` uses the patched rasters whenever they exist (`ShadeModel(patched=False)` for the raw).
- **CDS height is an underestimate**: OSM has only `building:levels=19` -> 60.8 m; the real tower is ~93 m (stacked floors are
  taller than 3.2 m). Kept as the prompt's rule says; adding `height=93` in OSM would fix it.
- The walk network is not rebuilt: only 32 of 470 k sample points (7 segments, Private Alleys 911/934) fall inside a patched
  footprint; they are now always in shade.
- Before/after image: `out/deploy_patch_cds.png` (20 Mar 15:30). The 2021 LiDAR already holds a partly built CDS core, so the
  patch adds ~1% shade in the 660 m view, mostly NE of the tower over Comm Ave. Full lists: `out/deploy_patched_buildings.csv`,
  `out/deploy_patch_rejected.csv`.
- **27 patched buildings** (OSM height; LiDAR median / 95th percentile in m; footprint m²):

| building | OSM id | OSM height m | LiDAR median / p95 m | m² | lat, lon |
|---|---|---|---|---|---|
| Raffles | way 29628154 | 136.0 (height) | 18.6 / 77.1 | 1,164 | 42.34843, -71.07501 |
| The Lyra | way 1390810270 | 108.8 (levels) | 10.0 / 12.7 | 1,480 | 42.34204, -71.08523 |
| 1001 Boylston | way 1312517993 | 70.4 (levels) | 0.1 / 6.1 | 2,474 | 42.34742, -71.08852 |
| Center for Computing & Data Sciences Building | way 277434241 | 60.8 (levels) | 1.0 / 76.3 | 2,835 | 42.35000, -71.10297 |
| Northeastern EXP | way 997766227 | 56.7 (height) | 1.0 / 76.6 | 3,896 | 42.33707, -71.08764 |
| citizenM Boston Back Bay hotel | way 17575546 | 48.0 (levels) | 0.2 / 11.8 | 1,291 | 42.34795, -71.08870 |
| 421 Park | way 1310812792 | 41.6 (levels) | 13.4 / 15.4 | 6,348 | 42.34546, -71.10306 |
| unnamed university | way 29825269 | 38.4 (levels) | 10.1 / 11.9 | 1,020 | 42.34865, -71.10350 |
| unnamed university | way 697017103 | 38.4 (levels) | 15.3 / 20.3 | 826 | 42.34843, -71.10231 |
| W87 Grad Junction | way 1299334791 | 32.0 (levels) | 0.0 / 11.6 | 2,152 | 42.35648, -71.10282 |
| unnamed service | way 29810364 | 28.8 (levels) | 6.7 / 6.8 | 423 | 42.36286, -71.08001 |
| W88 Grad Junction | way 1299334792 | 28.8 (levels) | 1.4 / 9.5 | 2,070 | 42.35573, -71.10436 |
| 45 Schwarzman Building | way 1089241940 | 25.6 (levels) | 0.1 / 1.3 | 1,865 | 42.36166, -71.09237 |
| unnamed apartments | way 1071360347 | 22.4 (levels) | 10.5 / 12.3 | 815 | 42.35535, -71.13637 |
| Idyl Fenway | way 1279199671 | 22.4 (levels) | 7.0 / 12.2 | 3,760 | 42.34278, -71.09865 |
| unnamed apartments | way 29933380 | 22.4 (levels) | 6.3 / 7.2 | 2,001 | 42.35635, -71.13448 |
| 525 LINC | way 1107440556 | 19.2 (levels) | 0.0 / 11.4 | 2,143 | 42.35733, -71.12882 |
| Alder | way 1247496695 | 19.2 (levels) | 0.0 / 8.9 | 6,439 | 42.35577, -71.14005 |
| unnamed yes | way 485216313 | 19.2 (levels) | 0.1 / 27.0 | 316 | 42.34942, -71.09578 |
| unnamed yes | way 485216311 | 19.2 (levels) | 0.1 / 2.5 | 330 | 42.34939, -71.09589 |
| unnamed yes | way 485216309 | 19.2 (levels) | 0.0 / 27.0 | 337 | 42.34936, -71.09601 |
| unnamed office | way 1316975911 | 19.2 (levels) | 0.2 / 1.5 | 8,161 | 42.36751, -71.08848 |
| 280 Western | way 1336671082 | 19.2 (levels) | 0.0 / 6.9 | 3,238 | 42.36301, -71.13421 |
| unnamed apartments | way 1476028188 | 19.2 (levels) | 0.0 / 0.3 | 2,466 | 42.35601, -71.13575 |
| The Brookliner | way 1197076832 | 16.0 (levels) | 0.0 / 2.6 | 3,136 | 42.34262, -71.13972 |
| unnamed apartments | way 29928466 | 9.6 (levels) | 0.0 / 0.0 | 131 | 42.35880, -71.10811 |
| unnamed house | way 1456379411 | 9.6 (levels) | 0.0 / 10.2 | 51 | 42.36951, -71.09597 |

  Unnamed ones are worth a glance: ways 29825269 and 697017103 (BU, 12 levels, south of Comm Ave near CDS) have an old OSM id
  and a LiDAR height of 10-15 m, so they may be an over-tagged level count rather than new buildings.
- Rejected by rules 2-3 (left as LiDAR): Trinity Church (64 m vs LiDAR median 19 / p95 45), Longwood Galleria (80 m vs LiDAR median 22 / p95 68), Christian Science Publishing Society (48 m vs LiDAR median 20 / p95 39), NW12 Nuclear Reactor Lab (21 m vs LiDAR median 7 / p95 14), Boston Marriott Cambridge (83 m vs LiDAR median 24 / p95 81), One Broadway (83 m vs LiDAR median 19 / p95 70), One Western Avenue (54 m vs LiDAR median 18 / p95 57), Kendall Square Life Science Center (16 m vs LiDAR median 3 / p95 11), W61 MacGregor House (52 m vs LiDAR median 14 / p95 48).

### Step 2: a year of sun maps for the browser
- **Window: local noon to sunset, every day of the year, 10-minute knots** (the last knot is sunset, floored to the
  minute; the first is the first knot at or after 12:00 local). That is 27 knots in late December and 51 in late June.
  The prompt's minimum was sunset−3 h; noon fits the budget. Departures before noon are planned from noon (the page says so).
- **Quantisation: 4 bits (16 levels, step 1/15)** of the sun fraction. Measured on full-resolution slices of 21 Jun, 21 Dec and 20 Mar
  (gzip -6 sizes of one day; 21 Dec behaves like Mar, smaller):
  | layout (gzip) | Mar, noon window, 10 min | Jun, noon, 10 min | Mar, full day, 10 min |
  |---|---|---|---|
  | uint8 0..255, time-major | 2.09 MB | 1.92 MB | 3.49 MB |
  | uint8 0..255, segment-major | 1.39 | 1.01 | 2.28 |
  | **4-bit, segment-major** | **0.94** | **0.77** | 1.50 |
  | 3-bit, segment-major | 0.68 | 0.65 | 1.07 |
  | 4-bit, segment-major, delta-coded in time | 1.00 | 0.86 | 1.56 |
  Segment-major (each segment's day in a row) compresses best because a segment's sun changes slowly through the day;
  deltas didn't help. 5-minute knots would double the size (Mar noon window ≈ 1.9 MB > 1.5 MB). Full-day windows fit only at
  3 bits or 15 minutes. 4 bits is 1/15 ≈ 7% per step: below the noise of the tree model and invisible in route choice
  (the browser router reproduces the Python one exactly on the same data).
- **Format:** one gzip file per month-day, `site/data/sun/MM-DD.bin` = 32-byte int32 header (magic `SUN1`, version,
  n_seg, n_times, first_s, step_s, levels, sunset_s), float32 azimuth and altitude per knot, then
  uint8[n_seg][n_times]. Times are seconds after 00:00 UTC of the date, so one file serves that calendar date in any
  year (computed for 2027; sunset moves < 1 min between years; Feb 29 uses Feb 28). The browser gunzips with
  `DecompressionStream`, and skips that step if a server or CDN already decoded it (it checks the gzip magic bytes).
  `.bin` rather than `.gz`, so no server sets `Content-Encoding` on its own.
- Every day is computed (no "every second day"); `manifest.json` lists each day's file, knot count, first knot, sunset,
  size and hash, plus a `data_version` hash over all data files used for cache-busting.
- Sun is forced to 0 when the sun is below 0.5° (as before), so the sunset knot is all zero.

### Step 3: browser router
- **Network export** `site/data/network.bin` (one gzip of 8-byte-aligned typed arrays, layout in the manifest): node x/y
  as float32 metres from a local origin, segment u/v (int32), length (float32, as in Python), kind, street-name index
  (names in the manifest), and drawing geometry as delta-coded integer micro-degrees. 4.5 MB raw → 1.7 MB.
- **Port of `Router.route_nodes`** (refactored out of `Router.route` so both sides share one definition): the same cost,
  K = 4, 1.6× ellipse pruning (+20 m slack), the same halve-the-weight fallback, a binary heap ordered by (cost, node)
  exactly like Python's `heapq` of tuples, the CSR adjacency in the same order as the stable argsort in Python, and the
  same float64 arithmetic. Result: **identical routes, not just within 1%**: 48/48 random walks in the test.
- Snapping in JS: a quadratic-cubic polynomial fit of lat/lon → UTM metres (max error < 1 mm over the network) and a
  50 m grid index over outdoor nodes. Ties between co-located corner nodes go to the lower node id; the test only
  requires the same snap distance.
- The consistency test (`tests/test_site_router.py`) gives Python the exported float32 node coordinates (used only
  by the pruning), so both sides prune identically.

### Step 4: page and PWA
- **Options → w: Shortest 0, Some sun 0.2, Max sun 1** (`scripts.deploy_choose_options`, `out/deploy_options.txt`):
  on 150 random walks over the whole year, w = 0.2 reaches 70% of the w = 1 sun gain (+12.3 vs +17.6 points of sun)
  for 30% of its extra distance (+2.5% vs +8.2% on average). Below 0.1 the gain per metre is highest but the gain small;
  0.3–0.5 add little sun per extra metre.
- Walkway sun map drawn on one canvas from precomputed Web-Mercator coordinates (no Leaflet layer per segment). Only sunny
  walkways are drawn below zoom 16, plus shaded ones faintly at 16+. The server-side shadow raster isn't available
  without a server, so it was dropped from the static app (still in the FastAPI app).
- On phones the sheet collapses after planning and the map fits the route into the part above the sheet.
- "Use my location" needs a secure context (https on GitHub Pages, or localhost). Points outside the study-area
  outline (Boston + Brookline inside the box) are refused with a message.
- Service worker: shell network-first with a 4 s timeout (new pushes show up on the next online visit), data files
  cache-first by versioned URL (the last 40 days opened are kept), and OSM tiles network-first with the last 600 kept
  for offline. No bulk tile prefetching (OSM tile policy).
- Icon: an original drawing (sun over a winding path on an amber gradient) generated by `scripts.make_icons`: 32, 192,
  512, a 512 maskable and a 180 apple-touch icon.

### Step 5: publishing
- `.gitignore` already kept rasters, caches, LiDAR, `.venv`, `.claude/` and logs out; `site/` (including its data) is
  tracked. No file is over 2 MB.
- Privacy scan: no secrets, tokens, keys or absolute paths in the tree or history. The commit author email in history
  is personal and is listed in DEPLOY.md (history not rewritten, as instructed).
- No local ports in the sandbox (`EPERM`), so the page was exercised in node with a fetch shim serving `site/`, DOM and
  Leaflet stubs and the real `sw.js` on an in-memory Cache API (`tests/js/page_smoke.js`). No browser screenshot is
  possible, so `out/deploy_mobile_mock.png` is a matplotlib layout render from real data.
