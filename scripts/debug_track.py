"""Print hop and elevation diagnostics for one GPX file (pattern match on name)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tracker.importers import gpx  # noqa: E402

folder = Path(__file__).resolve().parent.parent / "data sources" / "farout data"
path = sorted(folder.glob(sys.argv[1] + "*.gpx"))[0]
pts = gpx.read_points(path)
walked = gpx.foot_segments(pts)
print(path.name, len(pts), "points")
hops = []
for i, ((a, b), ok) in enumerate(zip(zip(pts, pts[1:]), walked)):
    d = gpx._hav(a[0], a[1], b[0], b[1])
    dt = (b[3] - a[3]).total_seconds()
    hops.append((d, dt, ok, i))
big = sorted((h for h in hops if h[2]), reverse=True)[:8]
print("largest walked hops (mi, s, idx):", [(round(d, 3), int(dt), i) for d, dt, ok, i in big])
print("walked mi:", round(sum(h[0] for h in hops if h[2]), 1), " dropped mi:", round(sum(h[0] for h in hops if not h[2]), 1))
eles = [p[2] for p in pts if p[2] is not None]
print("ele min/max m:", min(eles), max(eles))
jumps = [round(eles[i + 1] - eles[i], 1) for i in range(len(eles) - 1)]
print("largest ele jumps between fixes (m):", sorted(jumps, key=abs, reverse=True)[:12])
print("sample eles every 100:", [round(e) for e in eles[::100]])
