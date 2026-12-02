"""FastAPI backend: routing API, sun-map API and the static Leaflet page.

run:  .venv/bin/uvicorn sunwalk.app:app --port 8000   then open http://localhost:8000
"""
from __future__ import annotations

import datetime as dt
import io
import threading
from functools import lru_cache

import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import area
from . import sunmap as sunmap_mod
from .config import BBOX, CENTER, STATIC, TZ, canopy_transmittance
from .geo import to_lonlat, to_xy
from .model import ShadeModel
from .network import Network
from .router import Router
from .sun import sun_position, sunset

app = FastAPI(title="Sun Walk", version="0.1")
app.add_middleware(GZipMiddleware, minimum_size=1000, compresslevel=5)  # level 9 cost ~130 ms per /api/sun

_state: dict = {}
_lock = threading.Lock()


def state():
    with _lock:
        if not _state:
            model = ShadeModel()
            net = Network.load()
            _state.update(model=model, net=net, router=Router(net, model))
        return _state


def _parse_date(date: str | None) -> str:
    try:
        return (pd.Timestamp(date).date() if date else dt.date.today()).isoformat()
    except Exception:
        raise HTTPException(400, f"bad date {date!r}")


def _ts(date: str, hhmm: str) -> pd.Timestamp:
    try:
        return pd.Timestamp(f"{date} {hhmm}").tz_localize(TZ)
    except Exception:
        raise HTTPException(400, f"bad time {hhmm!r}")


# ------------------------------------------------------------------ API
class RouteRequest(BaseModel):
    start: tuple[float, float] = Field(..., description="[lat, lon]")
    end: tuple[float, float] = Field(..., description="[lat, lon]")
    date: str | None = Field(None, description="YYYY-MM-DD (default today)")
    depart_time: str = Field(..., description="HH:MM local time (America/New_York)")
    sun_weight: float = Field(0.5, ge=0, le=1)


@app.post("/route")
def route(req: RouteRequest):
    """Sunniest route (M3) plus the plain shortest route for comparison."""
    st = state()
    date = _parse_date(req.date)
    _ts(date, req.depart_time)
    for p in (req.start, req.end):
        if not (BBOX["south"] - 0.003 <= p[0] <= BBOX["north"] + 0.003 and BBOX["west"] - 0.003 <= p[1] <= BBOX["east"] + 0.003):
            raise HTTPException(400, "start/end must be inside the study area (Back Bay, Fenway, BU, Allston, North Brookline)")
    try:
        return st["router"].route(tuple(req.start), tuple(req.end), date, req.depart_time, req.sun_weight)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/meta")
def meta(date: str | None = None):
    st = state()
    d = _parse_date(date)
    ss = sunset(d)
    return {"bbox": BBOX, "center": CENTER, "outline": area.outline_latlng(), "date": d, "sunset": ss.strftime("%H:%M"),
            "default_depart": (ss - pd.Timedelta(minutes=60)).strftime("%H:%M"),
            "precomputed_dates": sunmap_mod.available_dates(), "K": st["router"].K,
            "data_source": st["model"].source, "canopy_transmittance": canopy_transmittance(int(d[5:7])),
            "n_segments": st["net"].n_seg, "today": dt.date.today().isoformat()}


@lru_cache(maxsize=1)
def _segments_payload() -> tuple[bytes, bytes]:
    """(JSON, gzipped JSON) of all segments, built once: ~96k segments is 5.5 MB of JSON, and letting FastAPI
    re-encode it on every request took >2 s."""
    import gzip
    import json
    net = state()["net"]
    lon, lat = to_lonlat(net.geom_xy[:, 0], net.geom_xy[:, 1])
    lat = np.round(lat, 6); lon = np.round(lon, 6)
    out = []
    for i in range(net.n_seg):
        a, b = net.geom_off[i], net.geom_off[i + 1]
        out.append([v for pair in zip(lat[a:b].tolist(), lon[a:b].tolist()) for v in pair])
    raw = json.dumps({"segments": out, "kind": net.kind.tolist()}, separators=(",", ":")).encode()
    return raw, gzip.compress(raw, 6)


@app.get("/api/segments")
def segments(request: Request):
    """All walkway segments as flat [lat, lon, lat, lon, ...] arrays (index = segment id)."""
    raw, gz = _segments_payload()
    if "gzip" in request.headers.get("accept-encoding", ""):
        return Response(gz, media_type="application/json", headers={"Content-Encoding": "gzip", "Vary": "Accept-Encoding"})
    return Response(raw, media_type="application/json")


@app.get("/api/sun")
def sun(date: str | None = None, time: str = Query(..., description="HH:MM")):
    """Sun fraction (0-100) of every segment at one minute, for the time scrubber."""
    st = state()
    d = _parse_date(date)
    t = _ts(d, time)
    sm = st["router"].sunmap(d)
    s = sm.at(t)
    sp = sun_position(t)
    import json
    body = {"date": d, "time": t.strftime("%H:%M"), "azimuth": round(float(sp.azimuth.iloc[0]), 1),
            "altitude": round(float(sp.altitude.iloc[0]), 2), "sunset": sm.sunset.strftime("%H:%M"),
            "sun": np.round(np.asarray(s) * 100).astype(int).tolist(),
            "sun_pct": round(float(np.average(s, weights=st["net"].length)) * 100, 1)}
    return Response(json.dumps(body, separators=(",", ":")), media_type="application/json")  # skip jsonable_encoder


# M5: semi-transparent shade raster on a lat/lon-aligned grid (so it sits right on Leaflet). The study area
# is now ~25x the original prototype, so the image covers only the requested view (clamped to the bbox and
# snapped to a 0.0005 deg grid so nearby views share the cache), at ~2.2 m or coarser, max ~1400 px a side.
OVERLAY_RES_DEG = (0.00002, 0.000027)  # ~2.2 m in lat and lon
OVERLAY_SNAP = 0.0005
OVERLAY_MAX_PX = 1400


def overlay_bounds_for(s=None, w=None, n=None, e=None) -> tuple[float, float, float, float]:
    """Requested view clamped to the bbox and snapped outward to the cache grid: (s, w, n, e)."""
    import math
    B = BBOX
    s = B["south"] if s is None else max(s, B["south"])
    n = B["north"] if n is None else min(n, B["north"])
    w = B["west"] if w is None else max(w, B["west"])
    e = B["east"] if e is None else min(e, B["east"])
    if s >= n or w >= e:
        raise HTTPException(400, "view does not overlap the study area")
    q = OVERLAY_SNAP
    s, w = max(math.floor(s / q) * q, B["south"]), max(math.floor(w / q) * q, B["west"])
    n, e = min(math.ceil(n / q) * q, B["north"]), min(math.ceil(e / q) * q, B["east"])
    return round(s, 6), round(w, 6), round(n, 6), round(e, 6)


@lru_cache(maxsize=64)
def _overlay_png(date: str, hhmm: str, bounds: tuple) -> bytes:
    from PIL import Image
    st = state()
    s, w, n, e = bounds
    rows = int(round((n - s) / OVERLAY_RES_DEG[0]))
    cols = int(round((e - w) / OVERLAY_RES_DEG[1]))
    f = max(1.0, max(rows, cols) / OVERLAY_MAX_PX)
    rows, cols = max(1, int(rows / f)), max(1, int(cols / f))
    lats = n - (np.arange(rows) + 0.5) * (n - s) / rows   # image exactly spans the bounds
    lons = w + (np.arange(cols) + 0.5) * (e - w) / cols
    LON, LAT = np.meshgrid(lons, lats)
    x, y = to_xy(LON.ravel(), LAT.ravel())
    v, _, _ = st["model"].sun_at(np.asarray(x), np.asarray(y), _ts(date, hhmm))
    v = v.reshape(LAT.shape)
    h = st["model"].dsm_bld.sample(x, y).reshape(LAT.shape) - st["model"].dtm.sample(x, y).reshape(LAT.shape)
    rgba = np.zeros(LAT.shape + (4,), np.uint8)
    rgba[..., 0], rgba[..., 1], rgba[..., 2] = 20, 30, 70          # shade: dark blue
    rgba[..., 3] = np.round((1 - v) * 120).astype(np.uint8)
    roof = h > 2.5                                                  # don't tint rooftops
    rgba[roof, 3] = 0
    buf = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(buf, "PNG", optimize=True)
    return buf.getvalue()


@app.get("/api/overlay.png")
def overlay(date: str | None = None, time: str = Query(...), s: float | None = None, w: float | None = None,
            n: float | None = None, e: float | None = None):
    """Shade raster for the view (s, w, n, e in degrees; default: whole study area). The image spans exactly
    `overlay_bounds_for(s, w, n, e)`, also returned in the X-Bounds header as "s,w,n,e"."""
    d = _parse_date(date)
    _ts(d, time)
    hhmm = time[:5]
    b = overlay_bounds_for(s, w, n, e)
    return Response(_overlay_png(d, hhmm, b), media_type="image/png",
                    headers={"Cache-Control": "max-age=3600", "X-Bounds": ",".join(map(str, b))})


@app.get("/api/overlay_bounds")
def overlay_bounds(s: float | None = None, w: float | None = None, n: float | None = None, e: float | None = None):
    b = overlay_bounds_for(s, w, n, e)
    return [[b[0], b[1]], [b[2], b[3]]]


# ------------------------------------------------------------------ static page
app.mount("/static", StaticFiles(directory=STATIC), name="static")
# The static, server-free version of the app (what GitHub Pages serves) at /app/ for local development.
_SITE = STATIC.parent / "site"
if _SITE.exists():
    app.mount("/app", StaticFiles(directory=_SITE, html=True), name="site")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")
