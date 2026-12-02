"""Small geometry helpers."""
from __future__ import annotations

import numpy as np
from pyproj import Transformer

from .config import BBOX, CRS

_to_ll = Transformer.from_crs(CRS, 4326, always_xy=True)
_to_xy = Transformer.from_crs(4326, CRS, always_xy=True)


def to_lonlat(x, y):
    return _to_ll.transform(x, y)


def to_xy(lon, lat):
    return _to_xy.transform(lon, lat)


def bbox_xy():
    xs, ys = to_xy([BBOX["west"], BBOX["east"], BBOX["west"], BBOX["east"]],
                   [BBOX["south"], BBOX["south"], BBOX["north"], BBOX["north"]])
    return min(xs), min(ys), max(xs), max(ys)


def sample_line(line, spacing: float):
    """Points along a LineString every ~`spacing` m (segment midpoints of equal pieces)."""
    L = line.length
    n = max(1, int(round(L / spacing)))
    d = (np.arange(n) + 0.5) * L / n
    pts = [line.interpolate(v) for v in d]
    return np.array([p.x for p in pts]), np.array([p.y for p in pts])
