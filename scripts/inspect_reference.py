"""Quick look at the downloaded reference files (run from the project root)."""
import collections
import json
import sys
from pathlib import Path

ref = Path(sys.argv[1] if len(sys.argv) > 1 else "data sources/reference")

feats = []
for p in sorted(ref.glob("at_centerline_*.geojson")):
    d = json.loads(p.read_text())
    print(p.name, "features:", len(d.get("features", [])),
          "exceededTransferLimit:", d.get("exceededTransferLimit"),
          "keys:", [k for k in d if k != "features"])
    feats += d.get("features", [])

print("total segments:", len(feats))
print("crs:", json.loads(sorted(ref.glob("at_centerline_*.geojson"))[0].read_text()).get("crs"))
print("first coords:", feats[0]["geometry"]["coordinates"][:2])
print("geometry types:", collections.Counter(f["geometry"]["type"] for f in feats if f.get("geometry")))
print("no geometry:", sum(1 for f in feats if not f.get("geometry")))
print("status:", collections.Counter(f["properties"].get("Status") for f in feats))
print("names (top 10):", collections.Counter(f["properties"].get("Name") for f in feats).most_common(10))
ft = sum(f["properties"].get("Length_Ft") or 0 for f in feats)
print(f"sum Length_Ft: {ft:,.0f} ft = {ft / 5280:,.1f} mi")
verts = sum(len(line) for f in feats if f.get("geometry")
            for line in ([f["geometry"]["coordinates"]] if f["geometry"]["type"] == "LineString"
                         else f["geometry"]["coordinates"]))
print("vertices:", verts)

s = json.loads((ref / "states.geojson").read_text())
print("states:", sorted(f["properties"]["STUSAB"] for f in s["features"]))
