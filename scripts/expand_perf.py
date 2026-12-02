"""Server-side timings and memory at the expanded scale -> out/expand_perf.txt (FastAPI TestClient)."""
import gzip
import json
import resource
import time

import numpy as np

from sunwalk.config import OUT


def main():
    out = []
    P = lambda s: (print(s), out.append(s))
    t = time.perf_counter()
    from fastapi.testclient import TestClient
    from sunwalk.app import app, state
    c = TestClient(app)
    state()
    P(f"server cold start (rasters + network + router): {time.perf_counter() - t:.1f} s")

    def timed(label, fn, n=1):
        ts = []
        for _ in range(n):
            t = time.perf_counter(); r = fn(); ts.append(time.perf_counter() - t)
        P(f"{label}: first {ts[0] * 1000:.0f} ms" + (f", then median {np.median(ts[1:]) * 1000:.0f} ms" if n > 1 else ""))
        return r

    r = timed("GET /api/segments", lambda: c.get("/api/segments"), 2)
    P(f"   payload {len(r.content) / 1e6:.1f} MB JSON, {len(gzip.compress(r.content)) / 1e6:.1f} MB gzipped")
    timed("GET /api/sun (precomputed date, in window)", lambda: c.get("/api/sun?date=2026-03-20&time=17:56"), 4)
    timed("GET /api/sun (outside the stored window: 2 on-demand slices)", lambda: c.get("/api/sun?date=2026-03-20&time=15:03"), 1)
    timed("GET /api/sun (new date: builds the whole sun map)", lambda: c.get("/api/sun?date=2026-04-02&time=18:00"), 1)
    timed("GET /api/overlay.png (whole area, 1400 px)", lambda: c.get("/api/overlay.png?date=2026-03-20&time=17:56"), 1)
    timed("GET /api/overlay.png (a ~1 km view)",
          lambda: c.get("/api/overlay.png?date=2026-03-20&time=17:56&s=42.345&w=-71.110&n=42.353&e=-71.098"), 1)
    for label, a, b in (("1.9 km BU -> Coolidge Corner", (42.3503, -71.1054), (42.3420, -71.1212)),
                        ("4.8 km Allston -> Copley", (42.3529, -71.1318), (42.3499, -71.0770))):
        for dep, note in (("17:26", "in window"), ("15:30", "outside window, first use")):
            body = {"start": a, "end": b, "date": "2026-03-20", "depart_time": dep, "sun_weight": 0.5}
            timed(f"POST /route {label}, depart {dep} ({note})", lambda: c.post("/route", json=body), 4)
    P(f"peak RSS of this process: {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6:.0f} MB")
    (OUT / "expand_perf.txt").write_text("\n".join(out) + "\n")


if __name__ == "__main__":
    main()
