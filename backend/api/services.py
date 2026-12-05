"""Talks to the three free third-party APIs (no API keys needed):

* Nominatim (OpenStreetMap)  -> geocoding
* OSRM public demo server    -> driving routes (+ alternatives)
* Open-Meteo                 -> hourly weather forecast
"""
import os
import re
from datetime import datetime, time, timedelta, timezone

import requests
from django.core.cache import cache

from .geo import haversine_miles, perpendicular_offsets

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
OSRM_URL = "https://router.project-osrm.org/route/v1/driving"
# Optional: a paid Open-Meteo key gives you your own quota instead of the shared free one.
OPEN_METEO_KEY = os.environ.get("OPEN_METEO_API_KEY", "")
OPEN_METEO_URL = (
    "https://customer-api.open-meteo.com/v1/forecast"
    if OPEN_METEO_KEY
    else "https://api.open-meteo.com/v1/forecast"
)

HEADERS = {"User-Agent": "weather-truck-routing-assessment/1.0 (take-home project)"}
TIMEOUT = 25
METERS_PER_MILE = 1609.344

# OSRM's profile is for cars. Trucks are slower, so stretch travel time a bit.
TRUCK_TIME_FACTOR = 1.10

_LAT_LON = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")


class ServiceError(Exception):
    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


def _get_json(url, params, what):
    try:
        resp = requests.get(url, params=params, headers=HEADERS, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise ServiceError(f"{what} service is unreachable ({exc.__class__.__name__}).") from exc
    try:
        data = resp.json()
    except ValueError:
        data = None
    if resp.status_code != 200:
        reason = data.get("reason") if isinstance(data, dict) else None
        if reason and "limit" in reason.lower():
            raise ServiceError(
                f"{what} provider's free request limit was reached. "
                "Please try again later (the limit resets daily)."
            )
        raise ServiceError(f"{what} service error: {reason or resp.status_code}")
    return data


# --------------------------------------------------------------------------- geocoding
def geocode(query):
    query = (query or "").strip()
    if not query:
        raise ServiceError("Location is empty.", 400)

    m = _LAT_LON.match(query)  # allow "41.88,-87.63" for quick testing
    if m:
        lat, lon = float(m.group(1)), float(m.group(2))
        if abs(lat) <= 90 and abs(lon) <= 180:
            return {"name": f"{lat:.4f}, {lon:.4f}", "lat": lat, "lon": lon}

    key = "geo:" + query.lower()
    hit = cache.get(key)
    if hit:
        return hit

    data = _get_json(NOMINATIM_URL, {"q": query, "format": "jsonv2", "limit": 1}, "Geocoding")
    if not data:
        raise ServiceError(f"Could not find a place called '{query}'.", 404)
    result = {"name": data[0]["display_name"], "lat": float(data[0]["lat"]), "lon": float(data[0]["lon"])}
    cache.set(key, result, 60 * 60 * 24)
    return result


# --------------------------------------------------------------------------- routing
def _osrm(waypoints, alternatives):
    path = ";".join(f"{lon},{lat}" for lat, lon in waypoints)
    data = _get_json(
        f"{OSRM_URL}/{path}",
        {"alternatives": alternatives, "overview": "full", "geometries": "geojson", "steps": "false"},
        "Routing",
    )
    if not data or data.get("code") != "Ok":
        return []
    routes = []
    for rt in data["routes"]:
        routes.append(
            {
                "distance_miles": rt["distance"] / METERS_PER_MILE,
                "duration_hours": rt["duration"] / 3600 * TRUCK_TIME_FACTOR,
                "coords": [(lat, lon) for lon, lat in rt["geometry"]["coordinates"]],
            }
        )
    return routes


def _signature(coords, samples=60, precision=1):
    # precision=1 -> ~7 mile grid cells; good enough to tell routes apart
    step = max(1, len(coords) // samples)
    return {(round(lat, precision), round(lon, precision)) for lat, lon in coords[::step]}


def _is_duplicate(route, others, threshold=0.9):
    a = _signature(route["coords"])
    for other in others:
        b = _signature(other["coords"])
        if len(a & b) / max(1, len(a | b)) >= threshold:
            return True
    return False


def get_routes(origin, destination, want=3):
    """Return up to `want` distinct routes.

    OSRM often returns only 1-2 alternatives, so if we get fewer than `want`
    we force extra routes by routing through a via-point pushed sideways from
    the middle of the main route."""
    routes = _osrm([origin, destination], "3")
    if not routes:
        return []

    if len(routes) < want:
        main = routes[0]["coords"]
        mid_lat, mid_lon = main[len(main) // 2]
        straight = haversine_miles(*origin, *destination)
        for fraction in (0.15, 0.3):
            degrees = min(3.0, fraction * straight / 69.0)
            for via in perpendicular_offsets(mid_lat, mid_lon, destination[0], destination[1], degrees):
                if len(routes) >= want:
                    break
                try:
                    extras = _osrm([origin, via, destination], "false")
                except ServiceError:
                    continue
                shortest = min(r["distance_miles"] for r in routes)
                for extra in extras:
                    too_long = extra["distance_miles"] > shortest * 1.6
                    if not too_long and not _is_duplicate(extra, routes):
                        routes.append(extra)
    return routes[:want]


# --------------------------------------------------------------------------- weather
def _clean(values):
    return [float(v) if v is not None else 0.0 for v in (values or [])]


def fetch_weather(points, start, end):
    """Hourly wind (mph), rain (in/hr) and snowfall (in/hr) for many points.

    Returns (series_per_point, base_time). series[i]["wind"][h] is the value
    h hours after base_time (00:00 UTC of the start day). Requests are batched
    and cached for 3 hours."""
    today = datetime.now(timezone.utc).date()
    last_day = today + timedelta(days=15)
    start_date = max(start.date(), today)
    if start_date > last_day:
        raise ServiceError("Forecasts only cover the next 16 days. Choose an earlier departure.", 400)
    end_date = min(max(end.date(), start_date), last_day)
    base = datetime.combine(start_date, time.min, tzinfo=timezone.utc)

    keys = [(round(lat, 1), round(lon, 1)) for lat, lon in points]
    unique = list(dict.fromkeys(keys))

    def cache_key(k):
        return f"wx:{k[0]}:{k[1]}:{start_date}:{end_date}"

    cached = cache.get_many([cache_key(k) for k in unique])
    series = {k: cached[cache_key(k)] for k in unique if cache_key(k) in cached}
    missing = [k for k in unique if k not in series]

    for i in range(0, len(missing), 50):
        chunk = missing[i : i + 50]
        params = {
                "latitude": ",".join(str(k[0]) for k in chunk),
                "longitude": ",".join(str(k[1]) for k in chunk),
                "hourly": "wind_speed_10m,rain,snowfall",
                "wind_speed_unit": "mph",
                "precipitation_unit": "inch",
                "timezone": "GMT",
                "start_date": start_date.isoformat(),
                "end_date": end_date.isoformat(),
        }
        if OPEN_METEO_KEY:
            params["apikey"] = OPEN_METEO_KEY
        data = _get_json(OPEN_METEO_URL, params, "Weather")
        if isinstance(data, dict):  # a single location comes back as an object
            data = [data]
        if not data or len(data) != len(chunk):
            raise ServiceError("Weather service returned an unexpected response.")
        fresh = {}
        for k, item in zip(chunk, data):
            hourly = item.get("hourly") or {}
            fresh[k] = {
                "wind": _clean(hourly.get("wind_speed_10m")),
                "rain": _clean(hourly.get("rain")),
                "snow": _clean(hourly.get("snowfall")),
            }
        series.update(fresh)
        cache.set_many({cache_key(k): v for k, v in fresh.items()}, 60 * 60 * 3)

    return [series[k] for k in keys], base


def weather_at(series, base, when):
    """(wind_mph, rain_in_hr, snow_in_hr) for the forecast hour nearest `when`."""
    n = len(series["wind"])
    if n == 0:
        return 0.0, 0.0, 0.0
    i = round((when - base).total_seconds() / 3600)
    i = min(max(i, 0), n - 1)
    return series["wind"][i], series["rain"][i], series["snow"][i]
