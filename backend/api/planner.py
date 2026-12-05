"""Business logic: build route options, score weather risk, recommend a route.

The work is split so weather can come from either place:
* server side  -> plan_trip() / build_heatmap() download the forecast themselves
* browser side -> routes_only() gives checkpoints, the browser downloads the
  forecast (so every visitor uses their own weather quota), then assess_trip() /
  heatmap_from_series() apply the risk rules and the recommendation.
"""
from datetime import datetime, timedelta, timezone

from .geo import cumulative_miles, perpendicular_offsets, point_at_mile
from .risk import (
    Checkpoint,
    Risk,
    assess_checkpoint,
    checkpoint_miles,
    ranking_key,
    recommend,
    summarize_route,
)
from .services import ServiceError, fetch_weather, geocode, get_routes, weather_at

MAX_DISPLAY_POINTS = 1500
CRITERIA = ["No Travel miles", "Severe miles", "High miles", "average risk score", "travel time (hours)"]


# --------------------------------------------------------------------------- helpers
def _decimate(coords, limit=MAX_DISPLAY_POINTS):
    """Thin out the polyline so the browser draws it quickly."""
    if len(coords) > limit:
        step = len(coords) / limit
        coords = [coords[int(i * step)] for i in range(limit)] + [coords[-1]]
    return [[round(lat, 5), round(lon, 5)] for lat, lon in coords]


def _explain(summaries):
    order = sorted(range(len(summaries)), key=lambda i: ranking_key(summaries[i]))
    if len(order) == 1:
        return "Only one route was available."
    best, second = order[0], order[1]
    kb, ks = ranking_key(summaries[best]), ranking_key(summaries[second])
    for name, a, b in zip(CRITERIA, kb, ks):
        if a != b:
            return f"Route {best + 1} is best on {name}: {a} vs {b} for Route {second + 1}."
    return f"Route {best + 1} ties on every criterion, so the first one was chosen."


def corridor_points(routes, spacing_miles=30, lateral_degrees=0.15, cap=70):
    """Grid of points along (and slightly beside) every route for the heatmap."""
    seen = {}
    for r in routes:
        cum, total = r["cum"], r["cum"][-1]
        step = max(spacing_miles, total / 25)
        mile = 0.0
        while mile <= total:
            lat, lon = point_at_mile(r["coords"], cum, mile)
            ahead = point_at_mile(r["coords"], cum, min(mile + 2, total))
            pts = [(lat, lon)] + perpendicular_offsets(lat, lon, ahead[0], ahead[1], lateral_degrees)
            for p in pts:
                seen.setdefault((round(p[0], 1), round(p[1], 1)), p)
            mile += step
    pts = list(seen.values())
    if len(pts) > cap:
        stride = len(pts) / cap
        pts = [pts[int(i * stride)] for i in range(cap)]
    return [[round(lat, 4), round(lon, 4)] for lat, lon in pts]


def parse_series(raw):
    """Clean weather series sent by the browser (nulls -> 0)."""
    if not isinstance(raw, list) or not 1 <= len(raw) <= 1000:
        raise ServiceError("'series' must be a list of weather series.", 400)
    out = []
    try:
        for s in raw:
            out.append(
                {k: [float(v) if v is not None else 0.0 for v in (s.get(k) or [])] for k in ("wind", "rain", "snow")}
            )
    except (AttributeError, TypeError, ValueError) as exc:
        raise ServiceError("Malformed weather series.", 400) from exc
    return out


# --------------------------------------------------------------------------- routes
def _prepare(origin_text, destination_text, departure):
    """Geocode, get routes, place checkpoints and compute their ETAs (no weather yet)."""
    warnings = []
    now = datetime.now(timezone.utc)
    if departure < now:
        warnings.append("Departure was in the past, so the current time was used instead.")
        departure = now

    origin = geocode(origin_text)
    destination = geocode(destination_text)
    routes = get_routes((origin["lat"], origin["lon"]), (destination["lat"], destination["lon"]))
    if not routes:
        raise ServiceError("No drivable route was found between those places.", 404)
    if any(r["distance_miles"] < 0.5 for r in routes):
        raise ServiceError("Origin and destination are too close together.", 400)
    if len(routes) < 3:
        warnings.append(f"Only {len(routes)} distinct route(s) could be found for this trip.")

    for r in routes:
        r["cum"] = cumulative_miles(r["coords"])
        scale = r["cum"][-1] / r["distance_miles"]
        r["checkpoints"] = []
        for mile in checkpoint_miles(r["distance_miles"]):
            lat, lon = point_at_mile(r["coords"], r["cum"], mile * scale)
            eta = departure + timedelta(hours=r["duration_hours"] * mile / r["distance_miles"])
            r["checkpoints"].append((mile, lat, lon, eta))
    return origin, destination, departure, routes, warnings


def _route_json(n, r, departure):
    return {
        "id": n,
        "distance_miles": round(r["distance_miles"], 1),
        "duration_hours": round(r["duration_hours"], 2),
        "arrival": (departure + timedelta(hours=r["duration_hours"])).isoformat(),
        "geometry": _decimate(r["coords"]),
        "tags": [],
    }


def _add_tags(routes_json):
    fastest = min(range(len(routes_json)), key=lambda i: routes_json[i]["duration_hours"])
    shortest = min(range(len(routes_json)), key=lambda i: routes_json[i]["distance_miles"])
    routes_json[fastest]["tags"].append("Fastest")
    if shortest != fastest:
        routes_json[shortest]["tags"].append("Shortest")


# --------------------------------------------------------------------------- risk
def _assess(routes, series, base, load_lb):
    """routes: [{distance_miles, duration_hours, checkpoints:[(mile, lat, lon, eta)]}]
    series: weather per checkpoint, flattened in route order."""
    idx = 0
    results, summaries = [], []
    for r in routes:
        cps, cps_json = [], []
        for mile, lat, lon, eta in r["checkpoints"]:
            if idx >= len(series):
                raise ServiceError("Weather data does not match the checkpoints.", 400)
            wind, rain, snow = weather_at(series[idx], base, eta)
            idx += 1
            risk = assess_checkpoint(wind, rain, snow, load_lb)
            cps.append(Checkpoint(mile, eta, wind, rain, snow, risk))
            cps_json.append(
                {
                    "mile": round(mile, 1),
                    "lat": round(lat, 5),
                    "lon": round(lon, 5),
                    "eta": eta.isoformat(),
                    "wind_mph": round(wind, 1),
                    "rain_in_hr": round(rain, 3),
                    "snow_in_hr": round(snow, 3),
                    "risk": int(risk),
                    "risk_label": risk.name.replace("_", " ").title(),
                }
            )
        summary = summarize_route(cps, r["distance_miles"], r["duration_hours"])
        summaries.append(summary)
        results.append(
            {
                "checkpoints": cps_json,
                "summary": {
                    "miles_by_level": [round(summary.miles(level), 1) for level in Risk],
                    "avg_risk": round(summary.avg_risk, 2),
                    "worst": max(c["risk"] for c in cps_json),
                },
            }
        )
    return results, recommend(summaries), _explain(summaries)


# --------------------------------------------------------------------------- public API
def plan_trip(origin_text, destination_text, departure, load_lb):
    """All-in-one, weather downloaded by the server."""
    origin, destination, departure, routes, warnings = _prepare(origin_text, destination_text, departure)
    flat = [(lat, lon) for r in routes for _, lat, lon, _ in r["checkpoints"]]
    end = departure + timedelta(hours=max(r["duration_hours"] for r in routes) + 2)
    series, base = fetch_weather(flat, departure, end)
    assessed, best, reason = _assess(routes, series, base, load_lb)

    out = []
    for n, r in enumerate(routes):
        item = _route_json(n, r, departure)
        item.update(assessed[n])
        out.append(item)
    _add_tags(out)
    return {
        "origin": origin,
        "destination": destination,
        "departure": departure.isoformat(),
        "load_lb": load_lb,
        "routes": out,
        "recommended": best,
        "reason": reason,
        "corridor_points": corridor_points(routes),
        "warnings": warnings,
    }


def routes_only(origin_text, destination_text, departure):
    """Step 1 of the browser-weather flow: routes + checkpoint positions/ETAs."""
    origin, destination, departure, routes, warnings = _prepare(origin_text, destination_text, departure)
    out = []
    for n, r in enumerate(routes):
        item = _route_json(n, r, departure)
        item["checkpoints"] = [
            {"mile": round(m, 2), "lat": round(lat, 5), "lon": round(lon, 5), "eta": eta.isoformat()}
            for m, lat, lon, eta in r["checkpoints"]
        ]
        out.append(item)
    _add_tags(out)
    return {
        "origin": origin,
        "destination": destination,
        "departure": departure.isoformat(),
        "routes": out,
        "corridor_points": corridor_points(routes),
        "warnings": warnings,
    }


def assess_trip(routes, series, base, load_lb):
    """Step 2 of the browser-weather flow: apply risk rules + recommendation."""
    results, best, reason = _assess(routes, series, base, load_lb)
    return {"routes": results, "recommended": best, "reason": reason}


def heatmap_from_series(points, series, base, start, load_lb, hours=48):
    """Risk level (0-4) for every corridor point for each hour 0..48 after `start`."""
    if len(series) != len(points):
        raise ServiceError("Weather data does not match the heatmap points.", 400)
    start = max(start, datetime.now(timezone.utc))
    frames = []
    for h in range(hours + 1):
        t = start + timedelta(hours=h)
        frames.append([int(assess_checkpoint(*weather_at(s, base, t), load_lb)) for s in series])
    return {"start": start.isoformat(), "points": [list(p) for p in points], "frames": frames}


def build_heatmap(points, departure, load_lb, hours=48):
    """Heatmap with weather downloaded by the server."""
    start = max(departure, datetime.now(timezone.utc))
    series, base = fetch_weather([tuple(p) for p in points], start, start + timedelta(hours=hours))
    return heatmap_from_series(points, series, base, start, load_lb, hours)
