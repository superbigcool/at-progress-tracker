"""Read FarOut GPX tracks (one per hiking day) and measure them.

FarOut exports standard GPX 1.1: <trk><trkseg><trkpt lat lon><ele m><time UTC>.
For each file we work out the local date, distance, moving time, climb, and
(via the trail line) which mile markers the track covered.
"""
from __future__ import annotations

import hashlib
import math
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

LOCAL_TZ = ZoneInfo("America/New_York")  # the whole A.T. is on Eastern time

MOVING_MPH = 0.75        # slower than this between fixes counts as stopped
MAX_GAP_S = 10 * 60      # a longer gap between fixes is a pause, not moving
VEHICLE_MPH = 5.0        # sustained (median) speed above this = riding in a car
JUMP_MPH = 10.0          # a single hop faster than this = GPS glitch
ELEV_HYSTERESIS_M = 5.0  # ignore elevation wiggles smaller than this
ELEV_BIN_MI = 0.1        # elevation is profiled once per this much walked distance
ELEV_MEDIAN = 5          # median-filter window for smoothing
ELEV_OUTLIER_WIN = 15    # window for spotting elevation outliers...
ELEV_OUTLIER_M = 40.0    # ...a reading this far from its neighbours' median is dropped
NEAR_TRAIL_MI = 1.0      # only walking within this of the A.T. counts (drops town errands, airports)
ON_TRAIL_MI = 0.15       # a fix this close to the A.T. line counts as on the trail
SNAP_EVERY_MI = 0.1      # snap a fix to the trail about this often

EARTH_MI = 3958.8
VERSION = 4  # bump when measuring changes, so cached tracks are re-measured


def _hav(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    h = (math.sin((p2 - p1) / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
    return 2 * EARTH_MI * math.asin(math.sqrt(min(1.0, h)))


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def read_points(path: Path) -> list[tuple[float, float, float | None, datetime | None]]:
    """(lat, lon, elevation_m, time_utc) for every track point, in file order."""
    root = ET.parse(path).getroot()
    pts = []
    for el in root.iter():
        if el.tag.rsplit("}", 1)[-1] != "trkpt":
            continue
        lat, lon = float(el.get("lat")), float(el.get("lon"))
        ele = t = None
        for child in el:
            tag = child.tag.rsplit("}", 1)[-1]
            if tag == "ele" and child.text:
                ele = float(child.text)
            elif tag == "time" and child.text:
                t = datetime.fromisoformat(child.text.strip().replace("Z", "+00:00"))
        pts.append((lat, lon, ele, t))
    return pts


def _climb(eles: list[float]) -> tuple[float, float]:
    """Total ascent and descent (m) with a hysteresis band to drop GPS noise."""
    up = down = 0.0
    if not eles:
        return up, down
    ref = eles[0]
    for e in eles[1:]:
        if e - ref >= ELEV_HYSTERESIS_M:
            up += e - ref
            ref = e
        elif ref - e >= ELEV_HYSTERESIS_M:
            down += ref - e
            ref = e
    return up, down


def _median(xs):
    s = sorted(xs)
    return s[len(s) // 2]


def foot_segments(pts) -> list[bool]:
    """For each hop pts[i] -> pts[i+1]: True if it was walked.

    Drops hops ridden in a vehicle (median speed over neighbouring hops above
    VEHICLE_MPH, e.g. the drive home with the recorder still on) and single
    GPS jumps (one hop above JUMP_MPH).
    """
    speeds = []
    for a, b in zip(pts, pts[1:]):
        d = _hav(a[0], a[1], b[0], b[1])
        dt = (b[3] - a[3]).total_seconds() if a[3] and b[3] else 0
        speeds.append(d / (dt / 3600) if dt > 0 else (0.0 if d < 0.01 else float("inf")))
    ok = []
    for i, v in enumerate(speeds):
        window = speeds[max(0, i - 2): i + 3]
        ok.append(v <= JUMP_MPH and _median(window) <= VEHICLE_MPH)
    return ok


def near_trail(pts, trail) -> list[bool]:
    """Per point: within NEAR_TRAIL_MI of the A.T. (cached on a ~100 m grid)."""
    cache: dict[tuple[int, int], bool] = {}
    out = []
    for lat, lon, _, _ in pts:
        key = (round(lat * 1000), round(lon * 1000))
        if key not in cache:
            hit = trail.snap(lon, lat, max_rings=2)
            cache[key] = bool(hit and hit[1] <= NEAR_TRAIL_MI)
        out.append(cache[key])
    return out


def clean_elevations(eles: list[float]) -> list[float]:
    """Drop readings far from their neighbours' median, then median-smooth."""
    w = ELEV_OUTLIER_WIN // 2
    kept = [e for i, e in enumerate(eles)
            if abs(e - _median(eles[max(0, i - w): i + w + 1])) <= ELEV_OUTLIER_M]
    h = ELEV_MEDIAN // 2
    return [_median(kept[max(0, i - h): i + h + 1]) for i in range(len(kept))]


def elevation_profile(pts, walked) -> list[float]:
    """Elevation every ELEV_BIN_MI of walked distance: outliers dropped, then the
    median of each bin, then a 3-bin median. Robust to phones that record GPS
    altitude with sustained noise of a few hundred metres."""
    along = 0.0
    seq = []  # (walked_distance, elevation)
    for (a, b), ok in zip(zip(pts, pts[1:]), walked):
        if not ok:
            continue
        along += _hav(a[0], a[1], b[0], b[1])
        if b[2] is not None:
            seq.append((along, b[2]))
    if not seq:
        return []
    cleaned = clean_elevations([e for _, e in seq])
    if len(cleaned) != len(seq):  # outliers removed: re-pair by position
        w = ELEV_OUTLIER_WIN // 2
        es = [e for _, e in seq]
        seq = [(d, e) for i, (d, e) in enumerate(seq)
               if abs(e - _median(es[max(0, i - w): i + w + 1])) <= ELEV_OUTLIER_M]
    bins: dict[int, list[float]] = {}
    for d, e in seq:
        bins.setdefault(int(d / ELEV_BIN_MI), []).append(e)
    prof = [_median(v) for _, v in sorted(bins.items())]
    return [_median(prof[max(0, i - 1): i + 2]) for i in range(len(prof))]


def measure(path: Path, trail=None) -> dict:
    """Measure one GPX file. `trail` is a geo.TrailIndex for mile markers."""
    pts = read_points(path)
    if len(pts) < 2:
        raise ValueError(f"{path.name}: fewer than two track points")
    timed = [p for p in pts if p[3] is not None]
    walked = foot_segments(pts)
    if trail is not None:  # also drop hops away from the trail
        near = near_trail(pts, trail)
        walked = [w and near[i] and near[i + 1] for i, w in enumerate(walked)]

    dist = moving = dropped = 0.0
    for (a, b), ok in zip(zip(pts, pts[1:]), walked):
        d = _hav(a[0], a[1], b[0], b[1])
        if not ok:
            dropped += d
            continue
        dist += d
        if a[3] and b[3]:
            dt = (b[3] - a[3]).total_seconds()
            if 0 < dt <= MAX_GAP_S and d / (dt / 3600) >= MOVING_MPH:
                moving += dt

    up, down = _climb(elevation_profile(pts, walked))
    start = timed[0][3].astimezone(LOCAL_TZ) if timed else None
    end = timed[-1][3].astimezone(LOCAL_TZ) if timed else None

    rec = {
        "file": path.name,
        "hash": file_hash(path),
        "version": VERSION,
        "date": start.date().isoformat() if start else None,
        "start_time": start.isoformat(timespec="minutes") if start else None,
        "end_time": end.isoformat(timespec="minutes") if end else None,
        "points": len(pts),
        "distance_mi": round(dist, 2),
        "dropped_mi": round(dropped, 2),  # driving / GPS jumps left out
        "moving_s": round(moving),
        "elapsed_s": round((timed[-1][3] - timed[0][3]).total_seconds()) if len(timed) > 1 else 0,
        "climb_ft": round(up * 3.28084),
        "descent_ft": round(down * 3.28084),
        "start": [round(pts[0][0], 5), round(pts[0][1], 5)],
        "end": [round(pts[-1][0], 5), round(pts[-1][1], 5)],
    }
    if trail is not None:
        rec.update(_on_trail(pts, walked, trail))
    return rec


def _on_trail(pts, walked, trail) -> dict:
    """Which mile markers the track covered, and its direction of travel.
    Only points reached on foot are snapped (a car on Skyline Drive runs
    right beside the trail)."""
    samples = []  # (track_mile, trail_mile) for fixes on the trail
    snapped = off = 0
    along = 0.0
    next_at = 0.0
    prev = None
    for i, p in enumerate(pts):
        if prev is not None:
            along += _hav(prev[0], prev[1], p[0], p[1])
        prev = p
        if i > 0 and not walked[i - 1]:
            continue
        if along < next_at:
            continue
        next_at = along + SNAP_EVERY_MI
        snapped += 1
        hit = trail.snap(p[1], p[0])
        if hit and hit[1] <= ON_TRAIL_MI:
            samples.append((along, hit[0]))
        else:
            off += 1
    if not samples:
        return {"on_trail": False, "on_trail_share": 0.0}
    miles = [m for _, m in samples]
    first, last = samples[0][1], samples[-1][1]
    return {
        "on_trail": True,
        "on_trail_share": round(1 - off / snapped, 2) if snapped else 0.0,
        "mm_min": round(min(miles), 1),
        "mm_max": round(max(miles), 1),
        "mm_first": round(first, 1),
        "mm_last": round(last, 1),
        "direction": "N" if last > first + 0.5 else "S" if last < first - 0.5 else None,
    }
