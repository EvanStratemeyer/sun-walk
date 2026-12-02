"""Project-wide constants."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
OUT = ROOT / "out"
STATIC = ROOT / "static"

TZ = "America/New_York"

# Study area (WGS84). See DECISIONS.md ("Expansion"). Back Bay + Fenway/Kenmore + BU Charles River campus
# + Allston (incl. Lower Allston up to the river) + North Brookline (Coolidge Corner, Beacon St, Brookline
# Village). The walk network is clipped to Boston + Brookline inside this box (no Cambridge).
BBOX = dict(south=42.329, north=42.370, west=-71.140, east=-71.068)
CENTER = (42.3495, -71.104)  # lat, lon (used for sun position)
# The original Back Bay prototype box (kept for reference / regression checks).
BBOX_BACKBAY = dict(south=42.344, north=42.356, west=-71.092, east=-71.068)

# Projected CRS for all geometry work: NAD83(2011) / UTM 19N (matches the 2021 3DEP LiDAR).
CRS = "EPSG:6348"

# Raster grid (1 m) in CRS coordinates: study box + buffer so shadows cast from outside it are caught.
# The bbox spans E 323682-329725, N 4688377-4693076. Buffers: 800 m (= MAX_RAY_DIST) on the west, where the
# sun sets; 650 m south (Dec sunset azimuth ~218 deg: an 800 m ray goes 630 m south); 450 m north (Jun
# azimuth ~303 deg: 440 m north); 300 m east (no late-day sun from the east). 7150 x 5810 cells.
GRID_XMIN, GRID_XMAX = 322880.0, 330030.0
GRID_YMIN, GRID_YMAX = 4687720.0, 4693530.0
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
