import json
import logging
from datetime import datetime, timezone
from functools import wraps

from django.http import JsonResponse
from django.views.decorators.http import require_http_methods

from .planner import (
    assess_trip,
    build_heatmap,
    heatmap_from_series,
    parse_series,
    plan_trip,
    routes_only,
)
from .services import ServiceError

log = logging.getLogger(__name__)


def api_endpoint(methods):
    """Turn a function that returns a dict into a JSON view with error handling."""

    def decorator(fn):
        @require_http_methods(methods)
        @wraps(fn)
        def wrapper(request):
            try:
                return JsonResponse(fn(request))
            except ServiceError as exc:
                return JsonResponse({"error": str(exc)}, status=exc.status)
            except Exception:  # noqa: BLE001 - last-resort safety net
                log.exception("Unhandled error")
                return JsonResponse({"error": "Unexpected server error."}, status=500)

        return wrapper

    return decorator


def _body(request):
    try:
        data = json.loads(request.body or b"{}")
    except ValueError as exc:
        raise ServiceError("Request body must be valid JSON.", 400) from exc
    if not isinstance(data, dict):
        raise ServiceError("Request body must be a JSON object.", 400)
    return data


def _departure(value):
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise ServiceError("Departure must be an ISO date-time.", 400) from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _load(value):
    try:
        load = float(value)
    except (TypeError, ValueError) as exc:
        raise ServiceError("Load weight must be a number (lb).", 400) from exc
    if not 0 <= load <= 120_000:
        raise ServiceError("Load weight must be between 0 and 120,000 lb.", 400)
    return load


@api_endpoint(["GET"])
def health(request):
    return {"status": "ok"}


@api_endpoint(["POST"])
def plan(request):
    data = _body(request)
    origin = str(data.get("origin", "")).strip()
    destination = str(data.get("destination", "")).strip()
    if not origin or not destination:
        raise ServiceError("Origin and destination are required.", 400)
    return plan_trip(origin, destination, _departure(data.get("departure")), _load(data.get("load_lb")))


@api_endpoint(["POST"])
def heatmap(request):
    data = _body(request)
    points = data.get("points")
    if not isinstance(points, list) or not 1 <= len(points) <= 400:
        raise ServiceError("'points' must be a list of 1-400 [lat, lon] pairs.", 400)
    try:
        clean = [(float(p[0]), float(p[1])) for p in points]
    except (TypeError, ValueError, IndexError) as exc:
        raise ServiceError("Every point must be a [lat, lon] pair.", 400) from exc
    return build_heatmap(clean, _departure(data.get("departure")), _load(data.get("load_lb")))


def _points(data):
    points = data.get("points")
    if not isinstance(points, list) or not 1 <= len(points) <= 400:
        raise ServiceError("'points' must be a list of 1-400 [lat, lon] pairs.", 400)
    try:
        return [(float(p[0]), float(p[1])) for p in points]
    except (TypeError, ValueError, IndexError) as exc:
        raise ServiceError("Every point must be a [lat, lon] pair.", 400) from exc


# ---- browser-weather flow: the browser downloads the forecast itself ----------
@api_endpoint(["POST"])
def routes(request):
    data = _body(request)
    origin = str(data.get("origin", "")).strip()
    destination = str(data.get("destination", "")).strip()
    if not origin or not destination:
        raise ServiceError("Origin and destination are required.", 400)
    return routes_only(origin, destination, _departure(data.get("departure")))


@api_endpoint(["POST"])
def assess(request):
    data = _body(request)
    raw_routes = data.get("routes")
    if not isinstance(raw_routes, list) or not 1 <= len(raw_routes) <= 5:
        raise ServiceError("'routes' must be a list of 1-5 routes.", 400)
    try:
        parsed = [
            {
                "distance_miles": float(r["distance_miles"]),
                "duration_hours": float(r["duration_hours"]),
                "checkpoints": [
                    (float(c["mile"]), float(c["lat"]), float(c["lon"]), _departure(c["eta"]))
                    for c in r["checkpoints"]
                ],
            }
            for r in raw_routes
        ]
    except (KeyError, TypeError, ValueError) as exc:
        raise ServiceError("Malformed routes.", 400) from exc
    return assess_trip(parsed, parse_series(data.get("series")), _departure(data.get("base")), _load(data.get("load_lb")))


@api_endpoint(["POST"])
def heatmap_assess(request):
    data = _body(request)
    return heatmap_from_series(
        _points(data),
        parse_series(data.get("series")),
        _departure(data.get("base")),
        _departure(data.get("start")),
        _load(data.get("load_lb")),
    )
