"""Master data file: every known section, where it came from, and Tim's edits.

data/sections.json holds a list of section records:

    {
      "id":         "xlsx-2025-11-14"  |  "manual-2025-10-25-1006.2",
      "source":     "xlsx" | "manual" | "farout" | "health",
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
import re
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
MASTER = DATA_DIR / "sections.json"

FIELDS = ["start_date", "end_date", "states", "mm_south", "mm_north",
          "direction", "miles", "notes", "video"]

_TIM = re.compile(r"\btim\b", re.IGNORECASE)


def mentions_tim(notes: str | None) -> bool:
    return bool(notes and _TIM.search(notes))


def _jsonable(v):
    return v.isoformat() if isinstance(v, date) else v


def load() -> list[dict]:
    if not MASTER.exists():
        return []
    return json.loads(MASTER.read_text())


def save(sections: list[dict]) -> None:
    DATA_DIR.mkdir(exist_ok=True)
    sections.sort(key=lambda s: (effective(s).get("start_date") or "", s["id"]))
    MASTER.write_text(json.dumps(sections, indent=2) + "\n")


def effective(section: dict) -> dict:
    rec = {f: section.get("imported", {}).get(f) for f in FIELDS}
    rec.update({k: v for k, v in section.get("overrides", {}).items() if v is not None})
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
    sid = f"manual-{fields['start_date']}-{fields['mm_south']}"
    if any(s["id"] == sid for s in sections):
        raise ValueError(f"section {sid} already exists")
    s = {"id": sid, "source": "manual",
         "imported": {f: fields.get(f) for f in FIELDS},
         "overrides": {}, "include": None, "missing_from_source": False}
    sections.append(s)
    return s
