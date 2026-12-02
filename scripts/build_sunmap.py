"""M2: build the segment network (once) and the sun map for one or more dates.

usage: python -m scripts.build_sunmap [YYYY-MM-DD ...] [--rebuild-network]
       python -m scripts.build_sunmap --monthly 2026     (21st of every month)
"""
import datetime as dt
import sys
import time

from sunwalk import network, sunmap
from sunwalk.model import ShadeModel


def main(argv):
    model = ShadeModel()
    if "--rebuild-network" in argv or not network.NETWORK_PATH.exists():
        t0 = time.time()
        net = network.build(model)
        net.save()
        print(f"network built in {time.time() - t0:.1f}s")
    net = network.Network.load()
    dates = [a for a in argv if not a.startswith("--")]
    if "--monthly" in argv:
        year = int(dates.pop(0)) if dates else dt.date.today().year
        dates += [dt.date(year, m, 21).isoformat() for m in range(1, 13)]
    if not dates:
        dates = [dt.date.today().isoformat()]
    for d in dates:
        sunmap.build(model, net, d)


if __name__ == "__main__":
    main(sys.argv[1:])
