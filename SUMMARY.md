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

---

# Expansion: BU, Allston and North Brookline (2 Dec 2026)

All of PROMPT_EXPAND.md is done, with one commit per step (step 0 → 4). **38 tests pass.** The app now covers Back Bay,
Fenway/Kenmore, BU's Charles River campus, Allston (including Lower Allston to the river) and North Brookline. It runs on
real 2021 LiDAR everywhere.

## The slider finding (step 0)
**Not a bug.** `scripts/diag_slider.py` shows the router, API and page all pass the weight through. In March every
sampled pair's route changes with the slider. On today's date (2 Dec) at sunset−60, 8 of 12 pairs change, but only by a
sidewalk switch of 1–75 m (the sun is 8° high and ~6% of walkways are lit), which looks identical on the map. A second
problem made it worse: with K = 20 the slider **saturated at w ≈ 0.25**, so moving it between 0.5 and 1 never changed
anything, in any season.
- The page now says **"No sunnier route within 1.6× distance at this time"** whenever the sunny route is segment-for-segment
  the shortest one (`same_as_shortest` in the `/route` response).
- The retune for the bigger area (step 3) brought **K down to 4**, which largely fixes the saturation. Pairs now get 3.5
  distinct routes across the slider (2.1 before), and 29 of 36 still change above w = 0.25 (2 of 36 before).

## Final area and data per area
- **Box: lat 42.329–42.370, lon −71.140 to −71.068**, clipped to **Boston + Brookline** (no Cambridge; river bridges end
  mid-river). That is slightly larger than asked, so Brookline Village and the Lower Allston riverfront aren't cut in half.
  Fenway, Longwood, Mission Hill and the western South End fall inside the box and are included.
- **Raster**: 1 m, 7150 × 5810 cells (41.5 M, 6.9× before). The buffer is 800 m west (917 m NW), 650 m south, 450 m north
  and 300 m east, from where an 800 m ray goes between the Dec and Jun sunset azimuths.
- **LiDAR: USGS 3DEP `MA_CentralEastern_1_2021` for the whole area** (EPT copy on AWS, same reader). It covers Brookline
  and Allston fully: only 8 of 644 250 m blocks are sparse, and all 8 are Charles River water. **The OSM-buildings fallback
  is used nowhere.** 710 M points, ~7 min.
- **OSM**: walk network plus shared-use cycleways, so the **Esplanade / Dr. Paul Dudley White path (9.4 km) and the
  riverside paths by BU and Lower Allston are routable**, along with the Southwest Corridor, Muddy River and Emerald
  Necklace paths. Dropped: busways, Storrow Dr / Soldiers Field Rd carriageways, street-side cycle tracks, and roads whose
  sidewalks are already mapped. Brookline's sidewalk mapping turned out good: only 13% of its walkway length uses the
  ±6 m synthetic sides (Back Bay 4%, Allston 6%, Fenway/Longwood/rest 19%).
- **Network**: 96,165 segments, 939 km of walkway (6.5×). Sun maps rebuilt for all 14 precomputed dates (~2 s each).

## Router speed
The pure-Python router took **~350 ms median (427 ms max) for a 3 km route** on the new graph. Its search now runs in
**numba**, with exact sun interpolation and 1.6×-ellipse pruning: **~26 ms median (67 ms max)** for 3 km, 8 ms for
1.2 km. Through the HTTP API: ~30 ms for 1.9 km, 70–85 ms for 4.8 km. The 1.6× guard is kept (now also enforced inside
the search). Details: PERFORMANCE.md, `out/expand_router_speed.txt`.

## Checks (PROGRESS.md "Step 4", `out/expand_sanity.txt`)
- Sun falls to 0 toward sunset in every neighbourhood on 20 Mar, 21 Jun and 2 Dec (whole area, 20 Mar: 36% → 16% → 0.6%
  at −120 / −60 / −10 min).
- Comm Ave at BU: north side sunnier in Dec and Mar (15% vs 3% at Dec −60), south side in June, the same physics as Back
  Bay. Beacon St in Brookline: the same pattern, flipping earlier because it runs more SW. Harvard Ave: the west-facing east
  sidewalk is sunnier on every date.
- BU → Coolidge Corner, 20 Mar sunset−90: 19% → 30% → 42% sun as w goes 0 → 0.5 → 1 (1868 → 2123 m).
  Allston → Copley: 8% → 40% → 44% (4760 → 5260 m). On today's date at sunset−60, BU → Coolidge is identical at every w,
  and the page now says so.
- Pictures: **`out/expand_shade.png`** (whole area, 20 Mar, an hour before sunset) and `out/expand_route_*.png`
  (BU→Coolidge, Allston→Copley, Lower Allston→Esplanade, Brookline Village→Kenmore).

## Known issues
1. **Still not clicked through in a real browser** (sandbox: no local ports, no Chrome). The page JS was run in node against
   real API responses (load, outline/fit, 96 k segments binned, plan, stats, overlay, "same route" message). Please open it:
   `.venv/bin/uvicorn sunwalk.app:app --port 8000`.
2. **K = 4 trades a little sun for a usable slider and the 1.6× cap**: mean sun at w = 1 is 30.0% vs 31.7% at K = 20
   (where some routes reach 1.63×).
3. **December near sunset is still bleak** (12% of walkways lit at −60 on 2 Dec), so many routes equal the shortest; that is
   now shown explicitly.
4. **Network heuristics**: Soldiers Field Rd and Storrow Dr are excluded by name (their tags look like ordinary roads).
   "Sidewalks already mapped" is detected geometrically (a footway within 12 m of both sides) and may misfire next to
   parallel service roads. `sidewalk=left/right` roads still get both synthetic sides. Mid-block crossings aren't checked for
   legality. Bridges to Cambridge are dead ends mid-river.
5. **Data age**: the LiDAR is from 2021. Buildings finished since (e.g. BU's Center for Computing & Data Sciences tower, finished
   in 2022) may be missing or partial. Tree transmittance (0.6 bare / 0.15 in leaf) is still an uncalibrated guess, and
   North Brookline's tree cover makes it the most sensitive area.
6. **First-use costs**: a date without a sun map takes ~2.5 s, and a departure outside the sunset−2 h window ~1 s; both are
   cached afterwards. The server uses ~1 GB of RAM (the rasters are 500 MB of it) and starts in ~5 s.
7. **Disk**: `data/cache/ept` is 3.5 GB (LiDAR tiles, deletable after the build). `data/old_backbay/` (37 MB, gitignored)
   holds the prototype's rasters, network and sun maps for comparison and can be deleted. The `m1`–`m5` pictures in `out/`
   are from the Back Bay build and weren't re-rendered.

---

# Deploy: a free, installable web app (2 Dec 2026)

All of PROMPT_DEPLOY.md is done, with one commit per step (1 → 6). **41 pytest tests pass**, including the new JS-vs-Python
router test, and the page's JavaScript passes 23/23 end-to-end checks in node. The static app is in `site/`; DEPLOY.md
has the push / Pages / install steps for you. Nothing is pushed yet.

## Numbers
- **Site size: 252 MB** (386 files; budget 600 MB). Largest file 1.7 MB (`data/network.bin`), so nothing near GitHub's 50 MB limit.
- **Sun maps: every day of the year, local noon → sunset, every 10 minutes** (26 knots in December, 51 in June), 4-bit
  sun fraction, segment-major, gzip. **0.52–0.91 MB per day, mean 0.68 MB**, 250 MB for the year (built in 28 min). One
  file per month-day, valid for any year. 5-minute steps or a full-day window would break the 1.5 MB/day budget at
  this precision (DECISIONS.md has the comparison table).
- **Walk network for the phone: 1.7 MB** (96,165 segments, 88,285 nodes, drawing geometry included).
- **JS router: identical routes to the Python router on 48/48 random walks.** In node on this laptop: ~2 ms for a 1.3 km
  walk, ~6 ms for 2.7 km, ~16–19 ms for 4–6 km (max 24 ms). **Estimated on a mid-range phone: ~20–55 ms typical, ≤ ~120 ms
  for the longest cross-area walks** (target 150 ms). First load costs ~0.3 s of CPU plus ~2.4 MB of downloads; switching
  to a new day ~0.7 MB.
- **Options:** Shortest = w 0, **Some sun = w 0.2** (+12 points of sun for +2.5% distance on average), **Max sun = w 1**
  (+18 points for +8%, never over 1.6×).

## Patched buildings (step 1)
27 OSM buildings taller than the 2021 LiDAR by > 8 m over ≥ 80% of the footprint (with guards against old tower-and-podium
polygons) were burned into a patched DSM, which everything now uses. They include **BU's Center for Computing & Data Sciences**,
Raffles (136 m), The Lyra, 1001 Boylston, Northeastern EXP, citizenM, 421 Park, Idyl Fenway, MIT Grad Junction and
Schwarzman, Alder, 525 LINC, 280 Western and The Brookliner. The full list is in DECISIONS.md. Before/after:
`out/deploy_patch_cds.png`. Caveats:
- CDS is only 60.8 m in OSM (19 levels × 3.2 m); the real tower is ~93 m. Adding `height=93` to OSM would fix it.
- Two unnamed 12-level BU footprints south of Comm Ave (OSM ways 29825269, 697017103) were patched to 38 m. Their LiDAR
  shows 10–15 m, so the level count in OSM may simply be wrong.

## Before you push
- **Your personal email address is in every commit's author field** (git `user.email`). DEPLOY.md §0 gives the options:
  accept it, or rewrite it to your GitHub no-reply address with `git filter-repo` before the first push. Nothing else
  personal was found in the files or the history.
- The first push is ~300 MB. Then Settings → Pages → Source: GitHub Actions, and re-run the workflow.

## Please check on your phone (I couldn't open a browser here)
1. **It loads and looks right**: map fitted to the area, yellow sunny walkways, bottom sheet usable with one thumb
   (`out/deploy_mobile_mock.png` is a drawn layout, not a screenshot).
2. **"Use my location"** asks permission. Inside the area it sets A; outside, it says you're outside.
3. **Tap a destination**: the route is drawn, the sheet collapses to the result card, the map fits the route above it.
   Switch Shortest / Some sun / Max sun.
4. **Change date/time**: a new day downloads its sun map (~0.7 MB). Near sunset in December you should see "No sunnier
   route within 1.6× distance".
5. **Add to Home Screen** (Safari: Share → Add to Home Screen; Android Chrome: ⋮ → Install app), turn on flight mode,
   reopen: it should open and plan on a day you've already used. Map tiles you haven't viewed will be blank offline.
6. Desktop: the controls become a floating panel on the left.

## Known limits / issues
- **Not tested in a real browser.** No local ports (EPERM) and no browser in the sandbox. The page JS, the real service
  worker and offline mode were driven in node with DOM/Leaflet stubs and an in-memory Cache API. Real-browser problems
  (CSS on small screens, iOS date/time pickers, geolocation prompts) can only show up on your phone.
- Sun maps start at noon: earlier departures are planned from 12:00 (the page says so).
- The static app has no shadow-raster overlay (it needs the rasters); the FastAPI app still has it. FastAPI also serves
  the static app at `/app/`.
- Each full data rebuild adds ~250 MB to git history (DEPLOY.md says how to rebuild and what to do if the repo grows).
