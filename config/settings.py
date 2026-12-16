"""Django settings for the fuel route planner.

Everything that differs between environments is read from environment
variables; the defaults are safe for local development.
"""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def env_bool(name: str, default: bool) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-insecure-key-change-me")
DEBUG = env_bool("DJANGO_DEBUG", True)
ALLOWED_HOSTS = [h.strip() for h in os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "fuel_route",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": os.environ.get("SQLITE_PATH", BASE_DIR / "db.sqlite3"),
    }
}

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
        "LOCATION": os.environ.get("CACHE_DIR", BASE_DIR / ".cache"),
        "OPTIONS": {"MAX_ENTRIES": 5000},
    }
}

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
        "rest_framework.renderers.BrowsableAPIRenderer",
    ],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser", "rest_framework.parsers.FormParser"],
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"],
    "UNAUTHENTICATED_USER": None,
}

FUEL_ROUTE = {
    # Vehicle
    "MAX_RANGE_MILES": float(os.environ.get("MAX_RANGE_MILES", 500)),
    "MPG": float(os.environ.get("MPG", 10)),
    # Station search
    "CORRIDOR_MILES": float(os.environ.get("CORRIDOR_MILES", 10)),
    "START_WINDOW_MILES": float(os.environ.get("START_WINDOW_MILES", 15)),
    # A stop must save at least this many dollars to be worth the driver's time.
    "STOP_PENALTY_USD": float(os.environ.get("STOP_PENALTY_USD", 5)),
    # External services (both free, no API key)
    "OSRM_BASE_URL": os.environ.get("OSRM_BASE_URL", "https://router.project-osrm.org"),
    "NOMINATIM_URL": os.environ.get("NOMINATIM_URL", "https://nominatim.openstreetmap.org/search"),
    "GEOCODER_FALLBACK": env_bool("GEOCODER_FALLBACK", True),
    "USER_AGENT": os.environ.get("HTTP_USER_AGENT", "fuel-route-planner/1.0"),
    "HTTP_TIMEOUT_SECONDS": float(os.environ.get("HTTP_TIMEOUT_SECONDS", 20)),
    "ROUTE_CACHE_SECONDS": int(os.environ.get("ROUTE_CACHE_SECONDS", 7 * 24 * 3600)),
    # Data
    "FUEL_PRICES_CSV": BASE_DIR / "data" / "fuel-prices-for-be-assessment.csv",
    "GAZETTEER_PATH": BASE_DIR / "data" / "us_places.csv.gz",
    "GEOCODE_OVERRIDES_CSV": BASE_DIR / "data" / "geocode_overrides.csv",
    # Output
    "MAP_SIMPLIFY_TOLERANCE_DEG": 0.0005,
}

# OpenStreetMap's tile servers require a Referer header; Django's default
# "same-origin" policy strips it on cross-origin requests and tiles get a 403.
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
