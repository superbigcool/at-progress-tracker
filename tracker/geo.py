"""Turn the NPS centerline segments into one measured trail line.

Steps (python3 -m tracker prepare-trail):
  1. Chain the ~3,000 unordered segments into one path from Springer Mountain
     to Katahdin, joining each segment to the nearest free endpoint.
  2. Measure distance along it and scale to the official trail length, so any
     mile marker maps to a point. Optional calibration anchors (known mile
     marker + coordinate) in data/anchors.json correct the drift between
     guidebook mileage and the GPS line, piecewise between anchors.
  3. Walk the line and label each stretch with its state, or a two-state
     border (e.g. "NC/TN") where the trail runs along a state line.
  4. Write a simplified copy for the web map.
"""
from __future__ import annotations

import json
import math
from collections import defaultdict
from pathlib import Path

from . import model
from .config import TRAIL_LENGTH

REF_DIR = model.ROOT / "data sources" / "reference"
DERIVED = model.DATA_DIR / "derived"
ANCHORS = model.ROOT / "reference" / "anchors.json"
SITE_DATA = model.ROOT / "site" / "data"

BORDER_MILES = 0.25      # within this of another state's boundary => border stretch
SAMPLE_MILES = 0.1       # spacing of state-label samples
SIMPLIFY_DEG = 0.0004    # ~40 m tolerance for the web copy

EARTH_MI = 3958.8


def hav(a, b) -> float:
    lon1, lat1, lon2, lat2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 2 * EARTH_MI * math.asin(math.sqrt(h))


# ---------------------------------------------------------------- chaining

def load_parts(ref_dir: Path = REF_DIR) -> list[list[tuple[float, float]]]:
    parts = []
    for p in sorted(ref_dir.glob("at_centerline_*.geojson")):
        for f in json.loads(p.read_text()).get("features", []):
            g = f.get("geometry") or {}
            lines = [g["coordinates"]] if g.get("type") == "LineString" else g.get("coordinates", [])
            for line in lines:
                if len(line) >= 2:
                    parts.append([(c[0], c[1]) for c in line])
    return parts


def chain(parts):
    """Greedy nearest-endpoint chaining. Returns (path, gaps_in_miles)."""
    cell = 0.02
    grid = defaultdict(set)  # cell -> {(part_idx, end)}  end 0=start, 1=finish

    def key(pt):
        return (int(math.floor(pt[0] / cell)), int(math.floor(pt[1] / cell)))

    for i, p in enumerate(parts):
        grid[key(p[0])].add((i, 0))
        grid[key(p[-1])].add((i, 1))

    def nearest(pt):
        cx, cy = key(pt)
        best = None
        for r in range(0, 2000):
            ring = [(cx + dx, cy + dy) for dx in range(-r, r + 1) for dy in range(-r, r + 1)
                    if max(abs(dx), abs(dy)) == r]
            for c in ring:
                for i, end in grid.get(c, ()):
                    q = parts[i][0] if end == 0 else parts[i][-1]
                    d = hav(pt, q)
                    if best is None or d < best[0]:
                        best = (d, i, end)
            # Anything outside ring r is at least r*cell degrees away.
            if best is not None and best[0] < r * cell * 50:  # ~50 mi/deg lower bound
                break
        return best

    def remove(i):
        grid[key(parts[i][0])].discard((i, 0))
        grid[key(parts[i][-1])].discard((i, 1))

    # Start at the southernmost endpoint (Springer Mountain, GA).
    start_i, start_end = min(((i, e) for i in range(len(parts)) for e in (0, 1)),
                             key=lambda t: parts[t[0]][0 if t[1] == 0 else -1][1])
    seg = parts[start_i] if start_end == 0 else parts[start_i][::-1]
    remove(start_i)
    path = list(seg)
    gaps = []
    for _ in range(len(parts) - 1):
        d, i, end = nearest(path[-1])
        remove(i)
        seg = parts[i] if end == 0 else parts[i][::-1]
        if d > 5:  # a stray fragment far from the route's end: skip it
            continue
        gaps.append(d)
        path.extend(seg[1:] if d < 1e-6 else seg)
    return path, gaps


def cumulative(path) -> list[float]:
    cum = [0.0]
    for a, b in zip(path, path[1:]):
        cum.append(cum[-1] + hav(a, b))
    return cum


# ------------------------------------------------------- mile-marker mapping

def nearest_on_line(path, cum, pt) -> tuple[float, float]:
    """Distance along the line of the vertex nearest pt, and how far off it is."""
    best = min(range(len(path)), key=lambda i: (path[i][0] - pt[0]) ** 2
               + ((path[i][1] - pt[1]) * 1.25) ** 2)
    return cum[best], hav(path[best], pt)


def mile_scale(path, cum, crossings=None) -> list[tuple[float, float]]:
    """(line_distance, mile_marker) knots from data/anchors.json if present.

    An anchor is either {"mile", "lon", "lat"} (snapped to the nearest point
    on the line) or {"mile", "crossing": "TN>VA"} (where the line crosses that
    state boundary, from prepare's state sampling).
    """
    total = cum[-1]
    knots = [(0.0, 0.0), (total, TRAIL_LENGTH)]
    if ANCHORS.exists():
        for a in json.loads(ANCHORS.read_text()):
            if "crossing" in a:
                if crossings is None:
                    crossings = json.loads((DERIVED / "crossings.json").read_text())
                if a["crossing"] not in crossings:
                    raise ValueError(f"anchor crossing {a['crossing']} not found on the line")
                d = crossings[a["crossing"]]
            else:
                d, off = nearest_on_line(path, cum, (a["lon"], a["lat"]))
                if off > 0.5:
                    raise ValueError(f"anchor {a} is {off:.2f} mi from the trail line")
            knots.append((d, a["mile"]))
    knots.sort()
    for (d0, m0), (d1, m1) in zip(knots, knots[1:]):
        if m1 <= m0:
            raise ValueError(f"anchors out of order near mile {m0}/{m1}")
    return knots


def to_mile(knots, d: float) -> float:
    for (d0, m0), (d1, m1) in zip(knots, knots[1:]):
        if d <= d1:
            return m0 + (m1 - m0) * ((d - d0) / (d1 - d0) if d1 > d0 else 0)
    return knots[-1][1]


# ------------------------------------------------------------ state labels

def load_states(ref_dir: Path = REF_DIR):
    states = []
    for f in json.loads((ref_dir / "states.geojson").read_text())["features"]:
        g = f["geometry"]
        polys = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
        rings = [ring for poly in polys for ring in poly]
        xs = [c[0] for r in rings for c in r]
        ys = [c[1] for r in rings for c in r]
        states.append({"abbr": f["properties"]["STUSAB"], "rings": rings,
                       "bbox": (min(xs), min(ys), max(xs), max(ys))})
    return states


def _in_rings(rings, x, y) -> bool:
    inside = False
    for ring in rings:
        j = len(ring) - 1
        for i in range(len(ring)):
            xi, yi = ring[i][0], ring[i][1]
            xj, yj = ring[j][0], ring[j][1]
            if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
                inside = not inside
            j = i
    return inside


class EdgeIndex:
    """Grid of state-boundary edges for fast 'distance to nearest boundary'."""
    CELL = 0.02

    def __init__(self, states):
        self.grid = defaultdict(list)
        for s in states:
            for ring in s["rings"]:
                for a, b in zip(ring, ring[1:]):
                    x0, x1 = sorted((a[0], b[0]))
                    y0, y1 = sorted((a[1], b[1]))
                    for cx in range(int(math.floor(x0 / self.CELL)), int(math.floor(x1 / self.CELL)) + 1):
                        for cy in range(int(math.floor(y0 / self.CELL)), int(math.floor(y1 / self.CELL)) + 1):
                            self.grid[(cx, cy)].append((s["abbr"], a, b))

    def near_states(self, pt, radius_mi) -> dict[str, float]:
        """Min distance (mi) to each state's boundary within radius."""
        x, y = pt
        kx = math.cos(math.radians(y))
        r_deg = radius_mi / 69.0 / max(kx, 0.3)
        out = {}
        cx0, cx1 = int(math.floor((x - r_deg) / self.CELL)), int(math.floor((x + r_deg) / self.CELL))
        cy0, cy1 = int(math.floor((y - r_deg) / self.CELL)), int(math.floor((y + r_deg) / self.CELL))
        for cx in range(cx0, cx1 + 1):
            for cy in range(cy0, cy1 + 1):
                for abbr, a, b in self.grid.get((cx, cy), ()):
                    # point-segment distance in a local flat projection (miles)
                    ax, ay = (a[0] - x) * kx * 69.0, (a[1] - y) * 69.0
                    bx, by = (b[0] - x) * kx * 69.0, (b[1] - y) * 69.0
                    dx, dy = bx - ax, by - ay
                    L = dx * dx + dy * dy
                    t = 0 if L == 0 else max(0, min(1, -(ax * dx + ay * dy) / L))
                    d = math.hypot(ax + t * dx, ay + t * dy)
                    if d <= radius_mi and d < out.get(abbr, 1e9):
                        out[abbr] = d
        return out


def sample_states(path, cum, states) -> list[tuple[float, str | None, str]]:
    """Every SAMPLE_MILES along the line: (line_distance, home_state, label).

    label is the home state, or "A/B" when another state's boundary is within
    BORDER_MILES (the trail runs along a state line).
    """
    idx = EdgeIndex(states)
    samples = []
    i = 0
    d = 0.0
    total = cum[-1]
    while d <= total:
        while i < len(cum) - 2 and cum[i + 1] < d:
            i += 1
        seg = cum[i + 1] - cum[i]
        t = (d - cum[i]) / seg if seg else 0
        pt = (path[i][0] + t * (path[i + 1][0] - path[i][0]),
              path[i][1] + t * (path[i + 1][1] - path[i][1]))
        home = next((s["abbr"] for s in states
                     if s["bbox"][0] <= pt[0] <= s["bbox"][2] and s["bbox"][1] <= pt[1] <= s["bbox"][3]
                     and _in_rings(s["rings"], *pt)), None)
        near = idx.near_states(pt, BORDER_MILES)
        others = sorted(a for a in near if a != home)
        if home and others:
            label = "/".join(sorted([home, others[0]], key=_south_to_north))
        else:
            label = home or (others[0] if others else "?")
        samples.append((d, home, label))
        d += SAMPLE_MILES
    return samples


def find_crossings(samples) -> dict[str, float]:
    """Line distance of the first switch of home state A -> B, keyed "A>B"."""
    out = {}
    prev = None
    for d, home, _ in samples:
        if home and prev and home != prev[1]:
            key = f"{prev[1]}>{home}"
            out.setdefault(key, (prev[0] + d) / 2)
        if home:
            prev = (d, home)
    return out


def state_runs(samples, knots) -> list[dict]:
    """Collapse samples into state / border runs in mile-marker terms."""
    labels = [(to_mile(knots, d), label) for d, _, label in samples]
    homes = [(to_mile(knots, d), home) for d, home, _ in samples]

    def switch_point(lo, hi, to_state):
        """Mile where the home state first becomes to_state within [lo, hi]."""
        prev = lo
        for m, h in homes:
            if lo <= m <= hi:
                if h == to_state:
                    return (prev + m) / 2  # same convention as find_crossings
                prev = m
        return (lo + hi) / 2

    # Collapse to runs; drop border blips shorter than 0.5 mi (road crossings
    # near a corner, etc.) by merging them into the surrounding run.
    runs = []
    for m, lab in labels:
        if runs and runs[-1]["state"] == lab:
            runs[-1]["to"] = m
        else:
            if runs:
                runs[-1]["to"] = m
            runs.append({"state": lab, "from": m, "to": m})
    runs[-1]["to"] = TRAIL_LENGTH
    changed = True
    while changed:
        changed = False
        for k in range(1, len(runs) - 1):
            r = runs[k]
            if r["to"] - r["from"] < 0.5 and runs[k - 1]["state"] == runs[k + 1]["state"]:
                runs[k - 1]["to"] = runs[k + 1]["to"]
                del runs[k:k + 2]
                changed = True
                break
    # A short border run is just the trail crossing a state line: split it
    # where the trail actually enters the next state.
    for k in range(len(runs)):
        r = runs[k]
        if "/" in r["state"] and r["to"] - r["from"] < 2.0 and 0 < k < len(runs) - 1:
            mid = switch_point(r["from"], r["to"], runs[k + 1]["state"])
            p = k - 1
            while p > 0 and runs[p].get("drop"):
                p -= 1
            runs[p]["to"] = mid
            runs[k + 1]["from"] = mid
            r["drop"] = True
    merged = []
    for r in runs:
        if r.get("drop"):
            continue
        if merged and merged[-1]["state"] == r["state"]:
            merged[-1]["to"] = r["to"]
        else:
            merged.append(r)
    for r in merged:
        r["from"], r["to"] = round(r["from"], 2), round(r["to"], 2)
    return merged


_ORDER = ["GA", "NC", "TN", "VA", "WV", "MD", "PA", "NJ", "NY", "CT", "MA", "VT", "NH", "ME"]


def _south_to_north(abbr: str) -> int:
    return _ORDER.index(abbr) if abbr in _ORDER else 99


# ------------------------------------------------------------- simplifying

def simplify(points, tol):
    """Douglas-Peucker (iterative). points: list of (x, y, ...)."""
    n = len(points)
    keep = [False] * n
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        s, e = stack.pop()
        ax, ay = points[s][0], points[s][1]
        bx, by = points[e][0], points[e][1]
        dx, dy = bx - ax, by - ay
        L = math.hypot(dx, dy)
        best, bi = -1.0, -1
        for i in range(s + 1, e):
            px, py = points[i][0], points[i][1]
            d = abs(dy * px - dx * py + bx * ay - by * ax) / L if L else math.hypot(px - ax, py - ay)
            if d > best:
                best, bi = d, i
        if best > tol:
            keep[bi] = True
            stack += [(s, bi), (bi, e)]
    return [p for p, k in zip(points, keep) if k]


# -------------------------------------------------------------------- main

def prepare(ref_dir: Path = REF_DIR) -> dict:
    parts = load_parts(ref_dir)
    path, gaps = chain(parts)
    cum = cumulative(path)
    samples = sample_states(path, cum, load_states(ref_dir))
    crossings = find_crossings(samples)
    knots = mile_scale(path, cum, crossings)
    runs = state_runs(samples, knots)

    DERIVED.mkdir(parents=True, exist_ok=True)
    (DERIVED / "crossings.json").write_text(json.dumps(
        {k: round(v, 3) for k, v in crossings.items()}, indent=1))
    (DERIVED / "at_line.json").write_text(json.dumps(
        {"coords": [[round(x, 6), round(y, 6)] for x, y in path],
         "line_miles": [round(c, 4) for c in cum]}))

    web = simplify([(x, y, to_mile(knots, c)) for (x, y), c in zip(path, cum)], SIMPLIFY_DEG)
    SITE_DATA.mkdir(parents=True, exist_ok=True)
    (SITE_DATA / "trail.json").write_text(json.dumps(
        {"trail_length": TRAIL_LENGTH,
         "coords": [[round(x, 5), round(y, 5), round(m, 2)] for x, y, m in web]},
        separators=(",", ":")))
    (SITE_DATA / "state_runs.json").write_text(json.dumps(runs, indent=1))

    big = sorted(gaps, reverse=True)[:8]
    return {
        "parts": len(parts),
        "vertices": len(path),
        "gps_line_miles": round(cum[-1], 1),
        "start": path[0], "end": path[-1],
        "largest_gaps_mi": [round(g, 3) for g in big],
        "gaps_over_0.1mi": sum(1 for g in gaps if g > 0.1),
        "web_vertices": len(web),
        "anchors": len(knots) - 2,
        "crossings": {k: round(to_mile(knots, v), 1) for k, v in crossings.items()},
        "state_runs": len(runs),
    }


class TrailIndex:
    """Snap coordinates to the measured trail line -> (mile marker, miles off trail).

    Uses the full-resolution line from prepare-trail (data/derived/at_line.json)
    and the same calibration as the map, so snapped mile markers agree with
    the spreadsheet's.
    """
    CELL = 0.01

    def __init__(self):
        line = json.loads((DERIVED / "at_line.json").read_text())
        self.path, self.cum = line["coords"], line["line_miles"]
        self.knots = mile_scale(self.path, self.cum)
        self.grid = defaultdict(list)
        for i, (x, y) in enumerate(self.path):
            self.grid[(int(math.floor(x / self.CELL)), int(math.floor(y / self.CELL)))].append(i)

    def snap(self, lon: float, lat: float, max_rings: int = 3):
        """Nearest trail point within ~max_rings cells (≈0.7 mi each); None if farther."""
        cx, cy = int(math.floor(lon / self.CELL)), int(math.floor(lat / self.CELL))
        k = math.cos(math.radians(lat))
        best = None  # (squared planar distance in degrees, index)
        path = self.path
        for r in range(max_rings + 1):
            for dx in range(-r, r + 1):
                for dy in range(-r, r + 1):
                    if max(abs(dx), abs(dy)) != r:
                        continue
                    for i in self.grid.get((cx + dx, cy + dy), ()):
                        px, py = path[i]
                        d2 = ((px - lon) * k) ** 2 + (py - lat) ** 2
                        if best is None or d2 < best[0]:
                            best = (d2, i)
            # anything in ring r+1 is at least r cells away
            if best is not None and math.sqrt(best[0]) < r * self.CELL * k:
                break
        if best is None:
            return None
        i = best[1]
        return to_mile(self.knots, self.cum[i]), hav((lon, lat), path[i])


def locate(mile: float):
    """Coordinate of a mile marker on the full-resolution line (for checks)."""
    return locate_many([mile])[0]


def locate_many(miles: list[float]) -> list[tuple[float, float]]:
    """(lon, lat) of each mile marker, loading the line once."""
    line = json.loads((DERIVED / "at_line.json").read_text())
    path, cum = line["coords"], line["line_miles"]
    knots = mile_scale(path, cum)
    return [_locate(path, cum, knots, m) for m in miles]


def _locate(path, cum, knots, mile: float):
    # invert the piecewise-linear scale
    for (d0, m0), (d1, m1) in zip(knots, knots[1:]):
        if mile <= m1:
            d = d0 + (d1 - d0) * ((mile - m0) / (m1 - m0) if m1 > m0 else 0)
            break
    else:
        d = cum[-1]
    lo, hi = 0, len(cum) - 1
    while lo < hi:
        mid = (lo + hi) // 2
        if cum[mid] < d:
            lo = mid + 1
        else:
            hi = mid
    return path[lo]
