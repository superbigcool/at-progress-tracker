"""Command line: python3 -m tracker <command>

  import-xlsx [path]          merge the spreadsheet into data/sections.json
  list [--all]                show sections (Tim's only, unless --all)
  include <id> | exclude <id> | reset-include <id>
  set <id> <field> <value>    correct a field (value "" clears the correction)
  add field=value ...         add a section by hand
  build                       write site/data/stats.json
  prepare-trail               chain the NPS centerline, label states, write map data
  locate <mile> ...           coordinate of a mile marker (for checking)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from . import build, model
from .importers import xlsx

DEFAULT_XLSX = model.ROOT / "data sources" / "Cam's AT Data.xlsx"
NUMERIC = {"mm_south", "mm_north", "miles"}


def _value(field: str, raw: str):
    if raw == "":
        return None
    return float(raw) if field in NUMERIC else raw


def cmd_list(show_all: bool) -> None:
    for s in model.load():
        inc = model.is_included(s)
        if not (inc or show_all):
            continue
        r = model.effective(s)
        flag = "+" if inc else " "
        edited = "*" if s.get("overrides") or s.get("include") is not None else " "
        print(f"{flag}{edited} {s['id']:<28} {r['start_date']}..{r['end_date']}  "
              f"{r['states']:<6} {r['mm_south']:>7}-{r['mm_north']:<7} {r['miles']:>6}  {r['notes']}")
    print("\n+ counts as Tim's   * has manual edits")


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 1
    cmd, args = argv[0], argv[1:]
    sections = model.load()

    if cmd == "import-xlsx":
        path = Path(args[0]) if args else DEFAULT_XLSX
        report = model.merge_xlsx(sections, xlsx.read_rows(path))
        model.save(sections)
        print(json.dumps(report, indent=2))
    elif cmd == "list":
        cmd_list("--all" in args)
    elif cmd in ("include", "exclude", "reset-include"):
        s = model.find(sections, args[0])
        s["include"] = {"include": True, "exclude": False, "reset-include": None}[cmd]
        model.save(sections)
        print(f"{s['id']}: include = {s['include']}")
    elif cmd == "set":
        sid, field, raw = args
        if field not in model.FIELDS:
            raise SystemExit(f"unknown field {field}; choose from {model.FIELDS}")
        s = model.find(sections, sid)
        val = _value(field, raw)
        if val is None:
            s["overrides"].pop(field, None)
        else:
            s["overrides"][field] = val
        model.save(sections)
        print(f"{sid}: {field} = {model.effective(s)[field]!r}")
    elif cmd == "add":
        fields = {}
        for a in args:
            k, _, v = a.partition("=")
            fields[k] = _value(k, v)
        s = model.add_manual(sections, fields)
        model.save(sections)
        print(f"added {s['id']}")
    elif cmd == "build":
        print(json.dumps(build.build(), indent=2))
    elif cmd == "prepare-trail":
        from . import geo
        print(json.dumps(geo.prepare(), indent=2))
    elif cmd == "locate":
        from . import geo
        for m in args:
            lon, lat = geo.locate(float(m))
            print(f"mile {m}: {lat:.5f}, {lon:.5f}")
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
