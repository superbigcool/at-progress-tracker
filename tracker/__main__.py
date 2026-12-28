"""Command line: python3 -m tracker <command>

  admin                       local admin tool at http://127.0.0.1:8766

  import-xlsx [path]          merge the spreadsheet into data/sections.json
  list [--all]                show sections (Tim's only, unless --all)
  include <id> | exclude <id> | reset-include <id>
  set <id> <field> <value>    correct a field (value "" clears the correction)
  add field=value ...         add a section by hand
  build                       write site/data/stats.json
  scan-farout                 measure new FarOut GPX tracks
  scan-health                 read Apple Watch workouts (data sources/apple_health)
  tracks                      every tracked day (FarOut + watch) and its section
  instagram                   fill album links from data/instagram.json, make thumbnails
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
        s = model.find(sections, sid)
        if raw == "":
            model.clear_override(s, field)
        else:
            model.set_field(s, field, raw)
        model.save(sections)
        print(f"{sid}: {field} = {model.effective(s)[field]!r}")
    elif cmd == "add":
        fields = {}
        for a in args:
            k, _, v = a.partition("=")
            fields[k] = v
        s = model.add_manual(sections, fields)
        model.save(sections)
        print(f"added {s['id']}")
    elif cmd == "build":
        print(json.dumps(build.build(), indent=2))
    elif cmd == "scan-farout":
        from . import farout
        print(json.dumps(farout.scan(), indent=2))
    elif cmd == "instagram":
        from . import instagram
        sections = model.load()
        filled = instagram.apply_matches(sections)
        if filled:
            model.save(sections)
        print(json.dumps({"links_filled": filled, **instagram.sync(sections)}, indent=2))
    elif cmd == "scan-health":
        from . import health
        r = health.scan()
        print(json.dumps({**r, "added": len(r["added"]), "removed": len(r["removed"])}, indent=2))
    elif cmd in ("farout", "tracks"):
        from . import farout
        m = farout.match()
        for d in m["days"]:
            mm = f"{d['mm_min']:>7}-{d['mm_max']:<7}" if d["on_trail"] else "  (not on the A.T.)  "
            gap = f" ({d['date_gap']}d off)" if d.get("date_gap") else ""
            if d.get("date_only"):
                mm = "  (watch, no GPS)    "
            hrs = f"{d['moving_s'] / 3600:4.1f}" if d.get("moving_s") else "   -"
            src = "watch " if d.get("source") == "watch" else "farout"
            print(f"{d['date']}  {src}  {d['distance_mi']:5.1f} mi  {hrs} h moving  {d['climb_ft'] or 0:5} ft  "
                  f"{mm} {d.get('direction') or '-'}  -> {d.get('section_id') or 'UNMATCHED'}{gap}")
        print("\nSection notes:")
        for sid, ns in m["notes"].items():
            print(f"  {sid}: " + "; ".join(ns))
        print("\nSuggested new sections:")
        for s in m["suggestions"]:
            print(f"  {s['start_date']}..{s['end_date']}  {s['states']:<6} {s['mm_south']}-{s['mm_north']} "
                  f"({s['miles']} mi, {s['days']} days, dir {s['direction']})")
    elif cmd == "admin":
        from . import admin
        admin.serve()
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
