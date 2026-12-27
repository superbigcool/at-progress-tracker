"""Read Cam's AT spreadsheet with only the standard library.

An .xlsx file is a zip of XML parts. We read the first worksheet, find the
header row ("Start Date", ...), and return one dict per data row.
"""
from __future__ import annotations

import re
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path
import xml.etree.ElementTree as ET

NS = {
    "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
}

# Spreadsheet header -> our field name
HEADERS = {
    "start date": "start_date",
    "end date": "end_date",
    "state": "states",
    "mm s": "mm_south",
    "mm n": "mm_north",
    "dir.": "direction",
    "dir": "direction",
    "mileage": "miles",
    "notes": "notes",
    "video": "video",
}

# Built-in Excel number formats that are dates
_BUILTIN_DATE_FMTS = set(range(14, 23)) | set(range(45, 48))


def _col_index(ref: str) -> int:
    letters = re.match(r"[A-Z]+", ref).group(0)
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _excel_date(serial: float) -> date:
    return (datetime(1899, 12, 30) + timedelta(days=float(serial))).date()


def _first_sheet_path(z: zipfile.ZipFile) -> str:
    wb = ET.fromstring(z.read("xl/workbook.xml"))
    sheet = wb.find("m:sheets/m:sheet", NS)
    rid = sheet.get(f"{{{NS['r']}}}id")
    rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
    for rel in rels.findall("rel:Relationship", NS):
        if rel.get("Id") == rid:
            target = rel.get("Target").lstrip("/")
            return target if target.startswith("xl/") else f"xl/{target}"
    raise ValueError("first worksheet not found")


def _shared_strings(z: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in z.namelist():
        return []
    root = ET.fromstring(z.read("xl/sharedStrings.xml"))
    return ["".join(t.text or "" for t in si.iter(f"{{{NS['m']}}}t"))
            for si in root.findall("m:si", NS)]


def _date_style_ids(z: zipfile.ZipFile) -> set[int]:
    """Indexes into cellXfs whose number format is a date."""
    if "xl/styles.xml" not in z.namelist():
        return set()
    root = ET.fromstring(z.read("xl/styles.xml"))
    custom_date = set()
    for nf in root.findall("m:numFmts/m:numFmt", NS):
        code = nf.get("formatCode", "").lower()
        code = re.sub(r'"[^"]*"|\[[^\]]*\]', "", code)  # drop literals/colors
        if any(c in code for c in ("d", "m", "y")) and "h" not in code:
            custom_date.add(int(nf.get("numFmtId")))
    ids = set()
    xfs = root.find("m:cellXfs", NS)
    for i, xf in enumerate(xfs.findall("m:xf", NS) if xfs is not None else []):
        fid = int(xf.get("numFmtId", 0))
        if fid in _BUILTIN_DATE_FMTS or fid in custom_date:
            ids.add(i)
    return ids


def _hyperlinks(z: zipfile.ZipFile, sheet_path: str, root: ET.Element) -> dict[str, str]:
    rels_path = sheet_path.replace("worksheets/", "worksheets/_rels/") + ".rels"
    if rels_path not in z.namelist():
        return {}
    rels = ET.fromstring(z.read(rels_path))
    targets = {r.get("Id"): r.get("Target") for r in rels.findall("rel:Relationship", NS)}
    out = {}
    for h in root.findall("m:hyperlinks/m:hyperlink", NS):
        rid = h.get(f"{{{NS['r']}}}id")
        if rid in targets:
            out[h.get("ref")] = targets[rid]
    return out


def read_rows(path: str | Path) -> list[dict]:
    """Return the spreadsheet's data rows as dicts of raw cell values.

    Each dict has our field names plus "_row" (1-based spreadsheet row).
    Dates come back as datetime.date when Excel stored them as dates, or as
    the original text otherwise.
    """
    with zipfile.ZipFile(path) as z:
        sheet_path = _first_sheet_path(z)
        strings = _shared_strings(z)
        date_styles = _date_style_ids(z)
        root = ET.fromstring(z.read(sheet_path))
        links = _hyperlinks(z, sheet_path, root)

    grid: list[tuple[int, dict[int, object]]] = []
    for row in root.findall("m:sheetData/m:row", NS):
        rnum = int(row.get("r"))
        cells: dict[int, object] = {}
        for c in row.findall("m:c", NS):
            ref = c.get("r")
            t = c.get("t")
            v = c.find("m:v", NS)
            if t == "s" and v is not None:
                val: object = strings[int(v.text)]
            elif t == "inlineStr":
                val = "".join(x.text or "" for x in c.iter(f"{{{NS['m']}}}t"))
            elif v is None or v.text is None:
                val = None
            elif t in ("str", "e"):
                val = v.text
            elif t == "b":
                val = v.text == "1"
            else:
                num = float(v.text)
                if int(c.get("s", 0)) in date_styles:
                    val = _excel_date(num)
                else:
                    val = num
            if ref in links:
                val = links[ref]
            if val not in (None, ""):
                cells[_col_index(ref)] = val
        grid.append((rnum, cells))

    # Locate header row
    header_map: dict[int, str] = {}
    start = None
    for i, (rnum, cells) in enumerate(grid):
        labels = {str(v).strip().lower(): col for col, v in cells.items()}
        if "start date" in labels and "mileage" in labels:
            header_map = {col: HEADERS[l] for l, col in labels.items() if l in HEADERS}
            start = i + 1
            break
    if start is None:
        raise ValueError("header row with 'Start Date' and 'Mileage' not found")

    rows = []
    for rnum, cells in grid[start:]:
        rec = {field: cells.get(col) for col, field in header_map.items()}
        # Skip blank rows and the trailing totals row (only a number in Mileage)
        if not rec.get("start_date") or rec.get("mm_south") is None:
            continue
        rec["_row"] = rnum
        rows.append(rec)
    return rows


if __name__ == "__main__":
    import sys
    for r in read_rows(sys.argv[1]):
        print(r)
