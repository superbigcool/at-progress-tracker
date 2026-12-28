"""Derived reference data: named places by mile, and the whole-trail elevation profile.

Inputs (from scripts/download_reference.sh and scripts/fetch_elevation.py):
  data sources/reference/parking.geojson         NPS A.T. official parking areas
  data sources/reference/shelters.geojson        NPS A.T. shelters
  data sources/reference/campsites.geojson       NPS A.T. official campsites
  data sources/reference/elevation_srtm30m.json  elevation every 0.25 mile marker
Outputs (rebuilt automatically when an input or this file is newer):
  data/derived/trailheads.json   [{"mile", "name", "kind", "off_mi"}], sorted by mile
  site/data/profile.json         {"step_mi", "points": [[mile, feet], ...]}
"""
from __future__ import annotations

import bisect
import json
import re
from pathlib import Path

from . import model

REF = model.ROOT / "data sources" / "reference"
PARKING = REF / "parking.geojson"
SHELTERS = REF / "shelters.geojson"
CAMPSITES = REF / "campsites.geojson"
ELEVATION = REF / "elevation_srtm30m.json"
TRAILHEADS = model.DATA_DIR / "derived" / "trailheads.json"
PROFILE = model.ROOT / "site" / "data" / "profile.json"

# (kind, file, how far off the A.T. it may sit and still count)
PLACES = [("parking", PARKING, 0.5), ("shelter", SHELTERS, 0.6), ("campsite", CAMPSITES, 0.6)]
TRAILHEAD_RADIUS_MI = 1.5   # how far along the trail a section end may be from a named place
DEDUPE_MI = 0.3             # same name this close = one place (e.g. "Parking Area 1" and "2")


def _stale(out, *srcs) -> bool:
    srcs = [s for s in srcs if s.exists()]
    if not srcs:
        return False
    # Also rebuild when this file changes (e.g. name cleanup rules).
    newest = max([s.stat().st_mtime for s in srcs] + [Path(__file__).stat().st_mtime])
    return not out.exists() or out.stat().st_mtime < newest


def clean_name(name: str, kind: str = "parking") -> str:
    n = re.sub(r"\s+", " ", name or "").strip()
    n = re.sub(r"^(GRSM|SHEN|BLRI|DEWA)\s*-\s*", "", n)       # park-unit prefixes (Smokies, Shenandoah, Blue Ridge Pkwy, Del. Water Gap)
    n = re.sub(r"\s+\d+$", "", n)                              # "... Parking Area 2", "... Campsite 1"
    if kind == "parking":
        n = re.sub(r"\s*\b(A\.?T\.?\s+)?(Trailhead\s+)?Parking(\s+(Area|Lot|Pull-?off))?\s*$", "", n, flags=re.I)
        n = re.sub(r"\s*\((Pull-?off|Overflow)\)", "", n, flags=re.I)
        n = re.sub(r"\s+(Overflow|Roadside|Alternative)\s*$", "", n, flags=re.I)
        n = re.sub(r"\s*\bTrailhead\s*$", "", n, flags=re.I)
    elif kind == "shelter":
        n = re.sub(r"\s+(Lean-to|Hut)\s+Shelter$", r" \1", n, flags=re.I)   # "Blackrock Hut Shelter" -> "Blackrock Hut"
    elif kind == "campsite":
        n = re.sub(r"\s+(Campground)\s+Campsite$", r" \1", n, flags=re.I)
    return n.strip(" -,") or name


def build_trailheads() -> list[dict]:
    from .geo import TrailIndex
    trail = TrailIndex()
    out = []
    for kind, path, max_off in PLACES:
        if not path.exists():
            continue
        for f in json.loads(path.read_text()).get("features", []):
            g = f.get("geometry") or {}
            if g.get("type") != "Point":
                continue
            lon, lat = g["coordinates"][:2]
            hit = trail.snap(lon, lat)
            if not hit or hit[1] > max_off:
                continue
            name = clean_name((f.get("properties") or {}).get("Name") or "", kind)
            if name:
                out.append({"mile": round(hit[0], 2), "name": name, "kind": kind, "off_mi": round(hit[1], 2)})
    out.sort(key=lambda t: t["mile"])
    # A "<name> Shelter Campsite" is the tent area beside a shelter: the shelter names it.
    shelters = [t["mile"] for t in out if t["kind"] == "shelter"]
    out = [t for t in out if not (t["kind"] == "campsite" and re.search(r"\bShelters?\b", t["name"])
                                  and any(abs(m - t["mile"]) <= 0.5 for m in shelters))]
    kept: list[dict] = []
    for t in out:
        if any(k["name"] == t["name"] and t["mile"] - k["mile"] <= DEDUPE_MI for k in kept[-4:]):
            continue
        kept.append(t)
    TRAILHEADS.parent.mkdir(parents=True, exist_ok=True)
    TRAILHEADS.write_text(json.dumps(kept, indent=1))
    return kept


def build_profile() -> dict:
    src = json.loads(ELEVATION.read_text())
    pts = [[round(m, 2), round(e * 3.28084)] for m, e in src["points"] if e is not None]
    prof = {"source": src.get("source"), "step_mi": src.get("step_mi"), "points": pts}
    PROFILE.parent.mkdir(parents=True, exist_ok=True)
    PROFILE.write_text(json.dumps(prof, separators=(",", ":")))
    return prof


def ensure() -> dict:
    """Rebuild derived files whose inputs changed. Returns what's available."""
    if _stale(TRAILHEADS, *(p for _, p, _ in PLACES)):
        build_trailheads()
    if _stale(PROFILE, ELEVATION):
        build_profile()
    return {"trailheads": TRAILHEADS.exists(), "profile": PROFILE.exists()}


class Trailheads:
    """Look up the named place (trailhead, shelter, campsite) nearest a mile marker."""

    def __init__(self):
        self.items = json.loads(TRAILHEADS.read_text()) if TRAILHEADS.exists() else []
        self.miles = [t["mile"] for t in self.items]

    # When places sit at nearly the same spot, a shelter names it before a
    # trailhead, and a trailhead before a campsite ("X Shelter Campsite").
    TIE_BREAK_MI = {"shelter": 0.0, "parking": 0.1, "campsite": 0.2}

    def near(self, mile: float | None, radius: float = TRAILHEAD_RADIUS_MI) -> str | None:
        if mile is None or not self.items:
            return None
        lo = bisect.bisect_left(self.miles, mile - radius)
        hi = bisect.bisect_right(self.miles, mile + radius)
        best = None
        for t in self.items[lo:hi]:
            score = abs(t["mile"] - mile) + self.TIE_BREAK_MI.get(t.get("kind"), 0.1)
            if best is None or score < best[0]:
                best = (score, t["name"])
        return best[1] if best else None
