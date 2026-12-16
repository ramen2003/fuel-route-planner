from django.test import SimpleTestCase, override_settings
from django.conf import settings

from fuel_route.services.gazetteer import normalize_place, normalize_state
from fuel_route.services.locations import LocationError, LocationResolver

OFFLINE = {**settings.FUEL_ROUTE, "GEOCODER_FALLBACK": False}


class NormalizeTests(SimpleTestCase):
    def test_census_names_match_everyday_names(self):
        self.assertEqual(normalize_place("St. Louis city"), normalize_place("Saint Louis"))
        self.assertEqual(normalize_place("Fort Worth city"), normalize_place("Ft. Worth"))
        self.assertEqual(normalize_place("Abanda CDP"), "abanda")

    def test_state_names_and_codes(self):
        self.assertEqual(normalize_state("tx"), "TX")
        self.assertEqual(normalize_state("New Mexico"), "NM")
        self.assertIsNone(normalize_state("Ontario"))


@override_settings(FUEL_ROUTE=OFFLINE)
class ResolverTests(SimpleTestCase):
    def setUp(self):
        self.resolver = LocationResolver()

    def test_city_state_forms(self):
        for text in ["Chicago, IL", "Chicago, Illinois", "chicago il", "Chicago, IL, USA"]:
            loc = self.resolver.resolve(text)
            self.assertEqual(loc.label, "Chicago, IL", text)
            self.assertAlmostEqual(loc.lat, 41.88, delta=0.2)

    def test_zip_and_coordinates(self):
        self.assertAlmostEqual(self.resolver.resolve("10001").lat, 40.75, delta=0.05)
        loc = self.resolver.resolve("39.7392, -104.9903")
        self.assertEqual((loc.lat, loc.lon, loc.source), (39.7392, -104.9903, "coordinates"))

    def test_consolidated_city_alias(self):
        self.assertAlmostEqual(self.resolver.resolve("Nashville, TN").lat, 36.17, delta=0.1)

    def test_outside_usa_rejected(self):
        for text in ["43.65,-79.38", "25.67,-100.31", "28.0,-90.0"]:  # Toronto, Monterrey, Gulf of Mexico
            with self.assertRaises(LocationError):
                self.resolver.resolve(text)
        self.assertEqual(self.resolver.resolve("38.5,-116.5").source, "coordinates")  # Nevada desert
        for text in ["Toronto, ON", "Vancouver, British Columbia", "Monterrey, Mexico"]:
            with self.assertRaises(LocationError):
                self.resolver.resolve(text)

    def test_unknown_place_rejected_without_fallback(self):
        with self.assertRaises(LocationError):
            self.resolver.resolve("Atlantis, ZZ")
        self.assertEqual(self.resolver.calls, 0)
