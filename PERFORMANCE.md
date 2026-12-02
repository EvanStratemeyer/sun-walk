# Performance notes and scaling to all of Boston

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
