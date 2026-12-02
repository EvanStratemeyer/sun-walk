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
