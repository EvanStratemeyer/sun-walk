"""Download USGS 3DEP LiDAR tiles (MA_CentralEastern_2021_B21) covering Back Bay into data/lidar/."""
import os, sys, time, requests

BASE = "https://rockyweb.usgs.gov/vdelivery/Datasets/Staged/Elevation/LPC/Projects/MA_CentralEastern_2021_B21/MA_CentralEastern_1_2021/LAZ/"
TILES = ["19TCG327689", "19TCG327690", "19TCG328689", "19TCG328690"]
OUT = os.path.join(os.path.dirname(__file__), "..", "data", "lidar")


def fetch(name):
    url = f"{BASE}USGS_LPC_MA_CentralEastern_2021_B21_{name}.laz"
    dst = os.path.join(OUT, f"{name}.laz")
    if os.path.exists(dst):
        print("have", dst, flush=True)
        return
    tmp = dst + ".part"
    for attempt in range(12):
        try:
            have = os.path.getsize(tmp) if os.path.exists(tmp) else 0
            hdr = {"Range": f"bytes={have}-"} if have else {}
            with requests.get(url, headers=hdr, stream=True, timeout=120) as r:
                if r.status_code == 429:
                    wait = 20 * (attempt + 1)
                    print(f"429 for {name}, waiting {wait}s", flush=True)
                    time.sleep(wait)
                    continue
                if r.status_code == 416:
                    break
                r.raise_for_status()
                mode = "ab" if r.status_code == 206 else "wb"
                with open(tmp, mode) as f:
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
            break
        except Exception as e:  # network hiccup: resume
            print(f"error {name}: {e}; retrying", flush=True)
            time.sleep(10)
    os.replace(tmp, dst)
    print("done", dst, os.path.getsize(dst), flush=True)


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    for t in TILES:
        fetch(t)
        time.sleep(3)
