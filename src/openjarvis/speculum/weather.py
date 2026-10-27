"""Current weather for the mirror, from the US National Weather Service.

NWS data is public domain and free for commercial use, with no API key.
The location comes from ~/.openjarvis/speculum.toml (later written by the
phone app):

    [location]
    label = "Coconut Creek, FL 33073"
    latitude = 26.2987
    longitude = -80.1826
"""

from __future__ import annotations

import time
import tomllib

import httpx

from openjarvis.core.paths import get_config_dir

# NWS asks every client to identify itself.
_HEADERS = {"User-Agent": "Speculum smart mirror", "Accept": "application/geo+json"}
_CACHE_SECONDS = 15 * 60
_cache: dict = {"at": 0.0, "data": None}


def _location() -> tuple[float, float] | None:
    path = get_config_dir() / "speculum.toml"
    if not path.exists():
        return None
    location = tomllib.loads(path.read_text()).get("location", {})
    if "latitude" not in location or "longitude" not in location:
        return None
    return float(location["latitude"]), float(location["longitude"])


def current_weather() -> dict | None:
    """Return {place, temperature, unit, summary, is_day}, or None without a location.

    Cached for 15 minutes; NWS updates hourly forecasts about once an hour.
    """
    location = _location()
    if location is None:
        return None
    # Keyed by location so a new location from setup shows up right away.
    if (
        _cache["data"] is not None
        and _cache.get("location") == location
        and time.time() - _cache["at"] < _CACHE_SECONDS
    ):
        return _cache["data"]
    lat, lon = location
    with httpx.Client(headers=_HEADERS, timeout=10.0) as client:
        point = client.get(f"https://api.weather.gov/points/{lat:.4f},{lon:.4f}")
        point.raise_for_status()
        props = point.json()["properties"]
        place = props["relativeLocation"]["properties"]
        hourly = client.get(props["forecastHourly"])
        hourly.raise_for_status()
        now = hourly.json()["properties"]["periods"][0]
    data = {
        "place": f"{place['city']}, {place['state']}",
        "temperature": now["temperature"],
        "unit": now["temperatureUnit"],
        "summary": now["shortForecast"],
        "is_day": now["isDaytime"],
    }
    _cache.update(at=time.time(), data=data, location=location)
    return data
