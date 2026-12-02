"""ShadeModel: terrain + sun position + vegetation season in one place."""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import terrain
from .config import canopy_transmittance
from .shadow import sun_transmittance
from .sun import sun_position


class ShadeModel:
    def __init__(self, patched: bool = True):
        """patched: use the DSMs with post-2021 OSM buildings burned in, when they exist."""
        self.patched = patched and terrain.DSM_PATCHED_PATH.exists() and terrain.DSM_BLD_PATCHED_PATH.exists()
        self.dsm_bld = terrain.read_grid(terrain.dsm_path(False, self.patched))
        self.dsm = terrain.read_grid(terrain.dsm_path(True, self.patched))
        self.dtm = terrain.read_grid(terrain.DTM_PATH)
        self.zmax = float(np.nanmax(self.dsm.data))
        self.source = terrain.source()

    def ground(self, xs, ys):
        return self.dtm.sample(xs, ys)

    def sun_at(self, xs, ys, when, ground_z=None, canopy_t=None):
        """Direct-sun fraction (0..1) at points for one time. Returns (values, azimuth, altitude)."""
        when = pd.Timestamp(when)
        sp = sun_position(when)
        az, alt = float(sp["azimuth"].iloc[0]), float(sp["altitude"].iloc[0])
        if ground_z is None:
            ground_z = self.ground(xs, ys)
        if canopy_t is None:
            canopy_t = canopy_transmittance(when.month)
        v = sun_transmittance(self.dsm_bld, self.dsm, xs, ys, ground_z, az, alt, canopy_t, zmax=self.zmax)
        return v, az, alt
