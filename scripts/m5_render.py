"""M5 pictures: monthly sun curves, the north/south-side seasonal flip, and the shadow overlay.

writes out/m5_monthly_sun.png, out/m5_overlay_<date>.png, out/m5_monthly.txt
"""
import io
import os

os.environ.setdefault("MPLCONFIGDIR", "data/cache/mpl")
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from fastapi.testclient import TestClient
from PIL import Image

from scripts.sanity_m2 import side_labels
from sunwalk import sunmap
from sunwalk.app import app, state
from sunwalk.config import BBOX, OUT, TZ
from sunwalk.geo import bbox_xy, to_xy
from sunwalk.network import Network
from sunwalk.sun import sun_position


def main():
    net = Network.load()
    L = net.length.astype(float)
    x0, y0, x1, y1 = bbox_xy()
    mids = np.array([net.coords(i).mean(0) for i in range(net.n_seg)])
    inside = (mids[:, 0] > x0) & (mids[:, 0] < x1) & (mids[:, 1] > y0) & (mids[:, 1] < y1)
    labels = side_labels(net)["Commonwealth Avenue"]
    n, s = labels == 1, labels == -1
    dates = [d for d in sunmap.available_dates() if d.endswith("-21")]
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(16, 6.2))
    cmap = plt.get_cmap("twilight")
    rows = []
    for i, d in enumerate(dates):
        sm = sunmap.SunMap(d, net)
        mins = (sm.times - sm.times[-1]) / 60
        frac = (sm.sun[:, inside] * L[inside]).sum(1) / L[inside].sum() * 100
        a1.plot(mins, frac, color=cmap(i / 12), lw=2, label=pd.Timestamp(d).strftime("%b"))
        sn = (sm.sun[:, n] * L[n]).sum(1).mean() / L[n].sum() * 100
        ss_ = (sm.sun[:, s] * L[s]).sum(1).mean() / L[s].sum() * 100
        az = sun_position(pd.to_datetime(sm.times[[0, -1]], unit="s", utc=True).tz_convert(TZ))["azimuth"].values
        rows.append((pd.Timestamp(d).strftime("%b"), frac[0], frac[12], sn, ss_, az[0], az[1], sm.sunset.strftime("%H:%M")))
    a1.set_xlabel("minutes before sunset"); a1.set_ylabel("% of walkway length in direct sun")
    a1.set_title("Back Bay walkways in sun, 21st of each month"); a1.legend(ncol=2, fontsize=9); a1.grid(alpha=.3)
    m = [r[0] for r in rows]
    xx = np.arange(len(m))
    a2.bar(xx - 0.2, [r[3] for r in rows], 0.4, color="#f5b300", label="north-side sidewalk")
    a2.bar(xx + 0.2, [r[4] for r in rows], 0.4, color="#6b7280", label="south-side sidewalk")
    a2.set_xticks(xx, m); a2.set_ylabel("mean % sun over sunset−2h … sunset")
    a2.set_title("Commonwealth Ave (axis 255°): which side is sunnier?\nsun south of the street axis (Oct–Feb) → north side wins")
    a2.legend(); a2.grid(alpha=.3, axis="y")
    plt.tight_layout(); plt.savefig(OUT / "m5_monthly_sun.png", dpi=90); plt.close(fig)
    txt = "month  sunset  sun%@-120  sun%@-60  CommAve N/S  sun az over window\n" + "\n".join(
        f"{r[0]:5s}  {r[7]}   {r[1]:6.1f}%   {r[2]:6.1f}%   {r[3]:5.1f}/{r[4]:5.1f}%   {r[5]:.0f}°→{r[6]:.0f}°" for r in rows)
    print(txt)
    (OUT / "m5_monthly.txt").write_text(txt + "\n")

    # overlay as served to the browser, composited over the nDSM for context
    client = TestClient(app)
    st = state()
    for date, t in (("2026-12-02", "15:12"), ("2026-03-20", "17:30")):
        png = client.get(f"/api/overlay.png?date={date}&time={t}").content
        im = np.asarray(Image.open(io.BytesIO(png)))
        rows_, cols_ = im.shape[:2]
        lat = BBOX["north"] - (np.arange(rows_) + 0.5) * (BBOX["north"] - BBOX["south"]) / rows_
        lon = BBOX["west"] + (np.arange(cols_) + 0.5) * (BBOX["east"] - BBOX["west"]) / cols_
        LON, LAT = np.meshgrid(lon, lat)
        x, y = to_xy(LON.ravel(), LAT.ravel())
        h = (st["model"].dsm.sample(x, y) - st["model"].dtm.sample(x, y)).reshape(LAT.shape)
        base = np.where(h > 2.5, 0.55, 0.97)[..., None] * np.array([1, 1, 1.0])
        a = im[..., 3:4] / 255.0
        comp = base * (1 - a) + (im[..., :3] / 255.0) * a
        fig, ax = plt.subplots(figsize=(14, 9))
        ax.imshow(comp, extent=(BBOX["west"], BBOX["east"], BBOX["south"], BBOX["north"]),
                  aspect=1 / np.cos(np.radians(42.35)))
        ax.set_title(f"/api/overlay.png {date} {t}: semi-transparent shadow raster (dark = shade), as drawn over the Leaflet map")
        ax.set_xticks([]); ax.set_yticks([])
        plt.tight_layout(); plt.savefig(OUT / f"m5_overlay_{date}.png", dpi=80); plt.close(fig)
    print("wrote m5 images")


if __name__ == "__main__":
    main()
