"""Local admin tool: python3 -m tracker admin  ->  http://127.0.0.1:8766

Runs only on this Mac (bound to 127.0.0.1). Review, correct, add and import
sections, then rebuild the public site data. Standard library only.

API (JSON):
  GET    /api/sections                  all sections + warnings + source files
  POST   /api/sections                  add a hand-entered section {fields}
  PATCH  /api/sections/<id>             {"fields": {f: value}, "clear": [f], "include": true|false|null}
  DELETE /api/sections/<id>             delete a hand-entered section
  POST   /api/upload?kind=xlsx          raw file body, X-Filename header -> saved + imported
  POST   /api/scan                      re-import source files found in "data sources/"
  GET    /api/stats                     public stats as they would be built now
  POST   /api/build                     write site/data/stats.json
"""
from __future__ import annotations

import json
import mimetypes
import re
import traceback
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from urllib.parse import unquote, urlparse, parse_qs

from . import build, farout, health, instagram, model
from .importers import gpx, xlsx

STATIC = Path(__file__).resolve().parent / "admin_static"
SOURCES = model.ROOT / "data sources"
HOST, PORT = "127.0.0.1", 8766
MAX_UPLOAD = 200 * 1024 * 1024
ALLOWED_HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
UPLOAD_KINDS = {"xlsx": {".xlsx"}, "gpx": {".gpx"}}

_lock = Lock()  # one writer at a time


def section_view(s: dict, warns: dict, fo: dict | None = None) -> dict:
    fo = fo or {"notes": {}, "summaries": {}}
    return {
        "farout": fo["summaries"].get(s["id"]),
        "id": s["id"],
        "source": s["source"],
        "include": s.get("include"),
        "included": model.is_included(s),
        "rule_included": model.mentions_tim(model.effective(s).get("notes")) if s["source"] == "xlsx" else True,
        "missing_from_source": s.get("missing_from_source", False),
        "imported": {f: s["imported"].get(f) for f in model.FIELDS},
        "source_row": s["imported"].get("source_row"),
        "overrides": s.get("overrides", {}),
        "effective": model.effective(s),
        "warnings": warns.get(s["id"], []) + fo["notes"].get(s["id"], []),
        "photo": instagram.public_photo(model.effective(s).get("instagram")),
    }


def farout_state(sections: list[dict]) -> dict:
    """FarOut + Apple Watch matching for the admin page (empty if nothing imported)."""
    if not farout.CACHE.exists() and not health.CACHE.exists():
        return {"notes": {}, "summaries": {}, "days": [], "suggestions": []}
    return farout.match(sections)


def source_files() -> list[dict]:
    out = []
    for p in sorted(SOURCES.glob("*.xlsx")):
        if p.name.startswith("~$"):  # Excel lock files
            continue
        st = p.stat()
        out.append({"name": p.name, "kind": "xlsx", "size": st.st_size,
                    "modified": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="minutes")})
    return out


def import_xlsx(path: Path) -> dict:
    sections = model.load()
    report = model.merge_xlsx(sections, xlsx.read_rows(path))
    model.save(sections)
    report["file"] = path.name
    return report


class Handler(BaseHTTPRequestHandler):
    server_version = "ATAdmin/1"

    # ------------------------------------------------------------ plumbing
    def log_message(self, fmt, *args):  # quieter console
        if not self.path.startswith("/api/") or self.command != "GET":
            super().log_message(fmt, *args)

    def _send(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj):
        self._send(code, json.dumps(obj).encode(), "application/json")

    def _error(self, code: int, msg: str):
        self._json(code, {"error": msg})

    def _guard(self) -> bool:
        """Reject requests that aren't from this tool's own page."""
        if self.headers.get("Host") not in ALLOWED_HOSTS:  # DNS-rebinding defence
            self._error(403, "bad host")
            return False
        if self.command != "GET":
            origin = self.headers.get("Origin")
            if origin not in {f"http://{h}" for h in ALLOWED_HOSTS}:
                self._error(403, "cross-origin request refused")
                return False
        return True

    def _body_json(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if n > 1024 * 1024:
            raise ValueError("request too large")
        return json.loads(self.rfile.read(n) or b"{}")

    def _dispatch(self, fn):
        if not self._guard():
            return
        try:
            fn()
        except KeyError as e:
            self._error(400, str(e.args[0]) if e.args else "not found")
        except ValueError as e:
            self._error(400, str(e))
        except Exception as e:  # keep the server up; show the cause
            traceback.print_exc()
            self._error(500, f"{type(e).__name__}: {e}")

    # -------------------------------------------------------------- routes
    def do_GET(self):
        self._dispatch(self._get)

    def do_POST(self):
        self._dispatch(self._post)

    def do_PATCH(self):
        self._dispatch(self._patch)

    def do_DELETE(self):
        self._dispatch(self._delete)

    def _get(self):
        path = urlparse(self.path).path
        if path == "/api/sections":
            sections = model.load()
            warns = model.warnings(sections)
            fo = farout_state(sections)
            return self._json(200, {
                "fields": model.FIELDS,
                "sections": [section_view(s, warns, fo) for s in sections],
                "source_files": source_files(),
                "farout": {"days": fo["days"], "suggestions": fo["suggestions"],
                           "files": len(list(farout.FAROUT_DIR.glob("*.gpx"))) if farout.FAROUT_DIR.exists() else 0},
            })
        if path == "/api/stats":
            return self._json(200, build.compute_stats(build.included_sections()))
        m = re.fullmatch(r"/media/ig/([A-Za-z0-9_-]+)\.jpg", path)
        if m:  # album thumbnails live with the public site
            f = instagram.MEDIA / f"{m.group(1)}.jpg"
            return self._send(200, f.read_bytes(), "image/jpeg") if f.is_file() else self._error(404, "not found")
        # static files
        name = "index.html" if path in ("/", "") else path.lstrip("/")
        f = (STATIC / name).resolve()
        if STATIC.resolve() not in f.parents or not f.is_file():
            return self._error(404, "not found")
        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        self._send(200, f.read_bytes(), ctype)

    def _post(self):
        url = urlparse(self.path)
        if url.path == "/api/sections":
            with _lock:
                sections = model.load()
                s = model.add_manual(sections, self._body_json().get("fields", {}))
                model.save(sections)
            return self._json(201, {"id": s["id"]})
        if url.path == "/api/upload":
            kind = parse_qs(url.query).get("kind", [""])[0]
            return self._upload(kind)
        m = re.fullmatch(r"/api/sections/([\w.\-]+)/photo", url.path)
        if m:
            return self._upload_photo(unquote(m.group(1)))
        if url.path == "/api/scan":
            files = source_files()
            with _lock:
                reports = [import_xlsx(SOURCES / f["name"]) for f in files if f["kind"] == "xlsx"]
                fo = farout.scan() if farout.FAROUT_DIR.exists() else None
                hl = health.scan() if health.WORKOUTS.exists() else None
                tr = None
                if fo or hl:   # trips found only in the tracks become sections
                    sections = model.load()
                    tr = farout.sync_sections(sections)
                    if any(tr.values()):
                        model.save(sections)
            if not reports and not fo and not hl:
                raise ValueError('nothing to import in "data sources/"')
            if hl:  # counts only: the workout list is long
                hl = {**hl, "added": len(hl["added"]), "removed": len(hl["removed"])}
            return self._json(200, {"reports": reports, "farout": fo, "health": hl, "tracks": tr})
        if url.path == "/api/build":
            with _lock:
                stats = build.build()
            return self._json(200, stats)
        self._error(404, "not found")

    def _patch(self):
        m = re.fullmatch(r"/api/sections/([\w.\-]+)", urlparse(self.path).path)
        if not m:
            return self._error(404, "not found")
        body = self._body_json()
        with _lock:
            sections = model.load()
            s = model.find(sections, unquote(m.group(1)))
            for f in body.get("clear", []):
                model.clear_override(s, f)
            for f, v in body.get("fields", {}).items():
                model.set_field(s, f, v)
            if "include" in body:
                if body["include"] not in (True, False, None):
                    raise ValueError("include must be true, false or null")
                s["include"] = body["include"]
            model.save(sections)
            warns = model.warnings(sections)
        view = section_view(s, warns, farout_state(sections))
        if "instagram" in body.get("fields", {}) and model.effective(s).get("instagram") and not view["photo"]:
            r = instagram.sync([s])   # new album link: try for its first photo
            view["photo"] = instagram.public_photo(model.effective(s).get("instagram"))
            view["photo_note"] = (r["missing"] + r["errors"] + [""])[0].split(": ", 1)[-1] or None
        self._json(200, view)

    def _delete(self):
        m = re.fullmatch(r"/api/sections/([\w.\-]+)", urlparse(self.path).path)
        if not m:
            return self._error(404, "not found")
        with _lock:
            sections = model.load()
            model.delete(sections, unquote(m.group(1)))
            model.save(sections)
        self._json(200, {"deleted": m.group(1)})

    def _upload(self, kind: str):
        if kind not in UPLOAD_KINDS:
            raise ValueError(f"unsupported upload type {kind!r}; supported: {', '.join(UPLOAD_KINDS)}")
        name = Path(unquote(self.headers.get("X-Filename", ""))).name  # no paths
        if not name or Path(name).suffix.lower() not in UPLOAD_KINDS[kind] or name.startswith("."):
            raise ValueError(f"expected a {'/'.join(UPLOAD_KINDS[kind])} file")
        n = int(self.headers.get("Content-Length") or 0)
        if not 0 < n <= MAX_UPLOAD:
            raise ValueError("empty or too-large upload")
        data = self.rfile.read(n)
        if kind == "gpx":
            return self._upload_gpx(name, data)
        if not data.startswith(b"PK"):
            raise ValueError("that doesn't look like an .xlsx file")
        SOURCES.mkdir(exist_ok=True)
        dest = SOURCES / name
        with _lock:
            if dest.exists():  # keep the previous copy
                stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
                old = SOURCES / "previous"
                old.mkdir(exist_ok=True)
                dest.rename(old / f"{dest.stem}-{stamp}{dest.suffix}")
            dest.write_bytes(data)
            report = import_xlsx(dest)
        self._json(200, report)

    def _upload_photo(self, sid: str):
        """Thumbnail for a section's Instagram album, from an uploaded photo."""
        n = int(self.headers.get("Content-Length") or 0)
        if not 0 < n <= instagram.MAX_BYTES:
            raise ValueError("empty or too-large photo (25 MB max)")
        data = self.rfile.read(n)
        with _lock:
            sections = model.load()
            s = model.find(sections, sid)
            url = model.effective(s).get("instagram")
            if not url:
                raise ValueError("add the Instagram album link first, then the photo")
            instagram.save_thumb(url, data)
            warns = model.warnings(sections)
        self._json(200, section_view(s, warns, farout_state(sections)))

    def _upload_gpx(self, name: str, data: bytes):
        head = data[:2000].lstrip()
        if not (head.startswith(b"<?xml") or head.startswith(b"<gpx")) or b"<gpx" not in head:
            raise ValueError(f"{name} doesn't look like a GPX file")
        farout.FAROUT_DIR.mkdir(parents=True, exist_ok=True)
        dest = farout.FAROUT_DIR / name
        with _lock:
            if dest.exists() and dest.read_bytes() == data:
                return self._json(200, {"file": name, "status": "already imported"})
            if dest.exists():  # different file, same name: keep both
                dest = dest.with_name(f"{dest.stem}-{datetime.now():%Y%m%d%H%M%S}{dest.suffix}")
            dest.write_bytes(data)
            try:
                gpx.read_points(dest)
            except Exception as e:
                dest.unlink()
                raise ValueError(f"{name}: couldn't read the track ({e})")
            report = farout.scan()
        self._json(200, {"file": dest.name, "status": "imported", **report})


def serve(port: int = PORT) -> None:
    httpd = ThreadingHTTPServer((HOST, port), Handler)
    print(f"AT admin running at http://{HOST}:{port}  (Ctrl-C to stop)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
