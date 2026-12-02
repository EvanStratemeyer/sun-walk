"""Ray-marching sun/shade test over a 1 m surface model.

A ground point is lifted to `z0 = DTM + 1.5 m` and we march along the DSM toward the sun's
azimuth. The point is in shade if any DSM cell rises above the sun ray:
    DSM(d) > z0 + d * tan(altitude)
The march stops at `max_dist` (800 m), when the ray climbs above the tallest object in the
raster, or when it leaves the raster (outside = unobstructed). Sun below 0.5 deg => shade.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from numba import njit, prange

from .config import MAX_RAY_DIST, MIN_SUN_ALTITUDE, OBSERVER_HEIGHT, RAY_STEP


@dataclass
class Grid:
    """North-up raster. data[row, col]; row 0 is the northern edge (y = ymax)."""
    data: np.ndarray
    xmin: float
    ymax: float
    res: float

    @property
    def shape(self):
        return self.data.shape

    @property
    def xmax(self):
        return self.xmin + self.data.shape[1] * self.res

    @property
    def ymin(self):
        return self.ymax - self.data.shape[0] * self.res

    def sample(self, xs, ys) -> np.ndarray:
        """Nearest-cell lookup; NaN outside the grid."""
        xs = np.asarray(xs, dtype=np.float64)
        ys = np.asarray(ys, dtype=np.float64)
        c = np.floor((xs - self.xmin) / self.res).astype(np.int64)
        r = np.floor((self.ymax - ys) / self.res).astype(np.int64)
        ok = (r >= 0) & (r < self.shape[0]) & (c >= 0) & (c < self.shape[1])
        out = np.full(xs.shape, np.nan, dtype=np.float64)
        out[ok] = self.data[r[ok], c[ok]]
        return out

    def cell_centers(self, stride: int = 1):
        rows = np.arange(0, self.shape[0], stride)
        cols = np.arange(0, self.shape[1], stride)
        xs = self.xmin + (cols + 0.5) * self.res
        ys = self.ymax - (rows + 0.5) * self.res
        return np.meshgrid(xs, ys)


def sun_vector(azimuth_deg: float):
    """Unit horizontal step (east, north) pointing toward the sun."""
    a = math.radians(azimuth_deg)
    return math.sin(a), math.cos(a)


@njit(parallel=True, cache=True)
def _march(dsm, xmin, ymax, res, xs, ys, z0s, dx, dy, tan_alt, step, max_dist, zmax, out):
    nr, nc = dsm.shape
    for i in prange(xs.shape[0]):
        z0 = z0s[i]
        if not (z0 == z0):  # NaN ground -> unknown, call it sunny
            out[i] = False
            continue
        shaded = False
        d = step
        while d <= max_dist:
            ray = z0 + d * tan_alt
            if ray > zmax:
                break
            x = xs[i] + dx * d
            y = ys[i] + dy * d
            c = int(math.floor((x - xmin) / res))
            r = int(math.floor((ymax - y) / res))
            if r < 0 or r >= nr or c < 0 or c >= nc:
                break
            h = dsm[r, c]
            if h > ray:
                shaded = True
                break
            d += step
        out[i] = shaded


def in_shade(dsm: Grid, xs, ys, ground_z, azimuth: float, altitude: float,
             step: float = RAY_STEP, max_dist: float = MAX_RAY_DIST,
             observer_height: float = OBSERVER_HEIGHT, zmax: float | None = None) -> np.ndarray:
    """Boolean shade mask for points (xs, ys) whose ground elevation is `ground_z`."""
    xs = np.ascontiguousarray(np.ravel(xs), dtype=np.float64)
    ys = np.ascontiguousarray(np.ravel(ys), dtype=np.float64)
    z0 = np.ascontiguousarray(np.ravel(ground_z), dtype=np.float64) + observer_height
    if altitude < MIN_SUN_ALTITUDE:
        return np.ones(xs.shape, dtype=bool)
    if zmax is None:
        zmax = float(np.nanmax(dsm.data))
    dx, dy = sun_vector(azimuth)
    out = np.empty(xs.shape, dtype=np.bool_)
    _march(dsm.data, float(dsm.xmin), float(dsm.ymax), float(dsm.res), xs, ys, z0,
           dx, dy, math.tan(math.radians(altitude)), float(step), float(max_dist), float(zmax), out)
    return out


def shade_raster(dsm: Grid, dtm: Grid, azimuth: float, altitude: float, stride: int = 1,
                 **kw) -> np.ndarray:
    """Shade mask on (a strided subset of) the raster grid, for maps/overlays."""
    X, Y = dsm.cell_centers(stride)
    gz = dtm.sample(X.ravel(), Y.ravel())
    return in_shade(dsm, X.ravel(), Y.ravel(), gz, azimuth, altitude, **kw).reshape(X.shape)


@njit(parallel=True, cache=True)
def _march_t(bld, full, xmin, ymax, res, xs, ys, z0s, dx, dy, tan_alt, step, max_dist, zmax, tv, out):
    nr, nc = bld.shape
    for i in prange(xs.shape[0]):
        z0 = z0s[i]
        if not (z0 == z0):
            out[i] = 1.0
            continue
        t = 1.0
        in_canopy = False
        d = step
        while d <= max_dist:
            ray = z0 + d * tan_alt
            if ray > zmax:
                break
            x = xs[i] + dx * d
            y = ys[i] + dy * d
            c = int(math.floor((x - xmin) / res))
            r = int(math.floor((ymax - y) / res))
            if r < 0 or r >= nr or c < 0 or c >= nc:
                break
            if bld[r, c] > ray:
                t = 0.0
                break
            if full[r, c] > ray:
                if not in_canopy:
                    t *= tv
                    in_canopy = True
                    if t < 0.05:
                        t = 0.0
                        break
            else:
                in_canopy = False
            d += step
        out[i] = t


def sun_transmittance(dsm_bld: Grid, dsm_full: Grid, xs, ys, ground_z, azimuth: float, altitude: float,
                      canopy_t: float, step: float = RAY_STEP, max_dist: float = MAX_RAY_DIST,
                      observer_height: float = OBSERVER_HEIGHT, zmax: float | None = None) -> np.ndarray:
    """Fraction of direct sun reaching each point (0 = shade, 1 = full sun).

    Buildings/ground (dsm_bld) block completely; vegetation (cells where dsm_full rises above the
    ray but dsm_bld does not) multiplies by `canopy_t` per crown crossed. canopy_t=0 is identical
    to `~in_shade(dsm_full, ...)`.
    """
    xs = np.ascontiguousarray(np.ravel(xs), dtype=np.float64)
    ys = np.ascontiguousarray(np.ravel(ys), dtype=np.float64)
    z0 = np.ascontiguousarray(np.ravel(ground_z), dtype=np.float64) + observer_height
    if altitude < MIN_SUN_ALTITUDE:
        return np.zeros(xs.shape)
    if zmax is None:
        zmax = float(np.nanmax(dsm_full.data))
    dx, dy = sun_vector(azimuth)
    out = np.empty(xs.shape, dtype=np.float64)
    _march_t(dsm_bld.data, dsm_full.data, float(dsm_full.xmin), float(dsm_full.ymax), float(dsm_full.res),
             xs, ys, z0, dx, dy, math.tan(math.radians(altitude)), float(step), float(max_dist), float(zmax),
             float(canopy_t), out)
    return out
