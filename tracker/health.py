"""Apple Health (Apple Watch) hiking workouts: import and turn into hiking days.

Source: "data sources/apple_health/" as written by scripts/extract_health.py
(workouts.json + routes/*.gpx). Each workout is summarized once and cached in
data/health.json; a workout with a GPS route is measured with the same GPX
pipeline as FarOut tracks (moving time, climb, mile markers), so the numbers
are comparable.

Days come in two kinds:
  * route days: at least one workout with a GPS route. Matched to sections by
    mile markers, exactly like FarOut days.
  * summary days: Hiking workouts with no route (Apple kept no GPS for 2021-22
    workouts). They carry the watch's distance, duration and elevation gain and
    match a section by date only. With no GPS there's no moving time, so they
    never count toward pace.

FarOut stays the main source: a date with any FarOut track ignores the watch.
Heart rate and energy stay in the private cache; nothing here is published
unless config.PUBLISH_WATCH_DAYS is on (and then only distance, time, climb).
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from . import model
from .importers import gpx

HEALTH_DIR = model.ROOT / "data sources" / "apple_health"
WORKOUTS = HEALTH_DIR / "workouts.json"
CACHE = model.DATA_DIR / "health.json"

HIKING = "HKWorkoutActivityTypeHiking"
WALKING = "HKWorkoutActivityTypeWalking"
KINDS = {HIKING: "hiking", WALKING: "walking"}
MIN_SUMMARY_MI = 2.0   # shorter route-less outings aren't hiking days


# ------------------------------------------------------------------ import

def load_cache() -> dict:
    if CACHE.exists():
        return json.loads(CACHE.read_text())
    return {"workouts": {}}


def save_cache(cache: dict) -> None:
    model.DATA_DIR.mkdir(exist_ok=True)
    tmp = CACHE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cache, indent=1) + "\n")
    tmp.replace(CACHE)


def _ts(s: str | None) -> str | None:
    """'2023-10-05 06:33:10 -0400' -> ISO 8601."""
    if not s:
        return None
    return datetime.strptime(s, "%Y-%m-%d %H:%M:%S %z").isoformat()


def _stat(w: dict, suffix: str, field: str = "sum") -> float | None:
    for s in w.get("WorkoutStatistics", []):
        if s.get("type", "").endswith(suffix) and s.get(field) is not None:
            return float(s[field])
    return None


def _stat_unit(w: dict, suffix: str) -> str | None:
    for s in w.get("WorkoutStatistics", []):
        if s.get("type", "").endswith(suffix):
            return s.get("unit")
    return None


def _meta(w: dict, key: str) -> str | None:
    for m in w.get("MetadataEntry", []):
        if m.get("key") == key:
            return m.get("value")
    return None


def _length_ft(v: str | None) -> int | None:
    """'72738 cm' / '238 m' / '780 ft' -> feet."""
    if not v:
        return None
    num, _, unit = v.partition(" ")
    per_ft = {"cm": 30.48, "m": 0.3048, "ft": 1.0}.get(unit.strip())
    return round(float(num) / per_ft) if per_ft else None


def summarize(w: dict) -> dict:
    dist = _stat(w, "DistanceWalkingRunning")
    if dist is not None and _stat_unit(w, "DistanceWalkingRunning") == "km":
        dist /= 1.609344
    route = None
    for r in w.get("WorkoutRoute", []):
        for ref in r.get("FileReference", []):
            route = ref.get("file") or route
    return {
        "key": f"{w.get('startDate')}|{w.get('workoutActivityType')}",
        "kind": KINDS.get(w.get("workoutActivityType"), "other"),
        "date": (w.get("startDate") or "")[:10],
        "start_time": _ts(w.get("startDate")),
        "end_time": _ts(w.get("endDate")),
        "duration_s": round(float(w.get("duration") or 0) * (60 if w.get("durationUnit") == "min" else 1)),
        "distance_mi": round(dist, 2) if dist is not None else None,
        "climb_ft": _length_ft(_meta(w, "HKElevationAscended")),
        "route": route,
        # private: kept for the admin tool, never published
        "avg_hr": _stat(w, "HeartRate", "average"),
        "max_hr": _stat(w, "HeartRate", "maximum"),
        "active_kcal": _stat(w, "ActiveEnergyBurned"),
    }


def scan(folder: Path = HEALTH_DIR) -> dict:
    """Summarize workouts and measure new routes. Returns a report."""
    src = folder / "workouts.json"
    if not src.exists():
        return {"workouts": 0, "added": [], "removed": [], "errors": [f"not found: {src}"]}
    cache = load_cache()
    old = cache["workouts"]
    new, added, errors = {}, [], []
    trail = None
    for w in json.loads(src.read_text()):
        if w.get("workoutActivityType") not in KINDS:
            continue
        s = summarize(w)
        prev = old.get(s["key"])
        if s["route"]:
            p = folder / s["route"]
            if p.exists():
                h = gpx.file_hash(p)
                if prev and prev.get("track", {}).get("hash") == h and prev["track"].get("version") == gpx.VERSION:
                    s["track"] = prev["track"]
                else:
                    if trail is None:
                        from .geo import TrailIndex
                        trail = TrailIndex()
                    try:
                        s["track"] = gpx.measure(p, trail)
                    except Exception as e:  # one bad route shouldn't stop the rest
                        errors.append(f"{p.name}: {e}")
        if not prev:
            added.append(s["key"])
        new[s["key"]] = s
    removed = [k for k in old if k not in new]
    cache["workouts"] = new
    save_cache(cache)
    return {"workouts": len(new), "added": added, "removed": removed, "errors": errors}


# --------------------------------------------------------------- analysis

def days(skip_dates: set[str] | frozenset = frozenset()) -> list[dict]:
    """Watch workouts grouped by date, in the same shape as farout.days().

    Dates in `skip_dates` (those with FarOut tracks) are left out.
    """
    by_date: dict[str, list[dict]] = {}
    for w in load_cache()["workouts"].values():
        if w["date"] and w["date"] not in skip_dates:
            by_date.setdefault(w["date"], []).append(w)
    out = []
    for d, ws in sorted(by_date.items()):
        ws.sort(key=lambda w: w.get("start_time") or "")
        tracks = [w["track"] for w in ws if w.get("track")]
        on = [t for t in tracks if t.get("on_trail")]
        if on:
            # Route day: measured like FarOut. Count every measured workout of
            # the day (a hike split in two, plus any walk on the trail).
            day = {
                "date": d, "source": "watch",
                "files": [w["route"] for w in ws if w.get("track")],
                "distance_mi": round(sum(t["distance_mi"] for t in tracks), 2),
                "moving_s": sum(t["moving_s"] for t in tracks),
                "elapsed_s": sum(t["elapsed_s"] for t in tracks),
                "climb_ft": sum(t["climb_ft"] for t in tracks),
                "descent_ft": sum(t["descent_ft"] for t in tracks),
                "on_trail": True,
                "mm_min": min(t["mm_min"] for t in on),
                "mm_max": max(t["mm_max"] for t in on),
                "mm_first": on[0]["mm_first"],
                "mm_last": on[-1]["mm_last"],
            }
            dirs = [t["direction"] for t in on if t.get("direction")]
            day["direction"] = max(set(dirs), key=dirs.count) if dirs else None
            out.append(day)
            continue
        if tracks:
            continue  # routes, but none on the A.T.: a hike somewhere else
        hikes = [w for w in ws if w["kind"] == "hiking" and (w.get("distance_mi") or 0) > 0]
        dist = sum(w["distance_mi"] for w in hikes)
        if dist < MIN_SUMMARY_MI:
            continue
        climbs = [w["climb_ft"] for w in hikes if w.get("climb_ft") is not None]
        out.append({
            "date": d, "source": "watch", "date_only": True,
            "files": [],
            "distance_mi": round(dist, 2),
            "moving_s": None,                       # no GPS: unknown, so no pace
            "elapsed_s": sum(w["duration_s"] for w in hikes),
            "climb_ft": sum(climbs) if climbs else None,
            "descent_ft": None,
            "on_trail": False,
        })
    return out
