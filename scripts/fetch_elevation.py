"""Fetch whole-trail elevation from Open Topo Data (SRTM 30 m, NASA/USGS, public domain).

Samples the calibrated trail line every 0.25 mile marker (~8,800 points) and
asks the free public API at https://www.opentopodata.org in batches of 100,
one request per second (its published limits: 100 locations/request,
1 request/second, 1,000 requests/day). Takes about 2 minutes.

Writes "data sources/reference/elevation_srtm30m.json":
    {"source": ..., "step_mi": 0.25, "points": [[mile, elevation_m], ...]}

Run from the project root:  python3 scripts/fetch_elevation.py
Re-running resumes where it left off.
"""
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tracker import geo  # noqa: E402
from tracker.config import TRAIL_LENGTH  # noqa: E402

OUT = ROOT / "data sources" / "reference" / "elevation_srtm30m.json"
API = "https://api.opentopodata.org/v1/srtm30m"
STEP = 0.25
BATCH = 100


def main():
    miles = [round(i * STEP, 2) for i in range(int(TRAIL_LENGTH / STEP) + 1)] + [TRAIL_LENGTH]
    coords = geo.locate_many(miles)  # (lon, lat)

    done = {}
    if OUT.exists():
        done = {p[0]: p[1] for p in json.loads(OUT.read_text())["points"]}
    todo = [(m, c) for m, c in zip(miles, coords) if m not in done]
    print(f"{len(miles)} points, {len(todo)} to fetch in {(len(todo) + BATCH - 1) // BATCH} requests")

    for start in range(0, len(todo), BATCH):
        chunk = todo[start:start + BATCH]
        locs = "|".join(f"{lat:.5f},{lon:.5f}" for _, (lon, lat) in chunk)
        url = f"{API}?{urllib.parse.urlencode({'locations': locs})}"
        req = urllib.request.Request(url, headers={"User-Agent": "at-progress-tracker"})
        for attempt in range(5):
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    data = json.load(r)
                break
            except Exception as e:
                wait = 5 * (attempt + 1)
                print(f"  request failed ({e}); retrying in {wait}s")
                time.sleep(wait)
        else:
            sys.exit("giving up; run again later to resume")
        if data.get("status") != "OK":
            sys.exit(f"API error: {data}")
        for (m, _), res in zip(chunk, data["results"]):
            done[m] = res["elevation"]
        OUT.write_text(json.dumps({"source": "Open Topo Data, SRTM 30 m (NASA/USGS)", "step_mi": STEP,
                                   "points": sorted([m, e] for m, e in done.items())}))
        print(f"  {min(start + BATCH, len(todo))}/{len(todo)}")
        time.sleep(1.1)  # stay under 1 request/second
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
