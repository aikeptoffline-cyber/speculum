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
# After a failed fetch (offline, NWS down), wait this long before trying again,
# so requests don't each stall on the network.
_RETRY_SECONDS = 5 * 60
_cache: dict = {"at": 0.0, "data": None}


def _location() -> tuple[float, float] | None:
    try:
        settings = tomllib.loads((get_config_dir() / "speculum.toml").read_text())
        location = settings["location"]
        return float(location["latitude"]), float(location["longitude"])
    except (OSError, ValueError, KeyError, TypeError):  # missing or malformed: no location
        return None


def current_weather() -> dict | None:
    """Return {place, temperature, unit, summary, is_day}, or None.

    None means no location is set or NWS can't be reached. Cached for 15
    minutes (NWS updates hourly forecasts about once an hour); a failure is
    remembered for 5 minutes.
    """
    location = _location()
    if location is None:
        return None
    # Keyed by location so a new location from setup shows up right away.
    max_age = _CACHE_SECONDS if _cache["data"] is not None else _RETRY_SECONDS
    if _cache.get("location") == location and time.time() - _cache["at"] < max_age:
        return _cache["data"]
    lat, lon = location
    try:
        with httpx.Client(headers=_HEADERS, timeout=5.0) as client:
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
    except (httpx.HTTPError, KeyError, IndexError, ValueError):
        data = None
    _cache.update(at=time.time(), data=data, location=location)
    return data
