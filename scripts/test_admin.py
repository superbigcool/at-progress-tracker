"""Smoke-test the running admin server (python3 -m tracker admin) on uploads and guards.

Uploading re-sends the spreadsheet already in "data sources/", so the import
should report no changes; the previous copy is kept in data sources/previous/.
"""
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote

BASE = "http://127.0.0.1:8766"
ROOT = Path(__file__).resolve().parent.parent
XLSX = ROOT / "data sources" / "Cam's AT Data.xlsx"
ORIGIN = {"Origin": BASE}


def call(method, path, data=None, headers=None):
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


checks = []


def check(name, cond, detail):
    checks.append(cond)
    print(("PASS " if cond else "FAIL ") + name + f"  ->  {detail}")


if "--upload-xlsx" in sys.argv:  # leaves a copy in data sources/previous/
    st, body = call("POST", "/api/upload?kind=xlsx", XLSX.read_bytes(),
                    {**ORIGIN, "X-Filename": quote(XLSX.name)})
    check("upload spreadsheet", st == 200 and not (body.get("added") or body.get("updated")), (st, body))

gpx_file = sorted((ROOT / "data sources" / "farout data").glob("*.gpx"))[0]
st, body = call("POST", "/api/upload?kind=gpx", gpx_file.read_bytes(),
                {**ORIGIN, "X-Filename": quote(gpx_file.name)})
check("re-upload existing GPX is a no-op", st == 200 and body.get("status") == "already imported", (st, body))

st, body = call("POST", "/api/upload?kind=gpx", b"not a track", {**ORIGIN, "X-Filename": "bad.gpx"})
check("reject non-GPX content", st == 400, (st, body))

st, body = call("POST", "/api/upload?kind=xlsx", b"hello", {**ORIGIN, "X-Filename": "notes.txt"})
check("reject wrong file type", st == 400, (st, body))

st, body = call("POST", "/api/upload?kind=xlsx", b"hello", {**ORIGIN, "X-Filename": "fake.xlsx"})
check("reject non-xlsx content", st == 400, (st, body))

st, body = call("POST", "/api/build", b"{}", {"Origin": "https://evil.example"})
check("reject cross-origin POST", st == 403, (st, body))

st, body = call("POST", "/api/build", b"{}", {})
check("reject POST without Origin", st == 403, (st, body))

st, body = call("GET", "/api/sections", None, {"Host": "attacker.example:8766"})
check("reject foreign Host (DNS rebinding)", st == 403, (st, body))

st, body = call("GET", "/../data/sections.json")
check("no path traversal", st == 404, st)

st, body = call("PATCH", "/api/sections/xlsx-2021-05-14", json.dumps({"fields": {"miles": "abc"}}).encode(),
                {**ORIGIN, "Content-Type": "application/json"})
check("validate field values", st == 400, (st, body))

sys.exit(0 if all(checks) else 1)
