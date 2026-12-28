"""Copy the hiking-relevant parts of an Apple Health export into a small folder.

    python3 scripts/extract_health.py ["data sources/apple_health_export"]

Reads export.xml (often over 1 GB) in one streaming pass and writes
"data sources/apple_health/":
  workouts.json      every Hiking workout, plus Walking workouts on hike days,
                     with their statistics, events, metadata and route file name
  day_records.json   on hike days only: heart rate, distance, steps, flights,
                     energy, and similar samples (private: never published)
  routes/            the GPX route of each kept workout
  summary.json       counts, date range, and which source export it came from

Hike days are: every date of each spreadsheet section (plus a day either side),
every FarOut track date, and every date with a Hiking workout.
Clinical records (export_cda.xml) and everything else are left out.
"""
from __future__ import annotations

import json
import re
import shutil
import sys
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tracker import model  # noqa: E402

SRC = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "data sources" / "apple_health_export"
OUT = ROOT / "data sources" / "apple_health"

HIKING = "HKWorkoutActivityTypeHiking"
WALKING = "HKWorkoutActivityTypeWalking"
RECORD_TYPES = {
    "HKQuantityTypeIdentifierHeartRate",
    "HKQuantityTypeIdentifierRestingHeartRate",
    "HKQuantityTypeIdentifierHeartRateVariabilitySDNN",
    "HKQuantityTypeIdentifierDistanceWalkingRunning",
    "HKQuantityTypeIdentifierStepCount",
    "HKQuantityTypeIdentifierFlightsClimbed",
    "HKQuantityTypeIdentifierActiveEnergyBurned",
    "HKQuantityTypeIdentifierBasalEnergyBurned",
    "HKQuantityTypeIdentifierAppleExerciseTime",
    "HKQuantityTypeIdentifierPhysicalEffort",
    "HKQuantityTypeIdentifierVO2Max",
    "HKQuantityTypeIdentifierWalkingSpeed",
    "HKQuantityTypeIdentifierOxygenSaturation",
    "HKQuantityTypeIdentifierRespiratoryRate",
    "HKCategoryTypeIdentifierSleepAnalysis",
}
DROP_ATTRS = {"device"}  # long device descriptions add nothing


def day_of(ts: str) -> str:
    return ts[:10]  # "2023-10-05 08:12:33 -0400" -> local date


def hike_days() -> set[str]:
    days: set[str] = set()
    for s in model.load():
        r = model.effective(s)
        if not model.is_included(s) or not r.get("start_date"):
            continue
        a = date.fromisoformat(r["start_date"]) - timedelta(days=1)
        b = date.fromisoformat(r.get("end_date") or r["start_date"]) + timedelta(days=1)
        while a <= b:
            days.add(a.isoformat())
            a += timedelta(days=1)
    fo = ROOT / "data" / "farout.json"
    if fo.exists():
        for t in json.loads(fo.read_text()).get("tracks", {}).values():
            if t.get("date"):
                days.add(t["date"])
    return days


def hiking_workout_days(xml: Path) -> set[str]:
    """Quick text scan for Hiking workout dates (workouts come after records)."""
    pat = re.compile(rb'workoutActivityType="' + HIKING.encode() + rb'".*?startDate="(\d{4}-\d\d-\d\d)')
    out = set()
    with xml.open("rb") as f:
        for line in f:
            if b"<Workout " in line:
                m = pat.search(line)
                if m:
                    out.add(m.group(1).decode())
    return out


def to_dict(el: ET.Element) -> dict:
    d = {k: v for k, v in el.attrib.items() if k not in DROP_ATTRS}
    for child in el:
        d.setdefault(child.tag, []).append(to_dict(child))
    return d


def main():
    xml = SRC / "export.xml"
    if not xml.exists():
        sys.exit(f"not found: {xml}")
    days = hike_days()
    print(f"{len(days)} hike days from sections and FarOut; scanning for Hiking workouts...")
    days |= hiking_workout_days(xml)
    print(f"{len(days)} hike days in all; reading {xml.stat().st_size / 1e9:.1f} GB...")

    workouts, records = [], {}
    n = 0
    context = ET.iterparse(str(xml), events=("start", "end"))
    _, root = next(context)
    depth = 0
    for event, el in context:
        if event == "start":
            depth += 1
            continue
        depth -= 1
        if depth != 0:          # only act on direct children of <HealthData>
            continue
        n += 1
        if n % 1_000_000 == 0:
            print(f"  {n:,} entries...")
        if el.tag == "Record" and el.get("type") in RECORD_TYPES:
            d = day_of(el.get("startDate", ""))
            if d in days:
                rec = {k: el.get(k) for k in ("type", "sourceName", "unit", "value", "startDate", "endDate")}
                records.setdefault(d, []).append({k: v for k, v in rec.items() if v is not None})
        elif el.tag == "Workout":
            kind = el.get("workoutActivityType")
            d = day_of(el.get("startDate", ""))
            if kind == HIKING or (kind == WALKING and d in days):
                workouts.append(to_dict(el))
        root.clear()            # keep memory flat

    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "routes").mkdir(exist_ok=True)
    copied = missing = 0
    for w in workouts:
        for route in w.get("WorkoutRoute", []):
            for ref in route.get("FileReference", []):
                src = SRC / ref["path"].lstrip("/")
                if src.exists():
                    shutil.copy2(src, OUT / "routes" / src.name)
                    ref["file"] = f"routes/{src.name}"
                    copied += 1
                else:
                    missing += 1
    workouts.sort(key=lambda w: w.get("startDate", ""))
    (OUT / "workouts.json").write_text(json.dumps(workouts, indent=1))
    (OUT / "day_records.json").write_text(json.dumps(dict(sorted(records.items())), separators=(",", ":")))
    summary = {
        "source": str(xml),
        "export_size_bytes": xml.stat().st_size,
        "workouts": len(workouts),
        "hiking_workouts": sum(1 for w in workouts if w.get("workoutActivityType") == HIKING),
        "routes_copied": copied, "routes_missing": missing,
        "record_days": len(records),
        "records": sum(len(v) for v in records.values()),
        "first_day": min(records) if records else None,
        "last_day": max(records) if records else None,
    }
    (OUT / "summary.json").write_text(json.dumps(summary, indent=1))
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
