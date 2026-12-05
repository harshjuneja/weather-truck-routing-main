"""Small geometry helpers (no third-party imports, easy to unit test)."""
import bisect
import math

EARTH_RADIUS_MILES = 3958.8


def haversine_miles(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = p2 - p1
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlambda / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * math.asin(math.sqrt(a))


def cumulative_miles(coords):
    """coords: [(lat, lon), ...] -> running distance in miles at every vertex."""
    cum = [0.0]
    for (lat1, lon1), (lat2, lon2) in zip(coords, coords[1:]):
        cum.append(cum[-1] + haversine_miles(lat1, lon1, lat2, lon2))
    return cum


def point_at_mile(coords, cum, mile):
    """Interpolate the (lat, lon) located `mile` miles along the polyline."""
    if mile <= 0:
        return coords[0]
    if mile >= cum[-1]:
        return coords[-1]
    i = bisect.bisect_left(cum, mile)
    seg = cum[i] - cum[i - 1]
    t = (mile - cum[i - 1]) / seg if seg else 0.0
    (lat1, lon1), (lat2, lon2) = coords[i - 1], coords[i]
    return (lat1 + (lat2 - lat1) * t, lon1 + (lon2 - lon1) * t)


def perpendicular_offsets(lat, lon, ahead_lat, ahead_lon, degrees):
    """Two points either side of (lat, lon), perpendicular to the direction of
    travel towards (ahead_lat, ahead_lon). Used for the heatmap corridor and
    for generating detour via-points."""
    k = math.cos(math.radians(lat)) or 1e-6
    dx = (ahead_lon - lon) * k
    dy = ahead_lat - lat
    norm = math.hypot(dx, dy)
    if norm == 0:
        return []
    px, py = -dy / norm, dx / norm
    return [
        (lat + py * degrees, lon + px * degrees / k),
        (lat - py * degrees, lon - px * degrees / k),
    ]
