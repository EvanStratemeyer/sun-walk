"""Solar position (pvlib, America/New_York)."""
from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd
import pvlib

from .config import CENTER, TZ


def _to_index(when) -> pd.DatetimeIndex:
    idx = pd.DatetimeIndex(np.atleast_1d(pd.to_datetime(when)))
    if idx.tz is None:
        idx = idx.tz_localize(TZ)
    return idx


def sun_position(when, lat: float = CENTER[0], lon: float = CENTER[1]) -> pd.DataFrame:
    """Azimuth (deg clockwise from north) and apparent altitude (deg, refraction-corrected).

    `when` may be a datetime / string / sequence; naive times are interpreted as America/New_York.
    """
    idx = _to_index(when)
    sp = pvlib.solarposition.get_solarposition(idx, lat, lon)
    return pd.DataFrame({"azimuth": sp["azimuth"].to_numpy(),
                         "altitude": sp["apparent_elevation"].to_numpy()}, index=idx)


def azimuth_altitude(when, lat: float = CENTER[0], lon: float = CENTER[1]) -> tuple[float, float]:
    sp = sun_position(when, lat, lon)
    return float(sp["azimuth"].iloc[0]), float(sp["altitude"].iloc[0])


def sunset(date, lat: float = CENTER[0], lon: float = CENTER[1]) -> pd.Timestamp:
    """Local sunset (upper limb at the horizon, with refraction) for a calendar date."""
    d = pd.Timestamp(date).date()
    idx = pd.DatetimeIndex([pd.Timestamp(d).tz_localize(TZ)])
    t = pvlib.solarposition.sun_rise_set_transit_spa(idx, lat, lon)
    return pd.Timestamp(t["sunset"].iloc[0]).tz_convert(TZ)


def sample_times(date, window_min: int = 120, step_min: int = 5, lat=CENTER[0], lon=CENTER[1]):
    """Times every `step_min` from `window_min` before sunset up to sunset (inclusive)."""
    ss = sunset(date, lat, lon).floor("min")
    n = window_min // step_min
    return pd.DatetimeIndex([ss - pd.Timedelta(minutes=step_min * k) for k in range(n, -1, -1)])
