# AT progress tracker

Tracks Tim's section-hiking progress on the Appalachian Trail and publishes a
map and summary numbers as a static site.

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
