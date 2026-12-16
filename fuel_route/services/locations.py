"""Turn a user's ``start`` / ``finish`` text into a US coordinate.

Accepted forms, tried in this order, all offline:

* ``"40.7128,-74.0060"``          latitude,longitude
* ``"10001"``                      5-digit ZIP code
* ``"Chicago, IL"`` / ``"Chicago, Illinois"`` / ``"Chicago IL"``
* ``"Amarillo"``                   city alone, if the name is unique in the US

Only if none of these match, and the fallback is enabled, is OpenStreetMap
Nominatim asked (restricted to the USA). That costs one extra external call,
which the API response reports.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

import requests
from django.conf import settings
from django.core.cache import cache

from .gazetteer import STATE_NAMES, load_gazetteer, normalize_state

_LATLON = re.compile(r"^\s*(-?\d{1,2}(?:\.\d+)?)\s*,\s*(-?\d{1,3}(?:\.\d+)?)\s*$")
_ZIP = re.compile(r"^\s*(\d{5})(?:-\d{4})?\s*$")

# Every point in the 50 states is within ~22 miles of a Census place or ZIP
# centroid; Toronto, Montreal and Monterrey are 32+ miles away. Cities right
# on the border (Windsor, Tijuana) cannot be told apart this way and pass.
MAX_MILES_FROM_US_PLACE = 25.0


# Regions that are clearly not in the USA: rejected up front, so a fuzzy
# geocoder match (e.g. a "Toronto Street" in Indiana) can never slip through.
_NON_US_REGIONS = {
    "ab", "bc", "mb", "nb", "nl", "ns", "nt", "nu", "on", "pe", "qc", "sk", "yt",
    "alberta", "british columbia", "manitoba", "new brunswick", "newfoundland", "nova scotia",
    "ontario", "quebec", "saskatchewan", "yukon", "canada", "mexico", "mx",
}


class LocationError(Exception):
    """The input could not be resolved to a location in the USA."""


@dataclass(frozen=True)
class Location:
    query: str
    label: str
    lat: float
    lon: float
    source: str  # coordinates | zip | census | nominatim

    @property
    def latlon(self) -> tuple[float, float]:
        return (self.lat, self.lon)

    def as_dict(self) -> dict:
        return {"query": self.query, "resolved": self.label, "lat": round(self.lat, 6),
                "lon": round(self.lon, 6), "source": self.source}


def in_usa(lat: float, lon: float) -> bool:
    return load_gazetteer().miles_to_nearest_place(lat, lon) <= MAX_MILES_FROM_US_PLACE


class LocationResolver:
    def __init__(self, session=None):
        self.session = session
        self.calls = 0  # external geocoding calls made

    def resolve(self, text: str) -> Location:
        text = (text or "").strip()
        if not text:
            raise LocationError("Location is empty.")
        if "," in text and text.rsplit(",", 1)[1].strip(" .").lower() in _NON_US_REGIONS:
            raise LocationError(f"'{text}' is outside the USA.")

        loc = self._offline(text)
        if loc is None and settings.FUEL_ROUTE["GEOCODER_FALLBACK"]:
            loc = self._nominatim(text)
        if loc is None:
            raise LocationError(
                f"Could not find '{text}' in the USA. Try 'City, ST', a ZIP code or 'lat,lon'."
            )
        if not in_usa(loc.lat, loc.lon):
            raise LocationError(f"'{text}' is outside the USA.")
        return loc

    # -- offline ---------------------------------------------------------
    def _offline(self, text: str) -> Location | None:
        if m := _LATLON.match(text):
            lat, lon = float(m.group(1)), float(m.group(2))
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise LocationError(f"'{text}' is not a valid latitude,longitude.")
            return Location(text, f"{lat:.5f},{lon:.5f}", lat, lon, "coordinates")

        gaz = load_gazetteer()
        if m := _ZIP.match(text):
            place = gaz.by_zip.get(m.group(1))
            return Location(text, f"ZIP {place.name}", place.lat, place.lon, "zip") if place else None

        for city, state in self._city_state_candidates(text):
            place = gaz.lookup(city, state)
            if place:
                return Location(text, f"{place.name}, {place.state}", place.lat, place.lon, "census")

        # City with no state: accept only if unambiguous.
        matches = gaz.lookup_anywhere(text.rstrip(", "))
        if len({m.state for m in matches}) == 1:
            place = matches[0]
            return Location(text, f"{place.name}, {place.state}", place.lat, place.lon, "census")
        return None

    @staticmethod
    def _city_state_candidates(text: str):
        cleaned = re.sub(r",?\s*(usa|us|united states( of america)?)\.?$", "", text, flags=re.I).strip()
        if "," in cleaned:
            city, _, rest = cleaned.partition(",")
            state = normalize_state(rest.split(",")[0])
            if state:
                yield city.strip(), state
            return
        words = cleaned.split()
        for n in (1, 2, 3):  # "Salt Lake City UT", "Albany New York", "Washington District of Columbia"
            if len(words) > n:
                state = normalize_state(" ".join(words[-n:]))
                if state:
                    yield " ".join(words[:-n]), state

    # -- online fallback ---------------------------------------------------
    def _nominatim(self, text: str) -> Location | None:
        key = "geocode:" + hashlib.sha1(text.lower().encode()).hexdigest()
        hit = cache.get(key)
        if hit is not None:
            return Location(text, hit["label"], hit["lat"], hit["lon"], "nominatim") if hit else None

        conf = settings.FUEL_ROUTE
        session = self.session or requests.Session()
        self.calls += 1
        try:
            resp = session.get(
                conf["NOMINATIM_URL"],
                params={"q": text, "format": "jsonv2", "limit": 1, "countrycodes": "us", "addressdetails": 1},
                headers={"User-Agent": conf["USER_AGENT"]},
                timeout=conf["HTTP_TIMEOUT_SECONDS"],
            )
            resp.raise_for_status()
            results = resp.json()
        except (requests.RequestException, ValueError):
            return None

        if not results:
            cache.set(key, {}, conf["ROUTE_CACHE_SECONDS"])
            return None
        best = results[0]
        address = best.get("address", {})
        town = address.get("city") or address.get("town") or address.get("village") or best.get("name", text)
        state_name = address.get("state", "")
        state = next((code for code, name in STATE_NAMES.items() if name == state_name), state_name)
        label = f"{town}, {state}" if state else town
        data = {"label": label, "lat": float(best["lat"]), "lon": float(best["lon"])}
        cache.set(key, data, conf["ROUTE_CACHE_SECONDS"])
        return Location(text, label, data["lat"], data["lon"], "nominatim")
