"""Load the fuel price CSV into the database, attaching a coordinate to each stop."""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.db import transaction

from ..models import FuelStation
from .gazetteer import US_STATES, Gazetteer, normalize_place
from .stations import reset_station_index


@dataclass
class ImportReport:
    rows: int = 0
    non_us_rows: int = 0
    invalid_rows: int = 0
    duplicate_rows: int = 0
    loaded: int = 0
    by_source: dict[str, int] = field(default_factory=dict)
    not_geocoded: list[str] = field(default_factory=list)


def load_overrides(path: Path) -> dict[tuple[str, str], tuple[float, float]]:
    if not path.exists():
        return {}
    with open(path, newline="", encoding="utf-8") as fh:
        return {
            (normalize_place(r["city"]), r["state"].strip()): (float(r["lat"]), float(r["lon"]))
            for r in csv.DictReader(fh)
        }


def import_stations(csv_path: Path, gazetteer: Gazetteer, overrides_path: Path) -> ImportReport:
    """Replace all FuelStation rows with the contents of ``csv_path``.

    * Canadian rows are skipped: the planner only routes within the USA.
    * The same OPIS truck stop can appear several times (one row per fuel
      rack); we keep its cheapest price, since that is what a driver can buy.
    """
    report = ImportReport()
    overrides = load_overrides(overrides_path)
    best: dict[int, dict] = {}

    with open(csv_path, newline="", encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            report.rows += 1
            state = (row.get("State") or "").strip().upper()
            if state not in US_STATES:
                report.non_us_rows += 1
                continue
            try:
                opis_id = int(row["OPIS Truckstop ID"])
                price = Decimal(row["Retail Price"].strip())
            except (KeyError, ValueError, InvalidOperation):
                report.invalid_rows += 1
                continue
            if price <= 0:
                report.invalid_rows += 1
                continue
            if opis_id in best:
                report.duplicate_rows += 1
                if price >= best[opis_id]["price"]:
                    continue
            rack = (row.get("Rack ID") or "").strip()
            best[opis_id] = {
                "opis_id": opis_id,
                "name": row["Truckstop Name"].strip(),
                "address": row["Address"].strip(),
                "city": row["City"].strip(),
                "state": state,
                "rack_id": int(rack) if rack.isdigit() else None,
                "price": price,
            }

    stations = []
    for data in best.values():
        key = (normalize_place(data["city"]), data["state"])
        if key in overrides:
            (lat, lon), source = overrides[key], FuelStation.GeocodeSource.OVERRIDE
        elif place := gazetteer.by_key.get(key):
            lat, lon, source = place.lat, place.lon, place.kind
        else:
            report.not_geocoded.append(f"{data['city']}, {data['state']}")
            continue
        stations.append(FuelStation(**data, latitude=lat, longitude=lon, geocode_source=source))
        report.by_source[source] = report.by_source.get(source, 0) + 1

    with transaction.atomic():
        FuelStation.objects.all().delete()
        FuelStation.objects.bulk_create(stations, batch_size=1000)
    report.loaded = len(stations)
    reset_station_index()
    return report
