"""One-off: geocode truck-stop towns that are not in the Census gazetteer.

About 3% of the price list's towns are unincorporated communities that the
Census does not publish (e.g. "Breezewood, PA"). This script looks them up once
with OpenStreetMap Nominatim (1 request/second, per its usage policy) and saves
the result to data/geocode_overrides.csv, which is committed. The API itself
never calls Nominatim for stations.

Usage:  python scripts/geocode_missing.py
"""

from __future__ import annotations

import csv
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fuel_route.services.gazetteer import (  # noqa: E402
    STATE_NAMES,
    US_STATES,
    load_gazetteer,
    normalize_place,
)

CSV_PATH = ROOT / "data" / "fuel-prices-for-be-assessment.csv"
GAZETTEER = ROOT / "data" / "us_places.csv.gz"
OUTPUT = ROOT / "data" / "geocode_overrides.csv"
NOMINATIM = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "fuel-route-planner-dataprep/1.0"


def nominatim(params: dict) -> list:
    url = NOMINATIM + "?" + urllib.parse.urlencode({**params, "format": "jsonv2", "limit": 1, "countrycodes": "us"})
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(5):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.load(resp)
        except (urllib.error.URLError, TimeoutError) as exc:
            if attempt == 4:
                raise
            print(f"  retry after {exc}", file=sys.stderr)
            time.sleep(5 * (attempt + 1))
    return []


def main() -> None:
    gaz = load_gazetteer(str(GAZETTEER))
    missing: dict[tuple[str, str], str] = {}
    with open(CSV_PATH, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            city, state = row["City"].strip(), row["State"].strip()
            if state in US_STATES and gaz.lookup(city, state) is None:
                missing.setdefault((normalize_place(city), state), city)

    print(f"{len(missing)} towns to geocode", file=sys.stderr)
    results = []
    for (_key, state), city in sorted(missing.items(), key=lambda kv: (kv[0][1], kv[1])):
        hits = nominatim({"city": city, "state": STATE_NAMES[state]})
        time.sleep(1.1)
        if not hits:
            hits = nominatim({"q": f"{city}, {STATE_NAMES[state]}"})
            time.sleep(1.1)
        if hits:
            results.append((city, state, float(hits[0]["lat"]), float(hits[0]["lon"]), "nominatim"))
            print(f"  ok   {city}, {state}", file=sys.stderr)
        else:
            print(f"  MISS {city}, {state}", file=sys.stderr)

    with open(OUTPUT, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["city", "state", "lat", "lon", "source"])
        for city, state, lat, lon, source in results:
            writer.writerow([city, state, f"{lat:.6f}", f"{lon:.6f}", source])
    print(f"wrote {len(results)} overrides to {OUTPUT.relative_to(ROOT)}", file=sys.stderr)


if __name__ == "__main__":
    main()
