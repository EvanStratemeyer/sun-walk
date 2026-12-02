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
