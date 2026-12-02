"""Project-wide constants."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
OUT = ROOT / "out"
STATIC = ROOT / "static"

TZ = "America/New_York"

# Study area (WGS84). See DECISIONS.md.
BBOX = dict(south=42.344, north=42.356, west=-71.092, east=-71.068)
CENTER = (42.350, -71.080)  # lat, lon (used for sun position)

# Projected CRS for all geometry work: NAD83(2011) / UTM 19N (matches the 2021 3DEP LiDAR).
CRS = "EPSG:6348"

# Raster grid (1 m) in CRS coordinates: study area + buffer so shadows cast from outside
# the bbox (mostly from the west at sunset) are captured. LiDAR tiles cover E 327000-330000,
# N 4689000-4692000.
GRID_XMIN, GRID_XMAX = 327200.0, 330000.0
GRID_YMIN, GRID_YMAX = 4689650.0, 4691800.0
RES = 1.0

OBSERVER_HEIGHT = 1.5      # m above DTM
MIN_SUN_ALTITUDE = 0.5     # deg; below this everything is shade
MAX_RAY_DIST = 800.0       # m
RAY_STEP = 1.0             # m (precompute); tests also use 0.5

WALK_SPEED = 1.35          # m/s
SEGMENT_LEN = 10.0         # m
SIDE_OFFSET = 6.0          # m from centreline for each street side
MIDBLOCK_CROSSING = 100.0  # m
SUNMAP_STEP_MIN = 5
SUNMAP_WINDOW_MIN = 120

# Vegetation: each tree crown the sun ray passes through multiplies direct sun by this factor.
# Buildings always block fully. 0 reproduces the strict "any DSM cell above the ray" rule.
CANOPY_T_LEAF_OFF = 0.6    # Nov-Apr (bare branches)
CANOPY_T_LEAF_ON = 0.15    # May-Oct
LEAF_ON_MONTHS = (5, 6, 7, 8, 9, 10)


def canopy_transmittance(month: int) -> float:
    return CANOPY_T_LEAF_ON if month in LEAF_ON_MONTHS else CANOPY_T_LEAF_OFF
