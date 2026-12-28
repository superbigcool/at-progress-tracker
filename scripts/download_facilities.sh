#!/bin/sh
# Named places along the A.T. from the NPS Appalachian National Scenic Trail
# facilities service (public domain): trailhead parking, shelters, campsites.
# Used to name where each section and day starts and ends.
set -eu
cd "$(dirname "$0")/.."
OUT="data sources/reference"
mkdir -p "$OUT"
FAC="https://services1.arcgis.com/fBc8EJBxQRMcHlei/ArcGIS/rest/services/ANST_Facilities/FeatureServer"

for pair in parking:2 shelters:4 campsites:1; do
  name=${pair%%:*}
  layer=${pair##*:}
  echo "NPS A.T. $name..."
  curl -fsS -o "$OUT/$name.geojson" -G "$FAC/$layer/query" \
    --data-urlencode "where=1=1" \
    --data-urlencode "outFields=Name,Status,State" \
    --data-urlencode "outSR=4326" \
    --data-urlencode "resultRecordCount=2000" \
    --data-urlencode "f=geojson"
done
