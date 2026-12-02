"""Render example routes through the same code path as POST /route (FastAPI TestClient).

Writes out/m4_route_*.png and out/m4_routes.txt. The browser UI itself can't be screenshotted
from the build sandbox; these are the closest stand-in.
"""
import os

os.environ.setdefault("MPLCONFIGDIR", "data/cache/mpl")
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from fastapi.testclient import TestClient
from matplotlib.colors import LinearSegmentedColormap

from sunwalk.app import app, state
from sunwalk.config import OUT, TZ
from sunwalk.geo import to_lonlat, to_xy

PLACES = {
    "Hynes (Mass Ave & Boylston)": (42.3478, -71.0873),
    "Public Garden (Arlington & Boylston)": (42.3521, -71.0706),
    "Copley Square": (42.3499, -71.0770),
    "Esplanade (Beacon & Berkeley)": (42.3542, -71.0745),
    "Back Bay Station": (42.3474, -71.0754),
    "Kenmore edge (Comm Ave & Charlesgate)": (42.3497, -71.0905),
}
CASES = [
    ("dec_hynes_to_publicgarden", "Hynes (Mass Ave & Boylston)", "Public Garden (Arlington & Boylston)", "2026-12-02", 90),
    ("mar_hynes_to_publicgarden", "Hynes (Mass Ave & Boylston)", "Public Garden (Arlington & Boylston)", "2026-03-20", 100),
    ("jun_backbaystn_to_esplanade", "Back Bay Station", "Esplanade (Beacon & Berkeley)", "2026-06-21", 110),
    ("sep_charlesgate_to_copley", "Kenmore edge (Comm Ave & Charlesgate)", "Copley Square", "2026-09-21", 100),
]


def main():
    render_cases(CASES, PLACES, "m4_route_", "m4_routes.txt")


def render_cases(cases, places, prefix, txtname, weights=(0.0, 0.5, 1.0)):
    PLACES = places
    client = TestClient(app)
    st = state()
    model = st["model"]
    lines = []
    for key, a, b, date, before in cases:
        ss = pd.Timestamp(client.get(f"/api/meta?date={date}").json()["sunset"])
        dep = (pd.Timestamp(f"{date} {ss:%H:%M}") - pd.Timedelta(minutes=before)).strftime("%H:%M")
        res = {}
        for w in weights:
            res[w] = client.post("/route", json={"start": PLACES[a], "end": PLACES[b], "date": date,
                                                 "depart_time": dep, "sun_weight": w}).json()
        R, S = res[1.0]["route"], res[1.0]["shortest"]
        txt = (f"{key}: {a} -> {b}, {date} depart {dep} (sunset {res[1.0]['sunset']})\n"
               + "".join(f"   w={w:.2f}: {r['route']['distance_m']:7.0f} m, {r['route']['time_min']:5.1f} min, "
                         f"{r['route']['sun_pct']:5.1f}% sun\n" for w, r in res.items())
               + f"   shortest: {S['distance_m']:.0f} m, {S['sun_pct']:.1f}% sun\n")
        print(txt); lines.append(txt)

        # ---- picture
        pts = np.array([p for s in R["segments"] + S["segments"] for p in s["c"]])
        x, y = to_xy(pts[:, 1], pts[:, 0])
        pad = 120 if max(x) - min(x) < 2500 else 200
        x0, x1, y0, y1 = min(x) - pad, max(x) + pad, min(y) - pad, max(y) + pad
        res_m = 2.0
        X, Y = np.meshgrid(np.arange(x0, x1, res_m), np.arange(y1, y0, -res_m))
        when = pd.Timestamp(f"{date} {dep}").tz_localize(TZ) + pd.Timedelta(minutes=R["time_min"] / 2)
        lit, az, alt = model.sun_at(X.ravel(), Y.ravel(), when)
        h = (model.dsm.sample(X.ravel(), Y.ravel()) - model.dtm.sample(X.ravel(), Y.ravel())).reshape(X.shape)
        fig, ax = plt.subplots(figsize=(12, 12 * (y1 - y0) / (x1 - x0) + 1.2))
        ax.imshow(lit.reshape(X.shape), cmap=LinearSegmentedColormap.from_list("s", ["#cfd3dc", "#fff3c4"]),
                  extent=(x0, x1, y0, y1), vmin=0, vmax=1)
        ax.imshow(np.ma.masked_less(h, 2.5), cmap="Greys", vmin=-30, vmax=60, alpha=0.75, extent=(x0, x1, y0, y1))

        def xy(seg):
            c = np.array(seg["c"]); return to_xy(c[:, 1], c[:, 0])
        for s in S["segments"]:
            ax.plot(*xy(s), color="#2563eb", lw=9, alpha=0.25, solid_capstyle="round")
        for s in R["segments"]:
            ax.plot(*xy(s), color="#1f2430", lw=6.5, solid_capstyle="round")
        for s in R["segments"]:
            ax.plot(*xy(s), color="#f5b300" if s["sun"] >= 0.5 else "#8a8f99", lw=4, solid_capstyle="round")
        for name, col, lab in ((a, "#16a34a", "A"), (b, "#dc2626", "B")):
            px, py = to_xy(PLACES[name][1], PLACES[name][0])
            ax.scatter([px], [py], s=260, c=col, edgecolors="white", linewidths=2, zorder=5)
            ax.text(px, py, lab, color="white", ha="center", va="center", weight="bold", zorder=6)
        ax.set_xlim(x0, x1); ax.set_ylim(y0, y1); ax.set_aspect("equal"); ax.set_xticks([]); ax.set_yticks([])
        ax.set_title(f"{a} → {b}\n{date}, depart {dep} (sunset {res[1.0]['sunset']}), sun az {az:.0f}° alt {alt:.1f}° at mid-walk\n"
                     f"sunny route (w=1, gold=sun/grey=shade): {R['distance_m']:.0f} m, {R['sun_pct']:.0f}% sun   |   "
                     f"shortest (blue): {S['distance_m']:.0f} m, {S['sun_pct']:.0f}% sun", fontsize=11)
        plt.tight_layout()
        plt.savefig(OUT / f"{prefix}{key}.png", dpi=90 if max(x) - min(x) < 2500 else 70)
        plt.close(fig)
    (OUT / txtname).write_text("\n".join(lines))


if __name__ == "__main__":
    main()
