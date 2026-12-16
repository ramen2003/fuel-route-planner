from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from fuel_route.services.gazetteer import load_gazetteer
from fuel_route.services.importer import import_stations


class Command(BaseCommand):
    help = "Load the fuel price CSV into the database (idempotent; replaces existing rows)."

    def add_arguments(self, parser):
        parser.add_argument("--csv", default=str(settings.FUEL_ROUTE["FUEL_PRICES_CSV"]),
                            help="Path to the fuel prices CSV")

    def handle(self, *args, **options):
        report = import_stations(
            Path(options["csv"]),
            load_gazetteer(),
            Path(settings.FUEL_ROUTE["GEOCODE_OVERRIDES_CSV"]),
        )
        self.stdout.write(
            f"Read {report.rows} rows: skipped {report.non_us_rows} outside the USA, "
            f"{report.invalid_rows} invalid, merged {report.duplicate_rows} duplicate prices."
        )
        sources = ", ".join(f"{k}={v}" for k, v in sorted(report.by_source.items()))
        self.stdout.write(self.style.SUCCESS(f"Loaded {report.loaded} truck stops ({sources})."))
        if report.not_geocoded:
            self.stdout.write(self.style.WARNING(
                f"{len(report.not_geocoded)} truck stops skipped, town not found: "
                + "; ".join(sorted(set(report.not_geocoded))[:20])
            ))
