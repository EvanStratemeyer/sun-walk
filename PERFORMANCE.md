# Performance notes and scaling to all of Boston

## Static web app (GitHub Pages, December 2026)

| item | size / time |
|---|---|
| `site/` total | 252 MB (386 files): 250 MB of sun maps, 1.7 MB network, ~0.3 MB app + icons |
| walk network `network.bin` | 4.5 MB raw → 1.69 MB gzip; gunzip 45 ms + decode/CSR/snap index 17 ms in node |
| one day's sun map | 0.52–0.91 MB (mean 0.68), 26–51 ten-minute knots, noon → sunset, 4-bit; gunzip+decode 11–17 ms |
| sun of all 96 k walkways at one minute (for the map) | 1.3 ms |
| building all 365 days | 28 min (~4.6 s/day, single process) |
| JS route in node, 1.3 / 2.7 / 4.4 / 6 km walks | ~2 / ~6 / ~16 / ~19 ms median, max 24 ms (`out/deploy_js_bench.txt`) |
| estimated on a mid-range phone (3–5× slower JS) | ~20–55 ms for 2–3 km, ≤ ~120 ms for the longest walks |

The browser and Python routers give identical routes on the same data (`tests/test_site_router.py`).

## Expanded area (Back Bay + BU + Allston + North Brookline), December 2026

Same machine (Apple Silicon, 10 cores, 16 GB). Study area ~27 km² of box (~25 km² clipped to Boston + Brookline),
about 6.5× the walkway length and 7× the LiDAR of the prototype.

| step | size | time |
|---|---|---|
| OSM fetch (`fetch_osm`) | walk graph 16.5 k nodes / 44 k edges, 24 k buildings, 7 k street centrelines | ~14 min (Overpass queueing) |
| LiDAR → 1 m DSM/DTM (`build_terrain_lidar`) | 18,076 EPT nodes, 710 M points, 7150 × 5810 grid (41.5 M cells) | ~7 min (~3.5 GB cache), ~2–2.5 GB peak RAM |
| Walk network (`network.build`) | 96,165 segments, 88,285 nodes, 939 km, 469,932 sample points | 14 s |
| Sun map for one date | 25 times × 469,932 rays | 1.5–2.5 s |
| Shade raster, whole bbox at 2 m | 7.1 M rays | 1.7 s |
| Server cold start | rasters + network + router | ~5–6 s |
| `POST /route` (in the stored window) | 1.9 km / 4.8 km walk | **~30 ms / ~70–85 ms** |
| `POST /route` (departure outside the window, first use) | computes ~15 five-minute slices | ~1.1 s, then ~33 ms |
| `GET /api/sun` | precomputed / outside window / new date | 19 ms / 0.5 s / 2.5 s |
| `GET /api/overlay.png` | ~1 km view / whole area (1400 px) | 0.14 s / 1.3 s (then cached) |
| `GET /api/segments` | 5.5 MB JSON, 1.1 MB gzipped (pre-serialised) | 0.7 s first, then 10 ms |
| Server memory | three 166 MB float32 rasters + network + sun maps | ~1.0–1.1 GB peak RSS (incl. test client) |

**Router: pure Python → numba** (`scripts/bench_router.py`, `out/expand_router_speed.txt`; full `/route` work,
w = 0.5 and 1, 20 Mar sunset−90, 10 pairs per band, final 96 k-segment network):

| shortest route | old pure-Python router (commit 3668171) | numba router |
|---|---|---|
| ~1.2 km | 88 ms median, 155 ms max | 8 ms median, 11 ms max |
| ~3 km | **350 ms median, 427 ms max** (over the 300 ms target) | **26 ms median, 67 ms max** |

Same route length in 39 of 40 queries. The exception (3,061 m vs 3,048 m, 31.8% vs 31.5% sun) is a near-tie tipped by the exact sun interpolation, not by pruning (same result with pruning off). What changed: binary-heap Dijkstra over the CSR adjacency in `@njit`. Sun is read from
the sun map's 5-minute knots with exact linear interpolation, instead of a per-minute stack of full-network slices built
per query (that alone was ~20–40 ms at this size). Labels that can't reach the destination within 1.6× the shortest
distance (walked + straight line > bound + 20 m) are pruned, so the 1.6× guard rarely needs a re-search. The
pure-Python search is kept (`Router._search_py`) and tested against the numba one.

Other fixes needed at this scale: `/api/segments` is serialised and gzipped once (FastAPI re-encoding 96 k lists took
2.3 s per call). The GZip middleware level went from 9 to 5 (level 9 cost 130 ms per `/api/sun`). The page draws walkways
as 4 multi-polylines instead of 96 k layers. The overlay covers only the visible view.

Memory notes: the rasters dominate the server (500 MB). The router only needs the network and the sun maps (stored as
uint8 in memory now, 2.4 MB per date). The rasters are needed only for on-demand slices and overlays, so they could be
memory-mapped or kept as int16 decimetres (half the size) if memory matters.

---

## Original Back Bay prototype

Measured on the build machine (Apple Silicon laptop, numba parallel), Back Bay prototype.

## Current numbers

| step | size | time |
|---|---|---|
| LiDAR → 1 m DSM/DTM (`build_terrain_lidar`) | 2,887 EPT nodes, 101 M points, 2800×2150 grid (6 km²) | ~60 s (download dominated; ~515 MB cache) |
| Walk network (`network.build`) | 14,951 segments, 13,561 nodes, 72,639 sample points, 145 km | 1.8 s |
| Sun map for one date (`sunmap.build`) | 25 times × 72,639 rays (≤800 steps each) | 0.2–0.5 s |
| Shade raster, full study bbox (M1) | 2.8 M rays | ~1.1 s |
| Server cold start | rasters + network + router | 0.6 s |
| `POST /route` | 1.5 km walk / 2.6 km corner-to-corner | ~75 ms / ~110 ms |
| `GET /api/sun` | precomputed / outside window / new date | 27 ms / 300 ms / 340 ms |
| `GET /api/overlay.png` | 600×889 px, 533 k rays | ~380 ms (then cached) |
| `GET /api/segments` | 0.82 MB JSON, 0.16 MB gzipped | 0.36 s first call, cached |
| Server memory | | ~540 MB peak RSS (rasters + scientific stack) |

Where the time goes: the ray marcher is the only heavy kernel. It early-exits once the ray is above
the tallest object (262 m), so a ray costs ≤ 800 steps at 1 m. The cost is near the cap only for very
low sun (< 2°), when all of Back Bay is in shade anyway. Routing is pure Python `heapq` Dijkstra
and handles this graph size comfortably.

## What it would take to cover all of Boston (~125 km² of land, ~20× the prototype)

1. **Terrain.** ~2–2.5 B LiDAR points (~10 GB of EPT LAZ) from the same 2021 dataset. The streaming
   numba binning already handles it; process in 1.5 km tiles with an 800 m halo, in parallel. Expect
   ~20–30 min of mostly download. At 1 m resolution the rasters are 125 M cells. Store them as int16
   decimetres (≈250 MB per layer) or as tiled COGs, and memory-map them. The server needs the
   rasters only for on-demand slices and overlays, not for routing.
2. **Network.** Boston's sidewalk mapping in OSM is good downtown and in Back Bay but patchy in the
   neighbourhoods, so the synthetic two-side code path (`network.py`) would do much more of the
   work. Expect ~3,000 km of walkways, ~300 k segments and ~1.5 M sample points. Before relying
   on mid-block crossings, add a legality check (crossing tags, divided roads, highway ramps).
3. **Sun maps: index by sun position, not by date.** A segment's sun state depends only on the sun's
   (azimuth, altitude) and the tree season, not on the calendar date. Precompute one table on an
   (az, alt) grid covering every sunset window of the year, e.g. az 200–310° every 1° and alt
   0.5–25° every 0.5°: ~5,500 slices × 300 k segments ≈ 1.6 GB uint8 per leaf state (much less
   after compression, since most of it is zeros near sunset). That serves every date and minute with
   bilinear interpolation. Compute cost: ~5,500 × 1.5 M rays ≈ 8 B rays, about 1–2 h on a laptop
   or minutes on a GPU/cluster. Today's per-date files are 0.1 MB for Back Bay and would be ~2 MB
   per date citywide, which is also fine if dates stay the unit.
4. **Routing.** Walks stay local (≤ 5 km), so city size barely matters if the search is bounded:
   A* with a Euclidean heuristic is admissible because cost ≥ length. Prune to an ellipse of
   1.6 × the shortest distance. Move the inner loop to numba or a C++ library to stay under
   ~100 ms. Precomputed per-minute sun slices for the search horizon are already used.
5. **Frontend.** Sending every segment (0.16 MB gz here) won't scale 20×. Serve walkway geometry
   as vector tiles (PMTiles/MBTiles) and the per-minute sun state per tile as a compact byte array.
   Render the shadow overlay as XYZ raster tiles.
6. **Ops.** The sun tables and tiles are static, so they can sit on a CDN. Only `/route` needs a
   server, and it is stateless apart from the read-only tables.
