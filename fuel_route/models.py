from django.db import models


class FuelStation(models.Model):
    """One truck stop from the price list, with a coordinate attached on import."""

    class GeocodeSource(models.TextChoices):
        CENSUS_PLACE = "place", "Census place"
        CENSUS_COUSUB = "cousub", "Census county subdivision"
        CENSUS_ALIAS = "alias", "Census consolidated city"
        OVERRIDE = "override", "Manual override (Nominatim, one-off)"

    opis_id = models.PositiveIntegerField(unique=True, help_text="OPIS Truckstop ID")
    name = models.CharField(max_length=128)
    address = models.CharField(max_length=255)
    city = models.CharField(max_length=64)
    state = models.CharField(max_length=2, db_index=True)
    rack_id = models.PositiveIntegerField(null=True, blank=True)
    price = models.DecimalField(max_digits=10, decimal_places=8, help_text="Retail price, USD per gallon")
    latitude = models.FloatField()
    longitude = models.FloatField()
    geocode_source = models.CharField(max_length=16, choices=GeocodeSource.choices)

    class Meta:
        ordering = ["state", "city", "name"]

    def __str__(self) -> str:
        return f"{self.name} ({self.city}, {self.state}) ${self.price:.3f}"
