# AT progress tracker

Tracks Tim's section-hiking progress on the Appalachian Trail and publishes a
map and summary numbers as a static site.

**Live site:** https://superbigcool.github.io/at-progress-tracker/. GitHub Pages
publishes `site/` on every push to `main` that changes it, so the steps to
update are: rebuild (admin tool or `python3 -m tracker build`), commit, push.

Uses only Python 3's standard library, so there's nothing to install.

## Layout

| Path | What | Published? |
|---|---|---|
| `data sources/` | Raw inputs: Cam's spreadsheet, Apple Health exports, FarOut tracks | No |
| `data/sections.json` | Master data: every section, its source, and manual edits | No |
| `tracker/` | Importers, data model, site build | Code only |
| `site/` | Public static site; `site/data/stats.json` has totals and averages only | Yes |

## Rules

- A spreadsheet row counts as Tim's if its Notes mention "Tim". Any section can be
  included or excluded by hand, and that decision always wins.
- Re-importing a source never overwrites manual edits.
- The public site shows only totals, averages and finished mile ranges: no dates,
  notes or per-hike health data.

## Admin tool (local only)

```bash
python3 -m tracker admin                # then open http://127.0.0.1:8766
```

- **My sections / Needs attention / All spreadsheet rows**: review everything,
  with warnings for mismatched miles, overlaps, missing fields and rows that
  disappeared from the spreadsheet.
- Click a row to correct any field. Corrections are highlighted with the
  original spreadsheet value and a Revert button, and survive re-imports.
- Mark any row as hiked / not hiked, or leave it automatic ("notes mention Tim").
- **Add section** for hikes that aren't in the spreadsheet; these can be deleted.
- **Upload spreadsheet** saves the file to `data sources/` (keeping any older copy
  in `data sources/previous/`) and imports it. **Scan data sources** re-imports
  what's already there.
- **Rebuild site** writes `site/data/stats.json`; then preview, commit and push.

The server listens on 127.0.0.1 only and refuses requests from other sites.
Every change keeps a backup of the data file in `data/backups/` (last 100).
`python3 scripts/test_admin.py` smoke-tests a running server.

## FarOut tracks

Put FarOut GPX exports in `data sources/farout data/` (or use **Upload FarOut
tracks** in the admin tool), then **Scan data sources** or:

```bash
python3 -m tracker scan-farout          # measure new GPX files (cached in data/farout.json)
python3 -m tracker farout               # day-by-day matching report + suggestions
```

Each file is measured once: walked distance, moving time, climb, and the trail
mile markers it covered (by snapping to the calibrated trail line). Driving
(recorder left on), GPS jumps, walking more than a mile from the A.T., and
elevation spikes are filtered out. Days are matched to sections by trail-mile
overlap; unmatched days become **suggested sections** in the admin tool, and
date or mileage disagreements show up as warnings. The public site gets
aggregates only (moving pace, hours, climb). Climb comes from phone GPS
altitude, so treat it as approximate.

## Commands

```bash
python3 -m tracker import-xlsx          # merge the spreadsheet
python3 -m tracker list [--all]         # Tim's sections (or every row)
python3 -m tracker include <id>         # or: exclude / reset-include
python3 -m tracker set <id> <field> <value>
python3 -m tracker add start_date=YYYY-MM-DD end_date=... states=VA mm_south=... mm_north=... miles=... notes=...
python3 -m tracker build                # write site/data/stats.json
```

## Viewing the site locally

```bash
python3 -m http.server 8765 --bind 127.0.0.1 --directory site
```

Then open http://localhost:8765. The page is plain HTML, CSS and JavaScript
(Leaflet from a CDN, Esri gray-canvas map tiles), so `site/` can be published
as-is to GitHub Pages or any web server.

## Trail map data

```bash
sh scripts/download_reference.sh        # NPS centerline + Census state lines -> data sources/reference/
python3 -m tracker prepare-trail        # ~1 min: chain, calibrate, label states -> site/data/
python3 -m tracker locate 1067.7        # where a mile marker falls (for checking)
python3 scripts/show_state_runs.py      # miles per state / border stretch
```

The NPS centerline has no mile markers. `prepare-trail` chains its ~3,000
segments from Springer to Katahdin, measures the line (about 2,162 GPS miles),
and maps it onto guidebook mile markers (2,197.4 total) using calibration
points in [reference/anchors.json](reference/anchors.json): known places and
state-line crossings with their mile markers. Add anchors there if a section
end looks misplaced on the map.

Stretches where the trail runs along a state line (NC/TN, VA/WV, NJ/NY, NY/CT)
count toward both states, so per-state totals add up to more than the trail length.

## Trailheads and elevation profile

```bash
sh scripts/download_facilities.sh       # NPS parking, shelters, campsites (also run by download_reference.sh)
python3 scripts/fetch_elevation.py      # ~2 min: SRTM elevation every 0.25 mi via Open Topo Data (resumable)
python3 -m tracker build                # snaps trailheads, writes site/data/profile.json
```

`build` names each day's start and end with the nearest NPS shelter, trailhead
parking area or campsite: within 1 mile for GPS-tracked ends, 1.5 miles for
spreadsheet markers. A section's ends use its first and last tracked days when
those reach them. Unnamed campsites stay blank. The elevation profile card and
the place names stay hidden or blank until these files exist.

The **Sections hiked** table groups hikes on the same or back-to-back days
(zero days inside a section are kept as their own rows). Select a section to see
its daily hikes; pace, moving time and climb come from FarOut tracks.

## Apple Watch workouts (Apple Health)

```bash
python3 scripts/extract_health.py "path/to/apple_health_export"   # keep only hiking data -> data sources/apple_health/
python3 -m tracker scan-health                                   # summarize workouts, measure GPS routes
python3 -m tracker tracks                                        # every tracked day, FarOut + watch
```

FarOut stays the main source. A date with no FarOut track uses the watch
instead: workouts with a GPS route are measured just like FarOut tracks, and
2021–22 workouts (no route) give distance, duration and elevation gain, matched
to a section by date. Heart rate and energy never leave the private cache.
Watch days appear on the public site only when `PUBLISH_WATCH_DAYS = True` in
[tracker/config.py](tracker/config.py).

## Instagram albums

Each section can have an **Instagram album link** (admin tool → edit section).
The album's first photo becomes a thumbnail in `site/media/ig/` and shows in
the Sections hiked table, linking to the album. Saving a new link tries to
fetch that photo automatically; if Instagram won't share it, use **Upload
photo** in the same dialog.

```bash
python3 -m tracker instagram   # fill links from data/instagram.json, make missing thumbnails
```
