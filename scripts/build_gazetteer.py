"""Build data/us_places.csv.gz from the US Census Bureau 2024 Gazetteer files.

The Census Gazetteer is public domain. We keep only what we need: a normalised
lookup key, a display name, the state and the internal point (lat/lon) of every
incorporated place, census-designated place, county subdivision and ZIP code
tabulation area.

Usage:  python scripts/build_gazetteer.py
"""

from __future__ import annotations

import csv
import gzip
import io
import re
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fuel_route.services.gazetteer import US_STATES, normalize_place  # noqa: E402

BASE = "https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2024_Gazetteer/"
SOURCES = [  # (file, kind) in priority order
    ("2024_Gaz_place_national.zip", "place"),
    ("2024_Gaz_cousubs_national.zip", "cousub"),
]
ZCTA = "2024_Gaz_zcta_national.zip"
OUTPUT = ROOT / "data" / "us_places.csv.gz"

DISPLAY_SUFFIX = re.compile(
    r"\s+(city and borough|consolidated government.*|unified government.*|metropolitan government.*|"
    r"urban county.*|municipality|city|town|village|borough|CDP|charter township|township|"
    r"plantation|gore|grant|location|purchase|CCD|comunidad|zona urbana|unorganized territory|"
    r"census subarea|precinct|district|reservation)$",
    re.IGNORECASE,
)


def fetch_rows(filename: str):
    print(f"downloading {filename} ...", file=sys.stderr)
    with urllib.request.urlopen(BASE + filename, timeout=120) as resp:
        archive = zipfile.ZipFile(io.BytesIO(resp.read()))
    with archive.open(archive.namelist()[0]) as fh:
        reader = csv.reader(io.TextIOWrapper(fh, encoding="latin-1"), delimiter="\t")
        header = [h.strip() for h in next(reader)]
        for row in reader:
            yield dict(zip(header, (c.strip() for c in row)))


def display_name(name: str) -> str:
    name = re.sub(r"\s*\(.*?\)", "", name)
    return DISPLAY_SUFFIX.sub("", DISPLAY_SUFFIX.sub("", name)).strip()


def main() -> None:
    seen: set[tuple[str, str]] = set()
    rows: list[tuple[str, str, str, str, float, float]] = []
    aliases: list[tuple[str, str, str, str, float, float]] = []

    for filename, kind in SOURCES:
        for rec in fetch_rows(filename):
            state = rec["USPS"]
            if state not in US_STATES:
                continue
            key = normalize_place(rec["NAME"])
            if not key or (key, state) in seen:
                continue
            seen.add((key, state))
            lat, lon = float(rec["INTPTLAT"]), float(rec["INTPTLONG"])
            name = display_name(rec["NAME"])
            rows.append((kind, state, key, name, lat, lon))
            # Consolidated city-counties: "Nashville-Davidson", "Macon-Bibb County".
            if "-" in name:
                head = name.split("-")[0].strip()
                aliases.append(("alias", state, normalize_place(head), head, lat, lon))

    for alias in aliases:
        if (alias[2], alias[1]) not in seen:
            seen.add((alias[2], alias[1]))
            rows.append(alias)

    for rec in fetch_rows(ZCTA):
        rows.append(("zip", "", rec["GEOID"], rec["GEOID"], float(rec["INTPTLAT"]), float(rec["INTPTLONG"])))

    with gzip.open(OUTPUT, "wt", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["kind", "state", "key", "name", "lat", "lon"])
        for kind, state, key, name, lat, lon in rows:
            writer.writerow([kind, state, key, name, f"{lat:.6f}", f"{lon:.6f}"])
    print(f"wrote {len(rows)} rows to {OUTPUT.relative_to(ROOT)}", file=sys.stderr)


if __name__ == "__main__":
    main()
