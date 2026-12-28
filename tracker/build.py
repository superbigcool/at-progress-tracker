"""Turn the master data into the public site's data files.

Privacy rule (Tim, 2026-12-27): dates and per-section / per-day figures may be
published, and (Tim, later that day) the YouTube video link of each of his
sections, and his Instagram album links and thumbnails. Still never published: Cam's rows, notes, raw GPS tracks or track
coordinates, and health data such as heart rate.
"""
from __future__ import annotations

import json
import re
from datetime import date

from . import model
from .config import TRAIL_LENGTH

PUBLIC_STATS = model.ROOT / "site" / "data" / "stats.json"


def included_sections() -> list[dict]:
    return [model.effective(s) for s in model.load() if model.is_included(s)]


def _days(rec: dict) -> int:
    start = date.fromisoformat(rec["start_date"])
    end = date.fromisoformat(rec["end_date"] or rec["start_date"])
    return (end - start).days + 1


def merge_ranges(recs: list[dict]) -> list[list[float]]:
    spans = sorted((min(r["mm_south"], r["mm_north"]), max(r["mm_south"], r["mm_north"]))
                   for r in recs)
    merged: list[list[float]] = []
    for lo, hi in spans:
        if merged and lo <= merged[-1][1] + 0.05:  # touching or overlapping
            merged[-1][1] = max(merged[-1][1], hi)
        else:
            merged.append([lo, hi])
    return [[round(a, 1), round(b, 1)] for a, b in merged]


STATE_RUNS = model.ROOT / "site" / "data" / "state_runs.json"
STATE_NAMES = {
    "GA": "Georgia", "NC": "North Carolina", "TN": "Tennessee", "VA": "Virginia",
    "WV": "West Virginia", "MD": "Maryland", "PA": "Pennsylvania", "NJ": "New Jersey",
    "NY": "New York", "CT": "Connecticut", "MA": "Massachusetts", "VT": "Vermont",
    "NH": "New Hampshire", "ME": "Maine",
}


def _overlap(a0, a1, ranges) -> float:
    return sum(max(0.0, min(a1, hi) - max(a0, lo)) for lo, hi in ranges)


def state_progress(ranges: list[list[float]]) -> list[dict]:
    """Miles done/left per state. Stretches along a state line count for both."""
    if not STATE_RUNS.exists():
        return []
    runs = json.loads(STATE_RUNS.read_text())
    out = []
    for abbr, name in STATE_NAMES.items():
        mine = [r for r in runs if abbr in r["state"].split("/")]
        total = sum(r["to"] - r["from"] for r in mine)
        shared = sum(r["to"] - r["from"] for r in mine if "/" in r["state"])
        done = sum(_overlap(r["from"], r["to"], ranges) for r in mine)
        out.append({"state": abbr, "name": name, "miles": round(total, 1),
                    "done": round(done, 1), "left": round(total - done, 1),
                    "percent": round(100 * done / total, 1) if total else 0,
                    "shared_border_miles": round(shared, 1)})
    return out


def compute_stats(recs: list[dict]) -> dict:
    total = sum(r["miles"] for r in recs)
    days = sum(_days(r) for r in recs)
    ranges = merge_ranges(recs)
    covered = sum(hi - lo for lo, hi in ranges)

    by_dir = {"N": 0.0, "S": 0.0, "other": 0.0}
    for r in recs:
        d = (r.get("direction") or "").upper()
        by_dir[d if d in ("N", "S") else "other"] += r["miles"]

    r1 = lambda x: round(x, 1)
    return {
        "trail_length": TRAIL_LENGTH,
        "miles_hiked": r1(total),
        "trail_miles_covered": r1(covered),
        "miles_remaining": r1(TRAIL_LENGTH - covered),
        "percent_complete": round(100 * covered / TRAIL_LENGTH, 1),
        "sections": len(recs),
        "trail_days": days,
        "avg_miles_per_day": r1(total / days) if days else 0,
        "avg_section_miles": r1(total / len(recs)) if recs else 0,
        "longest_section_miles": r1(max((r["miles"] for r in recs), default=0)),
        "states": state_progress(ranges),
        "miles_by_direction": {k: r1(v) for k, v in by_dir.items() if v},
        "completed_ranges": ranges,
    }


PUBLIC_SECTIONS = model.ROOT / "site" / "data" / "sections.json"
PUBLIC_SHELTERS = model.ROOT / "site" / "data" / "shelters.json"


def _pace(mi: float, secs: float):
    return round(mi / (secs / 3600), 2) if secs else None


_YT = re.compile(r"^https?://(?:www\.|m\.)?(?:youtu\.be/|youtube\.com/(?:watch\?(?:.*&)?v=|shorts/|live/))([A-Za-z0-9_-]{11})(?:[?&#/].*)?$")


def youtube_link(url: str | None) -> str | None:
    """A clean https://youtu.be/<id> link, or None for anything not YouTube.

    Drops tracking parameters such as ?si=.
    """
    m = _YT.match((url or "").strip())
    return f"https://youtu.be/{m.group(1)}" if m else None


DAY_RADIUS_MI = 1.0   # name a GPS day end only by a place this close
END_MATCH_MI = 4.0    # a tracked day this close to a section end stands in for it


def public_sections(sections: list[dict]) -> list[dict]:
    """One record per section that counts for Tim, with its hiking days.

    Publishes dates, mile markers, trailhead names and FarOut measures (plus
    Apple Watch distance/time/climb when config.PUBLISH_WATCH_DAYS is on).
    Publishes each section's YouTube video link (cleaned) and Instagram album
    link with its first-photo thumbnail. Leaves out notes, raw
    GPS tracks, coordinates, heart rate and energy.
    """
    from . import farout, instagram, reference
    from .config import PUBLISH_WATCH_DAYS
    th = reference.Trailheads()
    fo = farout.match(sections)
    days_by_section: dict[str, list[dict]] = {}
    for d in fo["days"]:
        if d.get("source") == "watch" and not PUBLISH_WATCH_DAYS:
            continue
        if d.get("section_id"):
            days_by_section.setdefault(d["section_id"], []).append(d)

    out = []
    for s in sections:
        if not model.is_included(s):
            continue
        r = model.effective(s)
        south, north = r["mm_south"], r["mm_north"]
        sobo = (r.get("direction") or "").upper() == "S"
        start_mi, end_mi = (north, south) if sobo else (south, north)

        rows = []
        tracked = sorted(days_by_section.get(s["id"], []), key=lambda d: d["date"])
        for d in tracked:
            if d.get("date_only"):   # watch summary: no GPS, so no mile markers or pace
                rows.append({
                    "date": d["date"], "source": "watch",
                    "start_mile": None, "end_mile": None,
                    "start_trailhead": None, "end_trailhead": None,
                    "miles": round(d["distance_mi"], 1), "tracked_mi": round(d["distance_mi"], 1),
                    "moving_s": None, "pace_mph": None, "climb_ft": d["climb_ft"],
                })
                continue
            first, last = d.get("mm_first", d["mm_min"]), d.get("mm_last", d["mm_max"])
            rows.append({
                "date": d["date"], "source": d.get("source", "farout"),
                "start_mile": first, "end_mile": last,
                "start_trailhead": th.near(first, DAY_RADIUS_MI), "end_trailhead": th.near(last, DAY_RADIUS_MI),
                "miles": round(abs(last - first) or (d["mm_max"] - d["mm_min"]), 1),
                "tracked_mi": round(d["distance_mi"], 1),
                "moving_s": d["moving_s"],
                "pace_mph": _pace(d["distance_mi"], d["moving_s"]),
                "climb_ft": d["climb_ft"],
            })
        # Zero days: dates between tracked days with no track of their own.
        if len(tracked) > 1:
            have = {d["date"] for d in tracked}
            day = date.fromisoformat(tracked[0]["date"])
            last_day = date.fromisoformat(tracked[-1]["date"])
            while day < last_day:
                if day.isoformat() not in have:
                    rows.append({"date": day.isoformat(), "zero_day": True})
                day = day.fromordinal(day.toordinal() + 1)
            rows.sort(key=lambda x: x["date"])

        tracked_mi = sum(d["distance_mi"] for d in tracked)
        timed = [d for d in tracked if d.get("moving_s")]
        moving = sum(d["moving_s"] for d in timed)
        climbs = [d["climb_ft"] for d in tracked if d.get("climb_ft") is not None]
        # Calendar days minus zero days; days at either end without a track
        # were most likely hiked but not recorded.
        hiking_days = max(_days(r), len(tracked)) - sum(1 for x in rows if x.get("zero_day"))
        # Section ends: the first tracked day's start and the last one's end are
        # GPS-accurate, so use their names when those days reach the section's
        # ends (the spreadsheet's markers can drift a few miles from the track).
        hiked = [x for x in rows if not x.get("zero_day") and x.get("start_mile") is not None]
        start_name = end_name = None
        if hiked and abs(hiked[0]["start_mile"] - start_mi) <= END_MATCH_MI:
            start_name = hiked[0]["start_trailhead"]
        if hiked and abs(hiked[-1]["end_mile"] - end_mi) <= END_MATCH_MI:
            end_name = hiked[-1]["end_trailhead"]
        out.append({
            "id": s["id"],
            "start_date": r["start_date"], "end_date": r["end_date"] or r["start_date"],
            "states": r.get("states"),
            "direction": r.get("direction"),
            "start_mile": start_mi, "end_mile": end_mi,
            "start_trailhead": start_name or th.near(start_mi),
            "end_trailhead": end_name or th.near(end_mi),
            "miles": r["miles"],
            "video": youtube_link(r.get("video")),
            "instagram": r.get("instagram"),
            "photo": instagram.public_photo(r.get("instagram")),
            "calendar_days": _days(r),
            "hiking_days": hiking_days,
            "miles_per_day": round(r["miles"] / hiking_days, 1),
            "tracked_days": len(tracked),
            "tracked_mi": round(tracked_mi, 1) if tracked else None,
            "moving_s": moving or None,
            "pace_mph": _pace(sum(d["distance_mi"] for d in timed), moving),
            "climb_ft": sum(climbs) if climbs else None,
            "days": rows,
        })
    out.sort(key=lambda x: x["start_date"], reverse=True)
    return out


def build() -> dict:
    from . import farout, reference
    reference.ensure()
    sections = model.load()
    # Trips recorded only in FarOut / Apple Watch count as sections too.
    if any(farout.sync_sections(sections).values()):
        model.save(sections)
    stats = compute_stats(included_sections())
    stats["tracked"] = farout.public_stats(sections)  # GPS-track aggregates
    PUBLIC_STATS.parent.mkdir(parents=True, exist_ok=True)
    PUBLIC_STATS.write_text(json.dumps(stats, indent=2) + "\n")
    PUBLIC_SECTIONS.write_text(json.dumps(public_sections(sections), indent=1) + "\n")
    # Shelter names and mile markers (public NPS data) for the profile and map.
    shelters = [[t["mile"], t["name"]] for t in reference.Trailheads().items if t.get("kind") == "shelter"]
    PUBLIC_SHELTERS.write_text(json.dumps(shelters, separators=(",", ":")) + "\n")
    return stats
