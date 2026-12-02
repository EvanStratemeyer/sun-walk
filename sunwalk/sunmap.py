"""Precomputed sun map: direct-sun fraction for every segment at 5-minute steps.

Stored as data/sunmap/YYYY-MM-DD.npz with
    times  (T,) int64 unix seconds
    sun    (T, S) uint8, sun fraction * 255 (0 = full shade, 255 = full sun)
    az, alt (T,) float32 sun position
Lookups between stored times are linearly interpolated. Times outside the stored window are
computed on demand (and cached in memory), so any departure time works.
"""
from __future__ import annotations

import time as _time
from pathlib import Path

import numpy as np
import pandas as pd

from .config import DATA, MIN_SUN_ALTITUDE, SUNMAP_STEP_MIN, SUNMAP_WINDOW_MIN, TZ
from .network import KIND_INDOOR, Network
from .sun import sample_times, sun_position, sunset

SUNMAP_DIR = DATA / "sunmap"


def compute_slice(model, net: Network, when) -> tuple[np.ndarray, float, float]:
    """Sun fraction (float32, per segment) at one instant."""
    v, az, alt = model.sun_at(net.smp_xy[:, 0], net.smp_xy[:, 1], when, ground_z=net.smp_z)
    cnt = np.bincount(net.smp_seg, minlength=net.n_seg)
    s = np.bincount(net.smp_seg, weights=v, minlength=net.n_seg) / np.maximum(cnt, 1)
    s[net.kind == KIND_INDOOR] = 0.0
    return s.astype(np.float32), az, alt


def build(model, net: Network, date, window_min=SUNMAP_WINDOW_MIN, step_min=SUNMAP_STEP_MIN, log=print) -> Path:
    t0 = _time.time()
    times = sample_times(date, window_min, step_min)
    sun = np.zeros((len(times), net.n_seg), np.uint8)
    az = np.zeros(len(times), np.float32)
    alt = np.zeros(len(times), np.float32)
    for i, t in enumerate(times):
        s, az[i], alt[i] = compute_slice(model, net, t)
        sun[i] = np.round(s * 255).astype(np.uint8)
    SUNMAP_DIR.mkdir(parents=True, exist_ok=True)
    d = pd.Timestamp(date).date().isoformat()
    path = SUNMAP_DIR / f"{d}.npz"
    np.savez_compressed(path, times=(times.asi8 // 10**9).astype(np.int64), sun=sun, az=az, alt=alt)
    log(f"sunmap {d}: {len(times)} times x {net.n_seg:,} segments in {_time.time() - t0:.1f}s "
        f"-> {path.name} ({path.stat().st_size / 1e6:.1f} MB)")
    return path


def available_dates() -> list[str]:
    return sorted(p.stem for p in SUNMAP_DIR.glob("*.npz"))


class SunMap:
    """Sun-fraction lookup for one date, with on-demand slices outside the stored window."""

    def __init__(self, date, net: Network, model=None):
        self.date = pd.Timestamp(date).date().isoformat()
        self.net = net
        self.model = model
        path = SUNMAP_DIR / f"{self.date}.npz"
        if path.exists():
            z = np.load(path)
            self.times = z["times"].astype(np.int64)
            self.sun_u8 = np.ascontiguousarray(z["sun"])     # (T, S) uint8, kept compact in memory
            self.precomputed = self.sun_u8.shape[1] == net.n_seg
            if not self.precomputed:  # stale file from an older network
                self.times = np.zeros(0, np.int64)
        else:
            self.precomputed = False
        if not self.precomputed:
            self.times = np.zeros(0, np.int64)
            self.sun_u8 = np.zeros((0, net.n_seg), np.uint8)
        self._extra: dict[int, np.ndarray] = {}
        self.sunset = sunset(self.date)

    def _slice_exact(self, ts: int) -> np.ndarray:
        if ts in self._extra:
            return self._extra[ts]
        when = pd.Timestamp(ts, unit="s", tz="UTC").tz_convert(TZ)
        alt = float(sun_position(when)["altitude"].iloc[0])
        if alt < MIN_SUN_ALTITUDE or self.model is None:
            s = np.zeros(self.net.n_seg, np.float32)
        else:
            s, _, _ = compute_slice(self.model, self.net, when)
        self._extra[ts] = s
        return s

    def at(self, when) -> np.ndarray:
        """Sun fraction per segment at `when` (Timestamp or unix seconds)."""
        ts = int(when) if isinstance(when, (int, np.integer, float)) else int(pd.Timestamp(when).timestamp())
        T = self.times
        if len(T) and T[0] <= ts <= T[-1]:
            i = int(np.searchsorted(T, ts, side="right") - 1)
            if i >= len(T) - 1:
                return self.row(len(T) - 1)
            f = (ts - T[i]) / (T[i + 1] - T[i])
            return self.row(i) * np.float32(1 - f) + self.row(i + 1) * np.float32(f)
        step = SUNMAP_STEP_MIN * 60
        lo = ts - ts % step
        a, b = self._slice_exact(lo), self._slice_exact(lo + step)
        f = (ts - lo) / step
        return a * (1 - f) + b * f

    @property
    def sun(self) -> np.ndarray:
        """All stored slices as float32 (T, S) sun fractions (scripts/analysis)."""
        return self.sun_u8.astype(np.float32) * np.float32(1 / 255)

    def row(self, i: int) -> np.ndarray:
        """Stored slice i as float32 sun fractions."""
        return self.sun_u8[i].astype(np.float32) * np.float32(1 / 255)

    def slices(self, t_start: int, t_end: int, step: int = 60):
        """Stack of per-minute slices over [t_start, t_end] (for plots / analysis)."""
        ts = np.arange(t_start, t_end + step, step, dtype=np.int64)
        return ts, np.stack([self.at(t) for t in ts])

    def knots(self, t_start: int, t_end: int):
        """Sun-map knots covering [t_start, t_end] for the router: (times float64 (k,), values float32 (k, S)).

        Inside the stored window these are the stored 5-minute rows; outside it, 5-minute clock-aligned
        slices computed on demand. Values between knots are linearly interpolated by the router, which
        reproduces `at()` inside the stored window.
        """
        step = SUNMAP_STEP_MIN * 60
        T = self.times
        ts, rows = [], []
        lo = int(t_start) - int(t_start) % step
        hi = int(t_end) - int(t_end) % step + step
        if len(T):
            for t in range(lo, min(hi, int(T[0]) - 1) + 1, step):        # before the stored window
                ts.append(t); rows.append(self._slice_exact(t))
            i0 = max(int(np.searchsorted(T, t_start, side="right")) - 1, 0)
            i1 = min(int(np.searchsorted(T, t_end, side="left")), len(T) - 1)
            if T[i1] >= t_start - step and T[i0] <= t_end + step:
                for i in range(i0, i1 + 1):
                    ts.append(int(T[i])); rows.append(self.row(i))
            first_after = int(T[-1]) - int(T[-1]) % step + step
            for t in range(max(lo, first_after), hi + 1, step):          # after the stored window
                ts.append(t); rows.append(self._slice_exact(t))
        else:
            for t in range(lo, hi + 1, step):
                ts.append(t); rows.append(self._slice_exact(t))
        order = np.argsort(ts, kind="stable")
        kt = np.asarray(ts, np.float64)[order]
        kv = np.stack([rows[i] for i in order]).astype(np.float32, copy=False)
        return kt, kv
