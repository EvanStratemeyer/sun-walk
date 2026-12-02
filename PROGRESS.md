# Progress

**Status: M1–M5 complete. Expansion to BU / Allston / North Brookline complete (steps 0–4) — see the Expansion section at the bottom and SUMMARY.md.**

## M1 — Sun-or-shade engine ✅
- `sunwalk/sun.py` (pvlib), `sunwalk/shadow.py` (numba ray marcher), `sunwalk/terrain.py`, `sunwalk/ept.py`.
- Terrain from real LiDAR (USGS 3DEP MA_CentralEastern_1_2021 via EPT on AWS): `python -m scripts.build_terrain_lidar` (~1 min).
- Tests (`pytest`): NREL SPA reference position (zenith 50.11162°, azimuth 194.34024° to 1e-3°), Boston equinox noon, December sunset ≈ 16:12, 30 m box shadow length (49.4 m at 30° altitude) and direction (NE for a SW sun, tip length within 3 m), sun < 0.5° ⇒ shade, 800 m cap, canopy transmittance.
- Output for **2026-12-02 15:12** (sunset 16:12, az 230°, alt 8.4°): `out/m1_backbay_shade.png`, `out/m1_backbay_shade.html`.
  Ray casting 2.8M raster cells takes ~1 s.
- Sun on walkways over the sunset window, 2 Dec (strict rule with trees opaque / no trees):
  13:12 10%/27% · 13:42 8%/25% · 14:12 7%/23% · 14:42 6%/21% · 15:12 3%/14% · 15:42 1%/4% · 16:12 0%/0% — drops toward sunset ✔.
  Same for 20 Mar: 23%→0% (52%→0% without trees); 21 Jun: 20%→0% (45%→0%).
- Observation: in December at sunset−60 min the sun is 8° high and ~20° off the axis of the Back Bay grid, so 20 m rowhouses shade nearly every street. Only corridors aligned with the sun (the Pike, the Southwest Corridor, Huntington Ave edges) and the river are sunny.

## M2 — Precomputed sun map ✅
- `sunwalk/network.py` builds the walkable segment graph: **14,951 segments (~10 m), 13,561 nodes, 145 km, 72,639 sample points** (every ~2 m) in 1.8 s.
  - Back Bay's sidewalks are mapped in OSM as separate `footway=sidewalk` ways (129 km incl. paths) with mapped crossings, so they are used directly — that already gives both sides of every major street.
  - Road centrelines without mapped sidewalks (7.5 km: Huntington Ave, courts, small streets) are split into two synthetic sides at ±6 m (pulled in to 4.5/3 m where 6 m lands inside a building), joined by crossings at each intersection (corner model) and mid-block every ~100 m (171 crossing segments).
  - Indoor corridors (Prudential/Copley Place malls, 6.9 km) are routable but always shade.
- `sunwalk/sunmap.py`: sun fraction per segment every 5 min from sunset−120 to sunset (25 slices), uint8, `data/sunmap/<date>.npz` (~0.1 MB). **0.2–0.5 s per date** (numba, parallel). Times outside the window are computed on demand.
- `python -m scripts.build_sunmap [dates] [--monthly YEAR]`, `python -m scripts.sanity_m2`, `python -m scripts.m2_render <date>`.
- Images: `out/m2_sunmap_2026-12-02.png`, `out/m2_sunmap_2026-03-20.png`. Report: `out/m2_sanity.txt`.

### Sanity checks (out/m2_sanity.txt)
- **Sunny fraction drops toward sunset — YES on all four dates tested.** 2 Dec: 13.3% (14:12) → 5.9% (15:12) → 0.6% (15:57) → 0%. 20 Mar: 31% → 0%. 21 Jun: 10% → 0%. 21 Sep: 20% → 0%.
- **North vs south side of the east–west streets — north is sunnier on 2 Dec for all five streets** (window means: Comm Ave 7.3% vs 1.6%, Boylston 4.7% vs 3.7%, Newbury 3.8% vs 1.3%, Beacon 7.0% vs 4.6%, Marlborough 2.3% vs 0.3%).
- **Caveat, and it is physics, not a bug:** in March, June and September the *south* side is sunnier (e.g. 20 Mar Comm Ave 17% vs 34%). The Back Bay grid is rotated: Comm Ave runs at 255.5°, Boylston/Newbury/Beacon at ~252°. In December the late sun is at 218–240° azimuth, i.e. south of the street axis, so it shines over the south-side buildings onto the north sidewalk. From the equinox to summer the late sun is at 250–303°, north of the axis, so the north-side buildings shade their own sidewalk and the south side (north-facing façades' sidewalk) is lit. Around the equinox the sun lines up with the streets ("Back Bay-henge") and long stretches are lit on both sides.

## M3 — Time-aware router ✅
- `sunwalk/router.py`: Dijkstra on `length * (1 + w * shade * K)`; every label carries walked distance, so the arrival time at each segment (1.35 m/s) is known during the search and the segment's shade is read from the sun map (per-minute slices, linear interpolation between the 5-min samples) at the moment the walker reaches its midpoint. ~40–60 ms per query.
- Returns geometry, per-segment sun fraction, distance, time, arrival, % in sun, sunny metres, plus the same for the plain shortest route.
- **K = 20** (`data/router_k.json`, `out/m3_tune_k.txt`): 60 random OD pairs (400–1800 m) × 3 dates × 2 departure times at w = 1. Largest K with no sampled route over 1.6×: max ratio 1.51, p95 1.30, median 1.02. Mean sun on route 10.9% (shortest) → 22.3% (w=1). K = 30 put 0.6% of routes over 1.6×.
- Hard guard: if a query's route exceeds 1.6× the shortest, the effective weight is halved (down to K·w = 0.6, which provably keeps any route within 1.6× on a fixed map) and the search is re-run.
- **Sanity: w = 0 equals the shortest path** — checked against networkx Dijkstra on random node pairs (`tests/test_router.py`) and on the Copley→Public Garden example (941.6 m both).
- Slider response (40 random pairs; mean distance ratio, mean % sun): 2 Dec sunset−90: w=0 1.000/9.7% · 0.05 1.012/16.0% · 0.2 1.055/20.8% · 0.5 1.084/23.1% · 1 1.099/24.3%. 20 Mar: 23.4% → 41.1% (w=0.05) → 48.0% (0.5) → 49.8% (1). The cheap sun is picked up first; above w≈0.5 routes rarely change.

## M4 — API and map page ✅
- `sunwalk/app.py` (FastAPI): `POST /route` {start, end, date, depart_time, sun_weight} → M3 result; `GET /api/meta`, `/api/segments`, `/api/sun?date&time` (per-segment sun for the scrubber), `/api/overlay.png` (M5 raster). Static page at `/`.
- `static/index.html` (Leaflet 1.9.4 vendored, OSM tiles): click start + destination (draggable markers), date + departure time, sun slider, "Plan walk", route drawn gold (sun) / grey (shade) over a faded blue shortest route, stats box (distance, time, arrival, % sun, sunny metres for both), time scrubber previewing the sun state of every walkway for any minute from sunset−3 h to sunset+5 min.
- `README.md` with setup / build / run commands.
- Verified: `tests/test_api.py` (TestClient: page + vendored Leaflet served, /route contract, w=0 equals shortest, ≤1.6×, out-of-area rejected, /api/sun length, overlay PNG). The page's JavaScript was syntax-checked with node and run end-to-end in node against real API responses with a stubbed DOM/Leaflet (load → scrubber colours all 14,951 segments → two clicks → plan → stats table filled).
- **Not verified in a real browser**: the build sandbox blocks binding a local port (uvicorn: `[Errno 1] operation not permitted`) and launching Chrome, so the UI has not been clicked through by eye. Example routes were rendered through the same `/route` code path instead: `out/m4_route_*.png`, `out/m4_routes.txt`.
- Snapping: clicks snap to the nearest outdoor network node (mall corridors excluded).

## M5 — extras ✅
- **Monthly sun maps**: `python -m scripts.build_sunmap --monthly 2026` (21st of each month, 0.2–0.4 s each). The page has a date input plus a "Precomputed dates" picker; any other date is computed on first use (~0.35 s).
- **Shadow overlay**: `/api/overlay.png?date&time` ray-traces a 600×889 lat/lon-aligned grid (~2 m) so it sits exactly on the Leaflet map (the UTM raster is rotated 1.4° relative to north-up web maps, so it is not reprojected). Shade is semi-transparent dark blue; roofs are left clear. Toggle "shadow raster" in the scrubber panel. Rendering: `out/m5_overlay_2026-12-02.png`, `out/m5_overlay_2026-03-20.png`.
- **Seasonal picture**: `out/m5_monthly_sun.png`, `out/m5_monthly.txt`. Walkway sun 2 h before sunset peaks around the equinoxes (Mar 32%, Sep 20%), when the sun lines up with the Back Bay grid, and is lowest in Jun (10%). Comm Ave's north side is sunnier Oct–Feb; the south side is sunnier Mar–Sep.
- **Performance notes and the all-of-Boston plan**: `PERFORMANCE.md`.

---

# Expansion — BU, Allston, North Brookline (PROMPT_EXPAND.md)

## Step 0 — sun slider check ✅ (not a bug)
`scripts/diag_slider.py` → `out/step0_diag_slider.txt` (12 random pairs × w ∈ {0, 0.1, 0.25, 0.5, 1}, K = 20):

| case | pairs whose route changes with the slider | size of the change |
|---|---|---|
| 2 Dec (today), depart 15:12 = sunset−60 | 8/12 | tiny: +1…+75 m, e.g. 4% → 8% sun; 4 pairs identical at every w |
| 2 Dec, depart 13:30 | 10/12 | real detours, 7% → 29%, 14% → 44% sun |
| 20 Mar, depart 17:16 | 12/12 | real detours, 26% → 73%, 29% → 68% sun |

- The router, `/route` and the page's JavaScript all pass the weight through correctly (the JS sends `+slider.value` on
  `change`; the API forwards `sun_weight`; `effective_wk` = 20·w as expected). Routes change in March and at midday
  in December, so **this is December, not a bug**: on today's date at sunset−60 the sun is 8° high and only ~6% of
  walkways are lit, so most "sunnier" routes differ from the shortest by a sidewalk switch of a few metres, which
  looks identical on the map.
- A second effect makes it look worse: **the slider saturates early.** In every case the route stops changing above
  w ≈ 0.25 (K = 20 makes shade already cost 3–6× at w = 0.1–0.25). Someone moving the slider between 0.5 and 1
  sees no change in any season. This follows from the spec's linear formula and is logged as a known issue (a
  nonlinear slider mapping is the obvious fix; not done here because it changes what `sun_weight` means).
- **Made visible:** `/route` now returns `same_as_shortest` (segment-for-segment identical) and `max_detour`. When
  they are identical, the stats box and the hint under the button say "**No sunnier route within 1.6× distance at
  this time**" (plus "almost every walkway here is in shade now" when the route is under 5% sun), or "Sun
  preference is 0: showing the shortest route" at w = 0. Tests: `test_same_as_shortest_flag`,
  `test_page_explains_identical_routes`; the message function was also run in node.

## Step 1 — new study area ✅
- **Final bbox: lat 42.329–42.370, lon −71.140 to −71.068** (prompt: 42.330–42.366). Moved the south edge 1 km
  lower so it doesn't cut through Brookline Village (Station St / Washington St junction is at 42.3326) and the north edge
  0.004° higher so Lower Allston reaches the river along Harvard Stadium and the Anderson Bridge (river bank
  ≈ 42.368). West edge −71.140 runs through Allston/Union Square-Brighton Ave; east edge unchanged (Arlington St,
  all of Back Bay kept). The box also contains Fenway/Kenmore, Longwood, Mission Hill and the western South End; these
  are Boston, so they are included as well.
- **Clipped to Boston + Brookline**: the rectangle also contains the Cambridge bank (MIT, Cambridgeport). The walk
  network is clipped to the union of the Boston and Brookline municipal boundaries (OSM admin_level 8) inside the box,
  so river bridges end mid-river. The page draws that outline (`data/study_area.geojson`, `/api/meta.outline`).
- **Raster grid** (`config.GRID_*`): E 322880–330030, N 4687720–4693530 (EPSG:6348), 7150 × 5810 = 41.5 M cells at 1 m
  (6.9× the prototype's 6.0 M). Buffers beyond the bbox: **800 m west** (= MAX_RAY_DIST; 917 m at the NW corner because UTM is
  rotated), **650 m south** (the Dec sunset azimuth of ~218° sends an 800 m ray 630 m south, which covers the SW side), **450 m north**
  (the Jun azimuth of ~303°: 440 m north, NW side), and **300 m east**.
- Riverside paths: the OSM walk filter drops `highway=cycleway`, and parts of the Dr. Paul Dudley White path, the
  Esplanade and the Muddy River/Fenway paths are tagged that way. `fetch_osm.py` now also pulls cycleways that don't forbid
  pedestrians; the network builder keeps the shared-use ones (see Step 2).
- Page: title, starting view fitted to the new bbox, dashed study-area outline instead of the rectangle.

## Step 2 — data ✅
- **LiDAR: USGS 3DEP `MA_CentralEastern_1_2021` covers the whole expanded area, so no fallback is used anywhere.** Same EPT
  copy on AWS and the same reader (`sunwalk/ept.py`). 18,076 octree nodes, **709.5 M points** (7× the prototype), binned in
  ~400 s (download plus decode; a ~3.5 GB cache in `data/cache/ept`, gitignored). The build now writes a coverage check
  (`data/lidar_coverage.npz`; printed per 250 m block): 96.8% of 1 m cells have a return, and only 8 of 644 blocks are under 50%.
  **All 8 are open water in the Charles River** (BU Bridge, Mass Ave Bridge basin, Western Ave Bridge), where few returns are
  expected. Brookline, Allston, BU, Fenway and Back Bay are fully covered by the same 2021 flight.
  - Rasters: DSM, building-only DSM and DTM, 7150 × 5810, float32, ~90 MB each on disk (deflate), 166 MB each in memory.
    Max height above ground 262 m (Prudential), ground −7.5…89.8 m (the river bed to the Brookline/Mission Hill hills).
  - Cross-check: on the old Back Bay grid the new DSM matches the old one to a mean of 3 cm.
  - The build peaks at ~2–2.5 GB RAM (six 41.5 M-cell work arrays + the nearest-fill index arrays); the machine has 16 GB.
- **OSM** (`scripts/fetch_osm.py`, Overpass via OSMnx; ~14 min, mostly Overpass queueing): walk graph 16,463 nodes / 44,055
  directed edges, 24,161 buildings, 7,214 drive-network street centrelines, plus the Boston and Brookline boundaries.
  - Walk filter = OSMnx `walk` ∪ cycleways that don't forbid pedestrians. `network.build` then drops 326 directed edges:
    **busways** (Kenmore, Ruggles, Nubian), **trunk roads without a sidewalk tag** (Storrow Drive, Fenway/Jamaicaway
    parkway carriageways: the paths beside them are mapped), and **street-side cycle tracks** (a `highway=cycleway` named
    like a street, e.g. Mass Ave or Comm Ave, without `foot=designated`). Shared-use paths (`foot=designated`) stay.
  - Roads tagged `sidewalk=no` are now walked as one centreline instead of two synthetic sides.
- **Network** (final, after the Step 3 parkway cleanup): **96,165 segments, 88,285 nodes, 939 km of walkway, 469,932 sun
  sample points** (prototype: 14,951 / 145 km), built in 14 s. The first build had 102,016 segments / 998 km; the table
  below is from that build. Riverside paths are in: **9.4 km of the Dr. Paul Dudley White Path** (both banks inside Boston: Esplanade, BU,
  Lower Allston), the Pierre Lallement path (Southwest Corridor), the Muddy River and Emerald Necklace paths.

  | area | km of walkway | synthetic street sides | mapped sidewalks/paths |
  |---|---|---|---|
  | Back Bay | 112 | 4% | 89% |
  | BU / Kenmore | 34 | 1% | 98% |
  | Allston | 140 | 6% | 92% |
  | Brookline | 249 | 13% | 84% |
  | rest of Boston in the box (Fenway, Longwood, Mission Hill, South End edge) | 464 | 19% | 76% |

  Brookline's sidewalk mapping turned out to be good: 13% of its walkway length relies on the ±6 m synthetic sides.
- **Sun maps** rebuilt for all 14 previously precomputed dates (21st of every month, 2026-03-20, 2026-12-02): 25 slices ×
  102,016 segments, **1.5–2.5 s per date**, 0.5–0.9 MB each.
- Git: the OSM extracts (now 22 MB + 7 MB + 2 MB) are gitignored and untracked; rasters, network and sun maps already were.

## Step 3 — rebuild and retune ✅
- Rebuilt terrain, network and the sun maps for all 14 previously precomputed dates (Step 2). A new test then caught
  Soldiers Field Road with 2.8 km of synthetic "sidewalks". The fix drops road centrelines that pedestrians actually walk
  beside on separately mapped ways: parkway carriageways next to shared-use paths (plus Soldiers Field Rd / Storrow Dr
  named explicitly), and roads whose both sides already have mapped footways. That removed 339 centrelines; the network
  went from 102 k to 96 k segments, and network and sun maps were rebuilt again.
- **K retuned: K = 20 → 4** (`out/expand_tune_k.txt`, `data/router_k.json`). 100 OD pairs 400–2500 m apart, 20 starts in each
  of Allston, BU/Kenmore, Back Bay, N. Brookline and the rest (Fenway/Longwood/...), × 3 dates × 2 departures, w = 1,
  no guard. Same rule as before (largest K with no sampled route over 1.6×): at K = 4 the max is 1.36×, p95 1.19×, and mean
  sun on route rises from 17.8% (shortest) to 30.0%. From K = 8 up, 0.2–0.7% of routes exceed 1.6× (max 1.63×). An
  unstratified 80-pair run gave the same K = 4 (one route at 1.95× from K = 8).
  - Why lower than Back Bay: the bigger area has long parallel alternatives (Comm Ave vs Beacon St vs the river path,
    Brookline Ave vs the Riverway), so large K finds big sunny detours that the compact Back Bay grid never offered.
  - Bonus for the Step 0 complaint: **the slider is far less front-loaded now.** In the same diagnostic
    (`out/expand_diag_slider_k4.txt`) a pair gets 3.5 distinct routes over w ∈ {0, .1, .25, .5, 1} (2.1 before), and 29/36
    pairs still change above w = 0.25 (2/36 at K = 20).
  - The 1.6× guard is kept, and now also enforced inside the search by pruning (below).
- **Router speed** (`out/expand_router_speed.txt`): the old pure-Python router took **~350 ms median / 427 ms max for a
  3 km route** on the new graph (88 ms for 1.2 km), over the 300 ms target. The search moved to **numba**: heap Dijkstra
  on CSR arrays, sun from the 5-minute sun-map knots with exact linear interpolation, labels pruned outside the 1.6× ellipse.
  Now **~26 ms median / 67 ms max for 3 km**, 8 ms for 1.2 km. Same route length in 39/40 queries (one near-tie flipped by
  the finer interpolation). Through the full HTTP stack: 30 ms (1.9 km), 70–85 ms (4.8 km). The pure-Python search
  stays as `Router._search_py`; a test checks they agree.
- Other scale fixes (`out/expand_perf.txt`): `/api/segments` pre-serialised (2.3 s → 9 ms per call), GZip level 9 → 5
  (`/api/sun` 134 → 18 ms), sun maps kept as uint8, overlay limited to the visible view (0.14 s for a ~1 km view).
  Server: ~5 s cold start, ~1 GB RSS (rasters 500 MB of it).
- **Page**: starting view fits the new bbox; dashed outline of the study area (Boston + Brookline inside the box);
  walkways drawn as 4 multi-polylines; overlay follows pan/zoom. Checked in node against real API responses with a
  stubbed DOM/Leaflet: load → fitBounds to the box → 96,165 segments binned (86,400 shade / 9,765 sun at 15:12 on 2 Dec)
  → two clicks → plan → stats filled → raster for the view → the "No sunnier route within 1.6× distance at this time"
  message for an identical route. Still not clicked through in a real browser (sandbox: no local ports, no Chrome).

## Step 4 — checks ✅
- **Tests: 38 pass** (`pytest -q`). New `tests/test_expansion.py` covers: raster buffers ≥ 800 m west; 9 places snap
  within 30 m (BU Marsh Plaza, Kenmore, Harvard & Brighton Aves, Packard's Corner, Coolidge Corner, Brookline Village,
  Lower Allston riverside, Esplanade, Copley); ≥ 5 km of the Dr. Paul Dudley White path and no synthetic sidewalks on
  Storrow Dr / Soldiers Field Rd; BU→Coolidge, Allston→Copley, Brookline Village→Kenmore at w = 0/0.5/1 (≤ 1.6×, sun ≥
  shortest, w = 0 identical); numba = Python search; sun-map knots reproduce `SunMap.at`; sun falls toward sunset east and
  west; `/api/meta` outline and view overlay. Updated: the old w = 0 test used snapping to pick nodes, but corner nodes of
  one intersection share a coordinate, so it now searches by node id (and checks route() separately). No other test
  hard-coded the old area. (`test_route_rejects_outside_area` uses a point far outside both.)
- **Sanity (`out/expand_sanity.txt`)**
  - ✅ **Sun drops toward sunset everywhere**: every neighbourhood on 20 Mar, 21 Jun and 2 Dec decreases monotonically to
    0 at sunset. Whole area, 20 Mar: 35.8% → 26.5% → 15.9% → 5.3% → 0.6% → 0 at sunset−120/−90/−60/−30/−10/0. Allston is the
    sunniest (49% at −120 in March: low buildings, wide roads, the river). North Brookline is the shadiest (28%: mature street
    trees, and in June 12%).
  - ✅ **Comm Ave through BU** (3.3 km north side / 3.0 km south side of walkways): Dec −60 N 15% / S 3%, Mar −60 N 38% / S 17%,
    Jun −60 N 9% / S 25%. Same pattern as Back Bay's Comm Ave: north side sunnier while the sun is south of the street axis.
  - ✅ **Beacon St in Brookline** (runs ~WSW, so the sun crosses its axis earlier): Dec −120 N 39% / S 13%; Mar −60 N 15% / S 34%;
    Jun N 14% / S 30%. Consistent geometry (south side lit once the sun is north of the axis).
  - ✅ **Harvard Ave in Allston** (N–S): the east sidewalk (west-facing, sun over the low west-side buildings) is sunnier on
    every date: Mar −120 E 59% / W 32%, Dec −120 E 43% / W 19%.
  - ✅ **Routes at several slider values** (K = 4, ≤ 1.6× in all):
    - BU → Coolidge Corner, 20 Mar sunset−90: 1868 m 19% sun (w=0) → 1894 m 30% (w=0.1–0.5) → 2123 m 42% (w=1).
    - Allston → Copley, 20 Mar sunset−90: 4760 m 8% → 4854 m 38% (0.1) → 4915 m 40% (0.5) → 5260 m 44% (1).
    - Same pairs 21 Jun sunset−120: 13% → 20% → 37% and 28% → 30% → 32% → 39% → 42%.
    - 2 Dec sunset−60 (today): BU → Coolidge is **identical at every w** (6% sun, nothing to trade; the page says so);
      Allston → Copley 1% → 7% for +64 m. At 2 Dec 13:42 the same pairs gain 30% → 56% and 12% → 58%.
- **Pictures**: `out/expand_shade.png` (whole area, 20 Mar 17:56 = sunset−60, sun az 261° alt 10°, 16% of 939 km of
  walkways sunny; the river, Comm Ave/Beacon St/Pike corridors and Allston's open blocks are lit, and Longwood's towers
  throw long shadows east). Routes: `out/expand_route_mar_bu_to_coolidge.png`, `..._mar_allston_to_copley.png`,
  `..._jun_lowerallston_to_esplanade.png`, `..._dec_brooklinevillage_to_kenmore.png`; numbers in `out/expand_routes.txt`.

---

# Deploy (PROMPT_DEPLOY.md)

## Step 1 — buildings newer than the LiDAR ✅
- `scripts/patch_buildings.py`: OSM footprint height vs the full LiDAR surface. Patch when OSM exceeds it by > 8 m over >= 80% of
  the footprint, plus two guards against old tower-and-podium polygons and `levels x 3.2` overestimates (DECISIONS.md).
  **27 buildings patched** (61,168 m² of footprint): Raffles (136 m), The Lyra, 1001 Boylston, **BU CDS (60.8 m from 19 levels)**,
  Northeastern EXP, citizenM, 421 Park, MIT Grad Junction W87/W88, Schwarzman, Idyl Fenway, Alder, 525 LINC, 280 Western,
  The Brookliner, ... Nine candidates rejected (Longwood Galleria, Marriott Cambridge, One Broadway, ...).
- Patched rasters: `data/dsm_patched.tif`, `data/dsm_bld_patched.tif`; `ShadeModel` uses them by default.
- `out/deploy_patch_cds.png`: before / after / newly shaded around CDS on 20 Mar 15:30 (walkway sun in the 660 m view 43.9% -> 42.8%).

## Step 2 — a year of sun maps ✅
- `scripts/build_site_data.py`: **365 daily files `site/data/sun/MM-DD.bin`, noon → sunset every 10 min, 4-bit, segment-major,
  gzip**. 26–51 knots per day. **Total 249.9 MB, 0.52–0.91 MB per day (mean 0.68 MB)**, built in 28 min on the patched DSM.
  The whole `site/` is 252 MB (386 files), under the 600 MB budget; no file over 2 MB.
- Encoding trial (one day, gzip): uint8 time-major 2.09 MB → segment-major 1.39 → 4-bit 0.94 (20 Mar, noon window). 5-min knots
  or full-day windows would break the 1.5 MB/day target at 4 bits. Table in DECISIONS.md.
- `manifest.json` (15 kB + outline): per-day knots/first/sunset/size/hash, format notes, router constants, projection fit,
  `data_version` = hash of all data files.
- The FastAPI server's 14 sun maps (`data/sunmap/`) were rebuilt on the patched DSM too.

## Step 3 — browser router ✅
- `site/js/core.js`: network/sun decoding, snapping (polynomial lat/lon → UTM fit, < 1 mm error; grid index), and a port of
  `Router.route_nodes` (refactored out of `Router.route` in Python so both share one definition). Same cost, K = 4, 1.6×
  ellipse pruning + weight-halving guard, binary heap ordered like `heapq`, same adjacency order, same float64 maths.
- **Consistency test `tests/test_site_router.py`**: 48 random walks (300–3000 m, random days of 2026/2027, random times and
  w) through node vs Python on the same site files: **48/48 identical routes** (the requirement was length within 1%; no
  near-ties needed). Also snapping (60 points: same snap distance) and sun-file sanity. Report: `out/deploy_js_vs_py.txt`.
- **Speed in node** (`tests/js/bench.js`, `out/deploy_js_bench.txt`; M-series laptop): 1.3 km walk ~2 ms median; 2.7 km
  ~6 ms (p90 11); 4.4 km ~16 ms; 6 km ~19 ms (max 24 ms). Loading: gunzip the network 45 ms + decode 17 ms; a day 11–17 ms.
  **Phone estimate:** a mid-range phone runs JS about 3–5× slower than this laptop, so a typical 2–3 km route takes
  ~20–55 ms and the longest cross-area walks ~60–120 ms, under the 150 ms target. First load ~0.3 s of CPU plus downloading
  1.7 MB + ~0.7 MB.

## Step 4 — phone-first page + PWA ✅
- `site/index.html`, `css/app.css`, `js/app.js`: full-screen Leaflet map, bottom sheet (status, result card, Shortest / Some
  sun / Max sun, "Use my location", "Set start on map", date + time + Now, sunny-walkway toggle, Clear), 44–46 px tap
  targets, safe-area insets, a left-hand floating panel on desktop. The sheet collapses after planning on phones, and the
  map fits the route above it.
- Options: **Shortest w = 0, Some sun w = 0.2, Max sun w = 1** (`scripts/deploy_choose_options.py`,
  `out/deploy_options.txt`: w = 0.2 gives +12.3 points of sun for +2.5% distance; w = 1 gives +17.6 points for +8.2%).
  The result card shows % in sun and distance/time for the chosen route next to the shortest route, plus the extra metres
  and the sun gained. The "No sunnier route within 1.6× distance at this time" message is kept.
- Time default: now if before sunset (from noon, the start of the sun maps), otherwise tomorrow at sunset − 60 min.
- PWA: `manifest.webmanifest` (name "Sun Walk", theme #f59e0b, start_url ./, standalone), icons from `scripts/make_icons.py`
  (32/192/512, maskable 512, apple-touch 180), `sw.js` (shell network-first, versioned data cache-first, tiles network-first
  with offline fallback). About panel with how it works, credits, limits and "a fun personal project".
- FastAPI also serves the static app at `/app/` for local development; the old page at `/` is unchanged.

## Step 5 — ready to publish ✅
- `.gitignore`: rasters, caches, LiDAR, `.venv`, `.claude/`, logs were already excluded; added node_modules/.DS_Store.
  `site/` fully tracked, largest file 1.7 MB.
- Privacy scan (tree + full history): no secrets, tokens, keys or personal paths. **Commit author email in all history is
  personal** → listed in DEPLOY.md with options (not rewritten).
- `.github/workflows/pages.yml` (checkout → configure-pages → upload-pages-artifact `site/` → deploy-pages on push to main,
  plus manual dispatch). `README.md` rewritten for the public. `DEPLOY.md` with the exact steps.

## Step 6 — checks ✅
- **pytest: 41 passed** (38 before + 3 new site-router tests).
- **Page JS end-to-end in node** (`tests/js/page_smoke.js`, report `out/deploy_page_smoke.json`), **23/23 checks pass**. A
  static server on a port isn't possible here (`listen` → EPERM), so a fetch shim serves `site/` and the real `sw.js` runs
  on an in-memory Cache API: service-worker precache → load (network + manifest, outline, fit, walkway canvas) → default
  time → "Use my location" → tap destination → plan (11 ms) → sheet collapse + fit → options → option remembered → switch
  to 20 Mar and 21 Jun (each loads its day) → "No sunnier route…" near sunset in Dec → **offline reload opens from cache
  and plans on the cached day** → an uncached day fails with a message → after-sunset default (tomorrow 15:12) → location
  outside the area refused.
- `out/deploy_mobile_mock.png`: phone-size (390×844) layout render of the first-open and route-planned states, drawn
  with matplotlib from the real network, sun map and router (no browser available, so not a screenshot).
