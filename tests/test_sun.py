import numpy as np
import pandas as pd
import pvlib

from sunwalk.sun import sun_position, sunset, sample_times


def test_pvlib_matches_nrel_spa_reference():
    # Reda & Andreas (2004) NREL SPA worked example: Golden, CO, 2003-10-17 12:30:30 (UTC-7).
    t = pd.DatetimeIndex(["2003-10-17 12:30:30"]).tz_localize("Etc/GMT+7")
    sp = pvlib.solarposition.get_solarposition(
        t, 39.742476, -105.1786, altitude=1830.14, pressure=82000, temperature=11,
        method="nrel_numpy", delta_t=67)
    assert abs(sp["apparent_zenith"].iloc[0] - 50.11162) < 1e-3
    assert abs(sp["azimuth"].iloc[0] - 194.34024) < 1e-3


def test_boston_equinox_noon_altitude():
    # Solar noon near the March equinox: altitude ~ 90 - latitude, azimuth ~ 180.
    sp = pvlib.solarposition.get_solarposition(
        pd.DatetimeIndex(["2026-03-20"]).tz_localize("America/New_York"), 42.35, -71.08)
    noon = pvlib.solarposition.sun_rise_set_transit_spa(sp.index, 42.35, -71.08)["transit"].iloc[0]
    s = sun_position(noon)
    assert abs(s["altitude"].iloc[0] - (90 - 42.35)) < 0.8
    assert abs(s["azimuth"].iloc[0] - 180) < 0.5


def test_december_sunset_boston():
    ss = sunset("2026-12-02")
    assert ss.hour == 16 and 5 <= ss.minute <= 20  # ~4:12 pm EST
    s = sun_position(ss - pd.Timedelta(minutes=60))
    assert 225 < s["azimuth"].iloc[0] < 235
    assert 6 < s["altitude"].iloc[0] < 11
    # at sunset the sun is at (just below) the horizon
    assert abs(sun_position(ss)["altitude"].iloc[0]) < 1.0


def test_sample_times_end_at_sunset():
    ts = sample_times("2026-12-02")
    assert len(ts) == 25
    assert (np.diff(ts.asi8) == 5 * 60 * 10**9).all()
    alts = sun_position(ts)["altitude"].to_numpy()
    assert (np.diff(alts) < 0).all()  # sun keeps going down
