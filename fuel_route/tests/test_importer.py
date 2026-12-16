import csv
import tempfile
from pathlib import Path

from django.test import TestCase

from fuel_route.models import FuelStation
from fuel_route.services.gazetteer import Gazetteer, Place
from fuel_route.services.importer import import_stations

HEADER = ["OPIS Truckstop ID", "Truckstop Name", "Address", "City", "State", "Rack ID", "Retail Price"]


class ImporterTests(TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.csv = self.tmp / "prices.csv"
        with open(self.csv, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(HEADER)
            w.writerow([1, "A", "I-40 EXIT 1", "Amarillo", "TX", 10, "3.50"])
            w.writerow([1, "A", "I-40 EXIT 1", "Amarillo", "TX", 11, "3.20"])  # cheaper duplicate
            w.writerow([2, "B", "HWY 1", "Calgary", "AB", 12, "1.50"])  # Canada
            w.writerow([3, "C", "I-10", "Nowhere", "TX", 13, "3.00"])  # unknown town
            w.writerow([4, "D", "I-80", "Breezewood", "PA", 14, "3.90"])  # from overrides
        self.overrides = self.tmp / "overrides.csv"
        self.overrides.write_text("city,state,lat,lon,source\nBreezewood,PA,40.0,-78.24,nominatim\n")
        place = Place("Amarillo", "TX", 35.2, -101.8, "place")
        self.gaz = Gazetteer({("amarillo", "TX"): place}, {"amarillo": [place]}, {})

    def test_import(self):
        report = import_stations(self.csv, self.gaz, self.overrides)
        self.assertEqual(report.non_us_rows, 1)
        self.assertEqual(report.duplicate_rows, 1)
        self.assertEqual(report.not_geocoded, ["Nowhere, TX"])
        self.assertEqual(report.loaded, 2)
        self.assertEqual(str(FuelStation.objects.get(opis_id=1).price.normalize()), "3.2")
        self.assertEqual(FuelStation.objects.get(opis_id=4).geocode_source, "override")

    def test_import_is_idempotent(self):
        import_stations(self.csv, self.gaz, self.overrides)
        import_stations(self.csv, self.gaz, self.overrides)
        self.assertEqual(FuelStation.objects.count(), 2)
