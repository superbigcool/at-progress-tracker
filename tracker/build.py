"""Turn the master data into the public site's data file.

Privacy rule: the public output holds only totals, averages, and the
mile-marker ranges finished (for the map). No dates, notes, videos or
per-section health data.
"""
from __future__ import annotations

import json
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


def build() -> dict:
    stats = compute_stats(included_sections())
    PUBLIC_STATS.parent.mkdir(parents=True, exist_ok=True)
    PUBLIC_STATS.write_text(json.dumps(stats, indent=2) + "\n")
    return stats
