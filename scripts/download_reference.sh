#!/bin/sh
# Download the public reference data the map needs into "data sources/reference/".
#   1. Official A.T. centerline, NPS Appalachian National Scenic Trail feature
#      service (public domain). About 3,000 segments, fetched in pages of 2,000.
#   2. Boundaries of the 14 A.T. states, US Census TIGERweb, lightly
#      simplified (~50 m).
#   3. NPS trailhead parking, shelters and campsites (download_facilities.sh).
# Re-run any time to refresh the data.
set -eu
cd "$(dirname "$0")/.."
OUT="data sources/reference"
mkdir -p "$OUT"

AT="https://services1.arcgis.com/fBc8EJBxQRMcHlei/ArcGIS/rest/services/ANST_Centerline/FeatureServer/0/query"
for offset in 0 2000 4000; do
  echo "A.T. centerline, segments from $offset..."
  curl -fsS -o "$OUT/at_centerline_$offset.geojson" \
    "$AT?where=1%3D1&outFields=OBJECTID,Status,Name,Length_Ft&outSR=4326&orderByFields=OBJECTID&resultOffset=$offset&resultRecordCount=2000&f=geojson"
done

echo "State boundaries..."
STATES="'GA','NC','TN','VA','WV','MD','PA','NJ','NY','CT','MA','VT','NH','ME'"
curl -fsS -o "$OUT/states.geojson" -G \
  "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/State_County/MapServer/0/query" \
  --data-urlencode "where=STUSAB IN ($STATES)" \
  --data-urlencode "outFields=NAME,STUSAB" \
  --data-urlencode "outSR=4326" \
  --data-urlencode "maxAllowableOffset=0.0005" \
  --data-urlencode "f=geojson"

sh scripts/download_facilities.sh   # trailhead parking, shelters, campsites

ls -lh "$OUT"
echo
echo "Next: python3 scripts/fetch_elevation.py   (whole-trail elevation, ~2 minutes)"
