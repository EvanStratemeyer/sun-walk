# Sun Walk — expand the map to BU, Allston and North Brookline

Work unattended. Don't stop to ask questions: make the most reasonable choice, log it in DECISIONS.md, and keep going. Commit after each step and keep PROGRESS.md updated. Read SUMMARY.md, DECISIONS.md and PERFORMANCE.md first so you know how the current build works.

## Step 0 — Check the sun slider first
The user reports that moving the sun preference slider doesn't change the route. Run `scripts/diag_slider.py` and look at the results.
- If routes change in March but not on today's date, it's December having almost no sun, not a bug. Note it in PROGRESS.md and move on.
- If routes never change in any case, find and fix the bug (router, API or the page's JavaScript), add a test that fails without the fix, and commit.
Either way, also make it visible: when the sunny route and the shortest route are identical, the page should say so (for example "No sunnier route within 1.6× distance at this time"), so the user isn't left wondering.

## Step 1 — New study area
Extend the area west to cover Boston University's Charles River campus, Allston (including Lower Allston up to the river) and North Brookline (Coolidge Corner, Beacon St, Brookline Village), keeping all of Back Bay.
- New bounding box, roughly: lat 42.330 to 42.366, lon -71.140 to -71.068. Adjust slightly if it cuts through a neighbourhood awkwardly, and log the final values.
- The height raster must extend beyond the bounding box far enough to catch shadows cast from outside it: at least MAX_RAY_DIST (800 m) on the west, north-west and south-west sides, where the sun sets, and a smaller buffer elsewhere. Update the GRID_* constants to match.
- Include riverside paths (the Esplanade and paths along the Charles by BU) in the walk network. They're likely to be some of the sunniest walks.

## Step 2 — Data
- LiDAR: use the same 2021 USGS 3DEP dataset through the AWS EPT copy and the reader in `sunwalk/ept.py` (the USGS download server rate-limited us last time). Check that the 2021 dataset covers Brookline and Allston. If any part isn't covered, use the next best 3DEP project for that part, or the OSM-buildings fallback just there, and log which areas use what.
- OSM: fetch the walk network, sidewalks and buildings for the new area. Brookline is a separate town, so sidewalk mapping may be patchier there. The existing ±6 m synthetic street sides handle that.
- Keep the 1 m resolution. Expect the rasters to be roughly 10× bigger than before. Check memory use and keep large files out of git (.gitignore).

## Step 3 — Rebuild and retune
- Rebuild the terrain, the two-sided segment network and the sun maps for every date that was precomputed before.
- Re-run the K tuning with routes sampled across the whole new area, keeping the 1.6× detour guard.
- Router speed: target under about 300 ms for a 3 km route. If the pure-Python search is too slow on the bigger graph, move its inner loop to numba or a similar approach, and log the before and after times.
- Update the page's starting view and the study-area outline to fit the new area.

## Step 4 — Check it
- All existing tests pass. Update any that hard-code the old area, and add tests for points in BU, Allston and Brookline.
- Sanity checks in PROGRESS.md: sun drops toward sunset across the whole area; spot-check Comm Ave through BU, Beacon St in Brookline and Harvard Ave in Allston; a route from BU to Coolidge Corner and one from Allston to Back Bay at several slider values.
- Render `out/expand_shade.png` (whole area, sun and shade an hour before sunset on 20 March) and a few example routes.

## Finish
Add an "Expansion" section to SUMMARY.md: what changed, the final area, data sources per area, router speed, the slider finding from Step 0, and known issues.
