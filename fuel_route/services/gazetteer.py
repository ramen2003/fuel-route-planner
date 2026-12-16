"""Offline US place lookup built from the US Census Bureau Gazetteer files.

Used for two things:

* giving every truck stop in the price list a coordinate (the CSV only has
  city + state), done once at import time, and
* resolving the API's ``start`` / ``finish`` inputs without spending calls on
  an external geocoder.

The data file (``data/us_places.csv.gz``) is produced by
``scripts/build_gazetteer.py`` from public-domain Census data.
"""

from __future__ import annotations

import csv
import gzip
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
from django.conf import settings
from scipy.spatial import cKDTree

from .geo import chord_to_miles, to_unit_vectors

STATE_NAMES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon",
    "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota",
    "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia",
    "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
}
US_STATES = frozenset(STATE_NAMES)
_STATE_BY_NAME = {name.lower(): code for code, name in STATE_NAMES.items()}
_STATE_BY_NAME.update({"washington dc": "DC", "d c": "DC", "dc": "DC"})

# Census names carry a legal/statistical suffix ("Abilene city", "Abanda CDP").
_SUFFIX = re.compile(
    r"\s+(city and borough|consolidated government.*|unified government.*|"
    r"metropolitan government.*|urban county.*|municipality|city|town|village|borough|cdp|"
    r"charter township|township|plantation|gore|grant|location|purchase|ccd|comunidad|"
    r"zona urbana|unorganized territory|census subarea|precinct|district|reservation)$"
)
_ABBREVIATIONS = [
    (r"\bsaint\b", "st"), (r"\bsainte\b", "ste"), (r"\bfort\b", "ft"), (r"\bmount\b", "mt"),
    (r"\bmountain\b", "mtn"), (r"\bnorth\b", "n"), (r"\bsouth\b", "s"), (r"\beast\b", "e"),
    (r"\bwest\b", "w"), (r"\bjunction\b", "jct"), (r"\bcenter\b", "ctr"),
    (r"\bheights\b", "hts"), (r"\bsprings\b", "spgs"), (r"\bspring\b", "spg"),
]


def normalize_place(name: str) -> str:
    """Normalise a place name so 'St. Louis city' and 'Saint Louis' match."""
    s = re.sub(r"\(.*?\)", "", name.lower()).strip()
    for _ in range(2):
        s = _SUFFIX.sub("", s).strip()
    s = s.replace("&", " and ")
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    for pattern, repl in _ABBREVIATIONS:
        s = re.sub(pattern, repl, s)
    return s.replace(" ", "")


def normalize_state(value: str) -> str | None:
    value = value.strip().strip(".")
    if value.upper() in US_STATES:
        return value.upper()
    cleaned = re.sub(r"[^a-z ]", " ", value.lower())
    return _STATE_BY_NAME.get(re.sub(r"\s+", " ", cleaned).strip())


@dataclass(frozen=True)
class Place:
    name: str
    state: str
    lat: float
    lon: float
    kind: str  # place | cousub | zip | alias


@dataclass(frozen=True, eq=False)  # hashed by identity so it can key a cache
class Gazetteer:
    by_key: dict[tuple[str, str], Place]  # (normalized name, state) -> Place
    by_name: dict[str, list[Place]]  # normalized name -> places in any state
    by_zip: dict[str, Place]

    def lookup(self, city: str, state: str) -> Place | None:
        return self.by_key.get((normalize_place(city), state))

    def lookup_anywhere(self, city: str) -> list[Place]:
        return self.by_name.get(normalize_place(city), [])

    def miles_to_nearest_place(self, lat: float, lon: float) -> float:
        """Distance to the closest US place / county subdivision / ZIP centroid."""
        dist, _ = _place_tree(self).query(to_unit_vectors([lat], [lon]))
        return float(chord_to_miles(dist[0]))


@lru_cache(maxsize=4)
def _place_tree(gaz: "Gazetteer") -> cKDTree:
    pts = np.array([(p.lat, p.lon) for p in gaz.by_key.values()] + [(p.lat, p.lon) for p in gaz.by_zip.values()])
    return cKDTree(to_unit_vectors(pts[:, 0], pts[:, 1]))


def gazetteer_path() -> Path:
    return Path(settings.FUEL_ROUTE["GAZETTEER_PATH"])


@lru_cache(maxsize=1)
def load_gazetteer(path: str | None = None) -> Gazetteer:
    by_key: dict[tuple[str, str], Place] = {}
    by_name: dict[str, list[Place]] = {}
    by_zip: dict[str, Place] = {}
    with gzip.open(path or gazetteer_path(), "rt", encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            place = Place(row["name"], row["state"], float(row["lat"]), float(row["lon"]), row["kind"])
            if place.kind == "zip":
                by_zip[place.name] = place
                continue
            # Rows are written best-first (place > cousub > alias); keep the first.
            key = (row["key"], place.state)
            if key not in by_key:
                by_key[key] = place
                by_name.setdefault(row["key"], []).append(place)
    return Gazetteer(by_key, by_name, by_zip)
