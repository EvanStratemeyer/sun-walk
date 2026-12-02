# Progress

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
