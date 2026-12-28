"""Master data file: every known section, where it came from, and Tim's edits.

data/sections.json holds a list of section records:

    {
      "id":         "xlsx-2025-11-14"  |  "manual-2025-10-25-1006.2",
      "source":     "xlsx" | "manual" | "tracks",   (tracks: FarOut / Apple Watch
                    trips not in the spreadsheet, see farout.sync_sections)
      "imported":   {...fields as read from the source...},
      "overrides":  {...fields Tim corrected by hand...},
      "include":    null | true | false,
      "missing_from_source": false
    }

The effective value of a field is overrides[field] if set, else imported[field].
"include" null means "use the rule": a spreadsheet row counts if its Notes
mention Tim. true/false is Tim's explicit decision and always wins.
Re-importing a source only ever rewrites "imported", so manual edits survive.
"""
from __future__ import annotations

import json
import os
import re
import shutil
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
MASTER = DATA_DIR / "sections.json"

FIELDS = ["start_date", "end_date", "states", "mm_south", "mm_north",
          "direction", "miles", "notes", "video", "instagram"]

# Instagram post (album) links: https://www.instagram.com/[user/]p|reel/<code>/
_IG = re.compile(r"^https?://(?:www\.)?instagram\.com/(?:[A-Za-z0-9_.]+/)?(p|reel)/([A-Za-z0-9_-]{5,40})/?(?:[?#].*)?$")

_TIM = re.compile(r"\btim\b", re.IGNORECASE)


def mentions_tim(notes: str | None) -> bool:
    return bool(notes and _TIM.search(notes))


def _jsonable(v):
    return v.isoformat() if isinstance(v, date) else v


def load() -> list[dict]:
    if not MASTER.exists():
        return []
    return json.loads(MASTER.read_text())


BACKUPS = DATA_DIR / "backups"
KEEP_BACKUPS = 100


def save(sections: list[dict]) -> None:
    """Write the master file atomically, keeping a timestamped backup of the old one."""
    DATA_DIR.mkdir(exist_ok=True)
    if MASTER.exists():
        BACKUPS.mkdir(exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        shutil.copy2(MASTER, BACKUPS / f"sections-{stamp}.json")
        for old in sorted(BACKUPS.glob("sections-*.json"))[:-KEEP_BACKUPS]:
            old.unlink()
    sections.sort(key=lambda s: (effective(s).get("start_date") or "", s["id"]))
    tmp = MASTER.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(sections, indent=2) + "\n")
    os.replace(tmp, MASTER)


# ------------------------------------------------------------ field values

NUMERIC = {"mm_south", "mm_north", "miles"}
DATES = {"start_date", "end_date"}


def coerce(field: str, raw):
    """Validate and normalize a field value. None / "" means empty."""
    if field not in FIELDS:
        raise ValueError(f"unknown field {field!r}")
    if raw is None or (isinstance(raw, str) and raw.strip() == ""):
        return None
    if field in NUMERIC:
        try:
            v = float(raw)
        except (TypeError, ValueError):
            raise ValueError(f"{field} must be a number, got {raw!r}")
        if not 0 <= v <= 2300:
            raise ValueError(f"{field} {v} is outside 0–2300")
        return round(v, 2)
    if field in DATES:
        try:
            return date.fromisoformat(str(raw).strip()).isoformat()
        except ValueError:
            raise ValueError(f"{field} must be a date like 2025-10-25, got {raw!r}")
    if field == "direction":
        v = str(raw).strip().upper()
        if v not in ("N", "S", "N/S"):
            raise ValueError("direction must be N, S or N/S")
        return v
    if field == "instagram":
        m = _IG.match(str(raw).strip())
        if not m:
            raise ValueError("instagram must be a post link like https://www.instagram.com/p/ABC123/")
        return f"https://www.instagram.com/{m.group(1)}/{m.group(2)}/"
    return str(raw).strip()


def set_field(section: dict, field: str, raw) -> None:
    """Correct a field. Matching the source value (or empty on a source
    section) removes the correction, so the source value shows through again."""
    v = coerce(field, raw)
    imported = section.get("imported", {}).get(field)
    if section["source"] == "manual":
        section["imported"][field] = v
        return
    if v == imported:
        section["overrides"].pop(field, None)
    else:
        section["overrides"][field] = v


def clear_override(section: dict, field: str) -> None:
    section["overrides"].pop(field, None)


def delete(sections: list[dict], section_id: str) -> None:
    s = find(sections, section_id)
    if s["source"] != "manual":
        raise ValueError("only hand-entered sections can be deleted; exclude source rows instead")
    sections.remove(s)


# ---------------------------------------------------------------- warnings

def warnings(sections: list[dict]) -> dict[str, list[str]]:
    """Data problems worth a look, per section id."""
    out: dict[str, list[str]] = {}
    inc = [(s, effective(s)) for s in sections if is_included(s)]
    for s in sections:
        r = effective(s)
        w = []
        if s.get("missing_from_source"):
            w.append("No longer found in the tracks" if s["source"] == "tracks"
                     else "No longer in the source spreadsheet")
        for f in ("start_date", "end_date", "mm_south", "mm_north", "miles"):
            if r.get(f) is None:
                w.append(f"Missing {f.replace('_', ' ')}")
        if r.get("start_date") and r.get("end_date") and r["end_date"] < r["start_date"]:
            w.append("End date is before start date")
        if r.get("mm_south") is not None and r.get("mm_north") is not None:
            span = r["mm_north"] - r["mm_south"]
            if span <= 0:
                w.append("Mile marker north should be larger than south")
            elif r.get("miles") is not None and abs(span - r["miles"]) > 0.2:
                w.append(f"Miles ({r['miles']}) differ from mile markers ({span:.1f})")
        if is_included(s) and not r.get("direction"):
            w.append("Direction not set")
        if is_included(s) and r.get("mm_south") is not None and r.get("mm_north") is not None:
            for o, ro in inc:
                if o is s or ro.get("mm_south") is None or ro.get("mm_north") is None:
                    continue
                overlap = min(r["mm_north"], ro["mm_north"]) - max(r["mm_south"], ro["mm_south"])
                if overlap > 0.1:
                    w.append(f"Overlaps {o['id']} by {overlap:.1f} mi")
        if w:
            out[s["id"]] = w
    return out


def effective(section: dict) -> dict:
    rec = {f: section.get("imported", {}).get(f) for f in FIELDS}
    rec.update(section.get("overrides", {}))  # a None override deliberately blanks a field
    return rec


def is_included(section: dict) -> bool:
    if section.get("include") is not None:
        return bool(section["include"])
    if section["source"] == "xlsx":
        return mentions_tim(effective(section).get("notes"))
    return True  # sections Tim entered or recorded himself


def find(sections: list[dict], section_id: str) -> dict:
    for s in sections:
        if s["id"] == section_id:
            return s
    raise KeyError(f"no section with id {section_id!r}")


def merge_xlsx(sections: list[dict], rows: list[dict]) -> dict:
    """Merge spreadsheet rows into the master list. Returns a change report."""
    by_id = {s["id"]: s for s in sections if s["source"] == "xlsx"}
    report = {"added": [], "updated": [], "missing": []}
    seen = set()
    for row in rows:
        sid = f"xlsx-{_jsonable(row['start_date'])}"
        seen.add(sid)
        imported = {f: _jsonable(row.get(f)) for f in FIELDS}
        if isinstance(imported["notes"], str):
            imported["notes"] = imported["notes"].strip()
        imported["source_row"] = row.get("_row")
        if sid not in by_id:
            s = {"id": sid, "source": "xlsx", "imported": imported,
                 "overrides": {}, "include": None, "missing_from_source": False}
            sections.append(s)
            report["added"].append(sid)
        else:
            s = by_id[sid]
            old = {k: v for k, v in s["imported"].items() if k != "source_row"}
            new = {k: v for k, v in imported.items() if k != "source_row"}
            if old != new:
                report["updated"].append(sid)
            s["imported"] = imported
            s["missing_from_source"] = False
    for sid, s in by_id.items():
        if sid not in seen and not s.get("missing_from_source"):
            s["missing_from_source"] = True
            report["missing"].append(sid)
    return report


def add_manual(sections: list[dict], fields: dict) -> dict:
    clean = {f: coerce(f, fields.get(f)) for f in FIELDS}
    for f in ("start_date", "mm_south", "mm_north", "miles"):
        if clean[f] is None:
            raise ValueError(f"{f.replace('_', ' ').capitalize()} is required")
    clean["end_date"] = clean["end_date"] or clean["start_date"]
    sid = f"manual-{clean['start_date']}-{clean['mm_south']}"
    if any(s["id"] == sid for s in sections):
        raise ValueError(f"section {sid} already exists")
    s = {"id": sid, "source": "manual",
         "imported": clean,
         "overrides": {}, "include": None, "missing_from_source": False}
    sections.append(s)
    return s
