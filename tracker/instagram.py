"""Instagram albums for sections: links and first-photo thumbnails.

Each section can carry an `instagram` field: the link to its album post. The
album's first photo becomes a small thumbnail in site/media/ig/<code>.jpg,
which the public Sections hiked table shows beside the dates.

Where photos come from, in order:
  1. data/instagram.json: albums matched to sections (post link, caption and
     Instagram's signed link to the first photo, which expires after about a
     week, so download soon after matching).
  2. The post page itself, read without signing in (often refused by
     Instagram; then nothing happens).
  3. A photo uploaded in the admin tool (any JPEG/PNG/HEIC).
Thumbnails are resized with macOS `sips` (built in); elsewhere the original
is kept as is.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import urllib.request
from pathlib import Path

from . import model

MATCHES = model.DATA_DIR / "instagram.json"
MEDIA = model.ROOT / "site" / "media" / "ig"
THUMB_PX = 320
MAX_BYTES = 25 * 1024 * 1024
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15"
_CODE = re.compile(r"instagram\.com/(?:p|reel)/([A-Za-z0-9_-]+)/")
_CDN = re.compile(r"^https://[a-z0-9.-]+\.(?:cdninstagram\.com|fbcdn\.net)/")


def code_of(url: str | None) -> str | None:
    m = _CODE.search(url or "")
    return m.group(1) if m else None


def thumb_path(url: str | None) -> Path | None:
    code = code_of(url)
    return MEDIA / f"{code}.jpg" if code else None


def public_photo(url: str | None) -> str | None:
    """Site-relative thumbnail path, if one has been made."""
    p = thumb_path(url)
    return f"media/ig/{p.name}" if p and p.exists() else None


def load_matches() -> dict:
    return json.loads(MATCHES.read_text()) if MATCHES.exists() else {"albums": {}}


def _is_image(data: bytes) -> bool:
    return (data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n"
            or data[4:12] in (b"ftypheic", b"ftypheix", b"ftypmif1", b"ftypmsf1"))


def save_thumb(url: str, data: bytes) -> Path:
    """Write a resized JPEG thumbnail for the album at `url`."""
    dest = thumb_path(url)
    if dest is None:
        raise ValueError("not an Instagram post link")
    if len(data) > MAX_BYTES or not _is_image(data):
        raise ValueError("that isn't a JPEG, PNG or HEIC photo")
    MEDIA.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "in"
        out = Path(tmp) / "out.jpg"
        src.write_bytes(data)
        if shutil.which("sips"):
            subprocess.run(["sips", "-Z", str(THUMB_PX), "-s", "format", "jpeg", "-s", "formatOptions", "80",
                            str(src), "--out", str(out)], check=True, capture_output=True, timeout=60)
        else:
            out.write_bytes(data)
        shutil.copyfile(out, dest)
    return dest


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read(MAX_BYTES + 1)


def _og_image(post_url: str) -> str | None:
    """First-photo link from the post page's og:image (signed-out view)."""
    try:
        html = _get(post_url).decode("utf-8", "replace")
    except Exception:
        return None
    m = re.search(r'<meta[^>]+property="og:image"[^>]+content="([^"]+)"', html)
    return m.group(1).replace("&amp;", "&") if m else None


def fetch_thumb(post_url: str, image_url: str | None = None) -> Path:
    """Download the album's first photo and save its thumbnail."""
    image_url = image_url or _og_image(post_url)
    if not image_url:
        raise ValueError("Instagram didn't share the photo; upload one in the admin tool")
    if not _CDN.match(image_url):
        raise ValueError("unexpected photo address")
    return save_thumb(post_url, _get(image_url))


def apply_matches(sections: list[dict]) -> list[str]:
    """Fill each section's empty instagram field from data/instagram.json."""
    changed = []
    for s in sections:
        album = load_matches()["albums"].get(s["id"])
        if album and not model.effective(s).get("instagram"):
            model.set_field(s, "instagram", album["url"])
            changed.append(s["id"])
    return changed


def sync(sections: list[dict]) -> dict:
    """Make missing thumbnails for sections with an album link."""
    images = {a["url"]: a.get("image") for a in load_matches()["albums"].values()}
    made, missing, errors = [], [], []
    for s in sections:
        url = model.effective(s).get("instagram")
        p = thumb_path(url)
        if not p or p.exists():
            continue
        try:
            fetch_thumb(url, images.get(url))
            made.append(s["id"])
        except Exception as e:
            (missing if isinstance(e, ValueError) else errors).append(f"{s['id']}: {e}")
    return {"made": made, "missing": missing, "errors": errors}
