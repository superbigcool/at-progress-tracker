"""FarOut tracks: import, match to sections, and suggest missing sections.

Apple Watch days (tracker/health.py) join in on dates FarOut doesn't cover.

Tracks live in "data sources/farout data/*.gpx". Each file is measured once
and cached by content hash in data/farout.json, so re-scanning is quick and
renamed or duplicate files aren't counted twice.

Matching works day by day (a day can have several files): a day belongs to
the section whose mile-marker range it overlaps, preferring the section with
the nearest dates. Days that match no section are grouped into suggested new
sections: consecutive dates over touching stretches of trail.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from . import model
from .importers import gpx

FAROUT_DIR = model.ROOT / "data sources" / "farout data"
CACHE = model.DATA_DIR / "farout.json"
STATE_RUNS = model.ROOT / "site" / "data" / "state_runs.json"

MATCH_MAX_DAYS = 30   # a day further than this from a section's dates doesn't match it
MIN_OVERLAP_MI = 0.5
COVER_SLACK_MI = 4.0  # tracks may run this far past a section's mile markers unflagged
MIN_SUGGEST_MI = 2.0  # shorter unmatched outings (shuttle walks, etc.) aren't suggested


# ------------------------------------------------------------------ import

def load_cache() -> dict:
    if CACHE.exists():
        return json.loads(CACHE.read_text())
    return {"tracks": {}}


def save_cache(cache: dict) -> None:
    model.DATA_DIR.mkdir(exist_ok=True)
    tmp = CACHE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cache, indent=1) + "\n")
    tmp.replace(CACHE)


def scan(folder: Path = FAROUT_DIR) -> dict:
    """Measure new GPX files in the folder. Returns a report."""
    cache = load_cache()
    tracks = cache["tracks"]
    files = sorted(p for p in folder.glob("*.gpx") if not p.name.startswith("."))
    seen, added, errors = set(), [], []
    trail = None
    for p in files:
        h = gpx.file_hash(p)
        seen.add(h)
        if h in tracks and tracks[h].get("version") == gpx.VERSION:
            tracks[h]["file"] = p.name  # follow renames
            continue
        if trail is None:
            from .geo import TrailIndex
            trail = TrailIndex()
        try:
            tracks[h] = gpx.measure(p, trail)
            added.append(p.name)
        except Exception as e:  # one bad file shouldn't stop the rest
            errors.append(f"{p.name}: {e}")
    removed = [t["file"] for h, t in tracks.items() if h not in seen]
    for h in [h for h in tracks if h not in seen]:
        del tracks[h]
    save_cache(cache)
    return {"files": len(files), "added": added, "removed": removed, "errors": errors}


# --------------------------------------------------------------- analysis

def days(tracks: dict | None = None) -> list[dict]:
    """Tracks grouped by local date, on-trail days only carry mile markers."""
    tracks = tracks if tracks is not None else load_cache()["tracks"]
    by_date: dict[str, list[dict]] = {}
    for t in tracks.values():
        if t.get("date"):
            by_date.setdefault(t["date"], []).append(t)
    out = []
    for d, ts in sorted(by_date.items()):
        ts.sort(key=lambda t: t.get("start_time") or "")
        on = [t for t in ts if t.get("on_trail")]
        day = {
            "date": d,
            "files": [t["file"] for t in ts],
            "distance_mi": round(sum(t["distance_mi"] for t in ts), 2),
            "moving_s": sum(t["moving_s"] for t in ts),
            "elapsed_s": sum(t["elapsed_s"] for t in ts),
            "climb_ft": sum(t["climb_ft"] for t in ts),
            "descent_ft": sum(t["descent_ft"] for t in ts),
            "on_trail": bool(on),
        }
        if on:
            day["mm_min"] = min(t["mm_min"] for t in on)
            day["mm_max"] = max(t["mm_max"] for t in on)
            day["mm_first"] = on[0]["mm_first"]   # where the day's walking started...
            day["mm_last"] = on[-1]["mm_last"]    # ...and ended, on the trail
            dirs = [t["direction"] for t in on if t.get("direction")]
            day["direction"] = max(set(dirs), key=dirs.count) if dirs else None
        out.append(day)
    return out


def all_days() -> list[dict]:
    """FarOut days plus Apple Watch days on dates FarOut doesn't cover."""
    from . import health
    fo = days()
    for d in fo:
        d["source"] = "farout"
    if health.CACHE.exists():
        fo += health.days({d["date"] for d in fo})
        fo.sort(key=lambda d: d["date"])
    return fo


def _date_gap(d: str, start: str | None, end: str | None) -> int:
    """Days between d and the section's date range (0 if inside)."""
    if not start:
        return 10 ** 6
    dd, s, e = date.fromisoformat(d), date.fromisoformat(start), date.fromisoformat(end or start)
    if dd < s:
        return (s - dd).days
    if dd > e:
        return (dd - e).days
    return 0


def match(sections: list[dict] | None = None, day_list: list[dict] | None = None) -> dict:
    """Assign each on-trail day to a section. Returns days (with section_id),
    per-section summaries, section notes, and suggested new sections."""
    sections = sections if sections is not None else model.load()
    day_list = day_list if day_list is not None else all_days()
    recs = [(s, model.effective(s)) for s in sections]

    for day in day_list:
        day["section_id"] = None
        day["date_gap"] = None
        if day.get("date_only"):
            # Watch summary with no GPS: only its date can place it, and only
            # inside the dates of a section that counts for Tim.
            for s, r in recs:
                if model.is_included(s) and _date_gap(day["date"], r.get("start_date"), r.get("end_date")) == 0:
                    day["section_id"], day["date_gap"] = s["id"], 0
                    break
            continue
        if not day["on_trail"]:
            continue
        best = None
        for s, r in recs:
            if r.get("mm_south") is None or r.get("mm_north") is None:
                continue
            overlap = min(day["mm_max"], r["mm_north"]) - max(day["mm_min"], r["mm_south"])
            span = max(day["mm_max"] - day["mm_min"], 0.1)
            if overlap < min(MIN_OVERLAP_MI, 0.5 * span):
                continue
            gap = _date_gap(day["date"], r.get("start_date"), r.get("end_date"))
            if gap > MATCH_MAX_DAYS:
                continue
            # prefer sections that count for Tim, then nearest dates, then most overlap
            key = (not model.is_included(s), gap, -overlap)
            if best is None or key < best[0]:
                best = (key, s["id"], gap)
        if best:
            day["section_id"], day["date_gap"] = best[1], best[2]

    by_id = {s["id"]: s for s in sections}
    summaries: dict[str, dict] = {}
    notes: dict[str, list[str]] = {}
    for day in day_list:
        sid = day.get("section_id")
        if not sid:
            continue
        sm = summaries.setdefault(sid, {"days": 0, "distance_mi": 0.0, "moving_s": 0, "climb_ft": 0,
                                        "dates": [], "mm_min": None, "mm_max": None, "watch_days": 0})
        sm["days"] += 1
        sm["watch_days"] += day.get("source") == "watch"
        sm["distance_mi"] = round(sm["distance_mi"] + day["distance_mi"], 2)
        sm["moving_s"] += day["moving_s"] or 0
        sm["climb_ft"] += day["climb_ft"] or 0
        sm["dates"].append(day["date"])
        if day.get("mm_min") is not None:
            sm["mm_min"] = day["mm_min"] if sm["mm_min"] is None else min(sm["mm_min"], day["mm_min"])
            sm["mm_max"] = day["mm_max"] if sm["mm_max"] is None else max(sm["mm_max"], day["mm_max"])

    for sid, sm in summaries.items():
        s = by_id[sid]
        r = model.effective(s)
        w = []
        first, last = sm["dates"][0], sm["dates"][-1]
        start, end = r.get("start_date"), r.get("end_date") or r.get("start_date")
        if start and (first < start or last > end):  # tracks outside the section's dates
            w.append(f"Tracks are dated {_fmt_range(first, last)}")
        if not model.is_included(s):
            w.append("Tracks match this row: did you hike it?")
        # Tracks reaching well past the section's mile markers. (Up to a few miles
        # of difference is normal: guidebook editions and map calibration drift.)
        if r.get("mm_south") is not None and sm["mm_min"] is not None and (sm["mm_min"] < r["mm_south"] - COVER_SLACK_MI
                                              or sm["mm_max"] > r["mm_north"] + COVER_SLACK_MI):
            w.append(f"Tracks cover miles {sm['mm_min']}–{sm['mm_max']}")
        if w:
            notes[sid] = w

    return {"days": day_list, "summaries": summaries, "notes": notes,
            "suggestions": suggest([d for d in day_list if d["on_trail"] and not d["section_id"]])}


def suggest(unmatched: list[dict]) -> list[dict]:
    """Group unmatched on-trail days into likely sections."""
    groups: list[list[dict]] = []
    for d in sorted(unmatched, key=lambda d: d["date"]):
        g = groups[-1] if groups else None
        if g:
            prev = g[-1]
            close_in_time = (date.fromisoformat(d["date"]) - date.fromisoformat(prev["date"])).days <= 1
            lo, hi = min(x["mm_min"] for x in g), max(x["mm_max"] for x in g)
            touching = d["mm_min"] <= hi + 2 and d["mm_max"] >= lo - 2
            if close_in_time and touching:
                g.append(d)
                continue
        groups.append([d])

    runs = json.loads(STATE_RUNS.read_text()) if STATE_RUNS.exists() else []
    out = []
    for g in groups:
        lo, hi = min(d["mm_min"] for d in g), max(d["mm_max"] for d in g)
        if hi - lo < MIN_SUGGEST_MI:
            continue
        dirs = [d["direction"] for d in g if d.get("direction")]
        states = []
        for r in runs:
            if r["to"] > lo and r["from"] < hi:
                for st in r["state"].split("/"):
                    if st not in states:
                        states.append(st)
        out.append({
            "start_date": g[0]["date"],
            "end_date": g[-1]["date"],
            "mm_south": lo,
            "mm_north": hi,
            "miles": round(hi - lo, 1),
            "direction": max(set(dirs), key=dirs.count) if dirs else None,
            "states": "/".join(states),
            "days": len(g),
            "tracked_mi": round(sum(d["distance_mi"] for d in g), 1),
            "files": [f for d in g for f in d["files"]],
        })
    return out


def sync_sections(sections: list[dict]) -> dict:
    """Add trips found only in FarOut / Apple Watch tracks as sections.

    Each suggested trip becomes (or updates) a section with source "tracks",
    so it counts, plots and shows in the table like any other. Tim can correct
    or exclude it in the admin tool; re-syncing only rewrites "imported".
    A tracks section keeps its id when its trip grows (matched by overlapping
    miles and nearby dates). One whose trip has disappeared (say, a spreadsheet
    row now covers those days) is removed, or flagged if Tim had edited it.
    """
    others = [s for s in sections if s["source"] != "tracks"]
    mine = [s for s in sections if s["source"] == "tracks"]
    sugg = match(others, all_days())["suggestions"]
    report = {"added": [], "updated": [], "removed": [], "flagged": []}
    used = set()
    for g in sugg:
        imported = {f: None for f in model.FIELDS}
        imported.update({k: g[k] for k in ("start_date", "end_date", "states", "mm_south", "mm_north",
                                           "direction", "miles")})
        hit = None
        for s in mine:
            r = s["imported"]
            if s["id"] in used:
                continue
            overlap = min(r["mm_north"], g["mm_north"]) - max(r["mm_south"], g["mm_south"])
            if overlap > 0 and _date_gap(r["start_date"], g["start_date"], g["end_date"]) <= MATCH_MAX_DAYS:
                hit = s
                break
        if hit is None:
            sid = f"tracks-{g['start_date']}"
            hit = {"id": sid, "source": "tracks", "imported": imported,
                   "overrides": {}, "include": None, "missing_from_source": False}
            sections.append(hit)
            report["added"].append(sid)
        elif hit["imported"] != imported or hit.get("missing_from_source"):
            hit["imported"], hit["missing_from_source"] = imported, False
            report["updated"].append(hit["id"])
        used.add(hit["id"])
    for s in mine:
        if s["id"] in used:
            continue
        if not s["overrides"] and s.get("include") is None:
            sections.remove(s)
            report["removed"].append(s["id"])
        elif not s.get("missing_from_source"):
            s["missing_from_source"] = True
            report["flagged"].append(s["id"])
    return report


def _fmt_range(a: str, b: str) -> str:
    fa = date.fromisoformat(a).strftime("%-m/%-d/%y")
    return fa if a == b else f"{fa}–{date.fromisoformat(b).strftime('%-m/%-d/%y')}"


# ---------------------------------------------------------- public stats

def public_stats(sections: list[dict]) -> dict:
    """Aggregates over GPS-tracked days matched to sections that count for Tim.

    Watch days count only when config.PUBLISH_WATCH_DAYS is on, and only those
    with a GPS route (summary-only days have no moving time).
    """
    from .config import PUBLISH_WATCH_DAYS
    m = match(sections)
    included = {s["id"] for s in sections if model.is_included(s)}
    ds = [d for d in m["days"] if d.get("section_id") in included and d.get("moving_s")
          and (PUBLISH_WATCH_DAYS or d.get("source") != "watch")]
    if not ds:
        return {}
    dist = sum(d["distance_mi"] for d in ds)
    moving_h = sum(d["moving_s"] for d in ds) / 3600
    climb = sum(d["climb_ft"] for d in ds)
    return {
        "tracked_days": len(ds),
        "tracked_miles": round(dist, 1),
        "moving_hours": round(moving_h, 1),
        "avg_moving_mph": round(dist / moving_h, 2) if moving_h else None,
        "avg_miles_per_tracked_day": round(dist / len(ds), 1),
        "total_climb_ft": round(climb),
        "avg_climb_per_day_ft": round(climb / len(ds)),
        "biggest_climb_day_ft": max(d["climb_ft"] for d in ds),
        "longest_day_mi": round(max(d["distance_mi"] for d in ds), 1),
    }
