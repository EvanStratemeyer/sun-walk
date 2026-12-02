# Sun Walk — overnight build prompt for Claude Code

You are building a working prototype, unattended, while I sleep. Do not stop to ask me questions. When a decision is needed, make the most reasonable choice, write it in DECISIONS.md, and keep going. Work through the milestones in order, commit to git after each one, and keep PROGRESS.md updated so I can see where you got to in the morning.

## The idea
A walking app that finds the sunniest route between two points around sunset. Low sun means long shadows from buildings and trees. Given a start, a destination, a date and a departure time, the app picks a route (and which side of the street) that keeps the walker in direct sun as much as possible, trading extra distance for sun according to a user slider.

This build covers **planning only** (no live turn-by-turn navigation) and **walk-to-a-destination only** (no time-budget loops yet).

## Scope
- Area: Back Bay, Boston. Bounding box roughly lat 42.344 to 42.356, lon -71.092 to -71.068 (Commonwealth Ave, Newbury, Boylston, Copley Square). Adjust slightly if needed and log it.
- Everything must run locally with free data and no API keys. Use Leaflet with OpenStreetMap tiles, not Mapbox.
- Python 3.11+, virtualenv, pinned requirements.txt.

## Tech
- Sun position: pvlib (time zone America/New_York).
- Streets: OSMnx, walking network for the bounding box.
- Heights: LiDAR via PDAL or laspy into a 1 m raster (numpy/rasterio).
- Backend: FastAPI. Frontend: a single static HTML page with Leaflet, served by the backend.

## Data (with fallbacks, in this order)
1. **USGS 3DEP LiDAR** for the bounding box. Find the tiles through the USGS National Map API (TNM Access) or the 3DEP Entwine/EPT point cloud on AWS. Build a DSM (highest return, includes buildings and trees) and a DTM (ground). Cache to data/.
2. If LiDAR can't be downloaded or processed within about 90 minutes of trying, fall back to **OpenStreetMap buildings** with `height` or `building:levels` (3.2 m per level; default 4 levels when missing) extruded over flat ground. Back Bay is flat, so this is acceptable. Mark trees as missing in DECISIONS.md.
3. Never block on data. A working pipeline on fallback data beats nothing.

## Milestones

### M1 — Sun-or-shade engine (most important; finish this first)
- `sun.py`: azimuth and altitude for any datetime and location.
- `shadow.py`: for a ground point at 1.5 m above the DTM, step along the DSM toward the sun's azimuth (0.5 to 1 m steps, up to 800 m or until past the tallest object). The point is in shade if any DSM cell rises above the sun ray: `DSM(d) > z0 + d * tan(altitude)`. Sun below 0.5° means shade everywhere.
- Unit tests: pvlib against a known solar position; a synthetic 30 m box casts a shadow of the correct length and direction.
- Output: `out/m1_backbay_shade.png` and an HTML map colouring the streets sunny or shady, for **today at 60 minutes before sunset** (compute sunset; in December it's around 4:15 pm, so don't hardcode 5 pm).

### M2 — Precomputed sun map
- Split every street edge into about 10 m segments. Sample each one every 5 minutes from 2 hours before sunset to sunset, for a chosen date.
- Model **both sides of the street**: offset sample points about 6 m left and right of the centreline (or use OSM sidewalk ways where they exist), so each street becomes two walkable sides joined by crossing edges at intersections and at mid-block every ~100 m.
- Store the sun fraction per (segment, time) in a compact format (parquet or npz). Make it fast; vectorise or use numba.

### M3 — Time-aware router
- Walking speed 1.35 m/s. As the search expands, track the arrival time at each segment and look up its sun state at that moment.
- Edge cost = `length * (1 + w * shade_fraction * K)`, where `w` is the slider from 0 (shortest route) to 1 (maximum sun) and K is tuned so that at w=1 the detour stays under about 1.6x the shortest distance. Log the chosen K.
- Return: route geometry, per-segment sun or shade, total distance, total time, % in sun, and the same stats for the plain shortest route for comparison.

### M4 — API and map page
- `POST /route` {start, end, date, depart_time, sun_weight} → the M3 result.
- Page: click start and destination on the map, pick date and departure time, sun slider, "Plan walk" button. Draw the route coloured gold for sun and grey for shade, show the shortest route faded for comparison, and a stats box. Include a time scrubber that previews the shade map for any minute.
- `README.md` with exact commands to set up, run and open the app.

### M5 — Only if M1 to M4 are done
- Precompute more dates (one per month) and a date picker that uses them.
- Shadow overlay rendered as a semi-transparent raster.
- Performance notes and what it would take to cover all of Boston.

## Quality bar
- Each milestone must actually run. Run the tests and the scripts yourself, look at the output images, and fix what's wrong before moving on.
- Sanity checks to log in PROGRESS.md: the sunny fraction drops as sunset approaches; the north side of east-west streets (Comm Ave, Boylston) gets more sun in the late afternoon than the south side; routes at w=0 equal the shortest path.
- If something is stuck for more than about 45 minutes, write down what failed, simplify, and move on.

## Morning summary
Finish by writing SUMMARY.md: what works, how to run it, screenshots in out/, what's on fallback data, known issues, and the three next steps you'd recommend.
