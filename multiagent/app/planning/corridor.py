"""Corridor discovery: things worth stopping for *along the drive*.

The planner already knew about temples in a straight-line radius around the
primary temple. That misses the most useful case for a pilgrim: a place that
is not near the temple and not near home, but sits close to the road you are
already driving. This module answers "what can I see on the way?" from live
OpenStreetMap data, for ANY origin/temple pair — nothing here is specific to
Telangana, Sanghi or Hyderabad.

How it works
------------
1. Ask OSRM for the route *with geometry* between two points (origin -> temple,
   or temple -> origin for the way back).
2. Walk that polyline and take points every `corridor_sample_km`, so a 200 km
   drive is sampled ~20 times rather than 2000. Both endpoints are skipped
   because the temple and the origin are already in the plan.
3. Query Overpass once per sample point for a small set of POI classes.
4. Deduplicate by OSM id, then keep only POIs whose perpendicular distance to
   the polyline is inside `corridor_detour_km` — this is what makes them
   "on the way" rather than merely "in the region".
5. Score by (how small the detour is) and (whether the POI has a name), and
   return evidence-bearing dicts the timeline can render.

Everything is fail-open: no OSRM, no Overpass, a timeout, or a malformed
response returns an empty list and the itinerary is generated exactly as it
would have been. Discovery can never fail a plan.

Attribution: OpenStreetMap contributors (ODbL), OSRM (BSD).
"""

from __future__ import annotations

import json
import math
import urllib.parse
import urllib.request

import logging

from app.core.config import settings

logger = logging.getLogger(__name__)

# POI classes worth a pilgrim's stop. Order is the tie-break preference when
# two candidates are equally close to the road.
_CORRIDOR_KINDS: tuple[str, ...] = ("sight", "historic", "worship", "park")

# Historic=* and tourism=* frequently carry the name in different tags.
_NAME_KEYS = ("name", "name:en", "official_name", "operator", "brand")

# Never surface these: OSM has thousands of anonymous artworks and trees.
_NOISE_TAGS = ("artwork", "information", "bicycle_parking", "waste_basket")


def _request_json(url: str, timeout: float, *, method: str = "GET", body: bytes | None = None) -> dict:
    request = urllib.request.Request(
        url,
        data=body,
        headers={"User-Agent": settings.nominatim_user_agent, "Accept": "application/json"},
        method=method,
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


# --------------------------------------------------------------------------- #
# 1. Route geometry
# --------------------------------------------------------------------------- #
def _haversine(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Straight-line km between (lat, lng) pairs."""
    lat1, lng1 = math.radians(a[0]), math.radians(a[1])
    lat2, lng2 = math.radians(b[0]), math.radians(b[1])
    dlat, dlng = lat2 - lat1, lng2 - lng1
    inner = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlng / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(min(1.0, inner)))


def route_geometry(
    start: tuple[float, float],
    end: tuple[float, float],
) -> list[tuple[float, float]]:
    """Full road polyline (lat, lng) from OSRM, or [] when unavailable.

    OSRM returns GeoJSON with [lng, lat] ordering; we normalise to (lat, lng)
    once here so nothing downstream has to remember it.
    """
    if not settings.osrm_enabled:
        return []
    if _haversine(start, end) < settings.corridor_min_route_km:
        # A short hop has no meaningful corridor; radius search covers it.
        return []
    coords = f"{start[1]},{start[0]};{end[1]},{end[0]}"
    params = urllib.parse.urlencode({"overview": "full", "geometries": "geojson"})
    url = f"{settings.osrm_url.rstrip('/')}/route/v1/driving/{coords}?{params}"
    try:
        payload = _request_json(url, settings.osrm_timeout_s)
        if payload.get("code") != "Ok":
            return []
        polyline = payload["routes"][0]["geometry"]["coordinates"]
        return [(float(lat), float(lng)) for lng, lat in polyline]
    except Exception as exc:  # noqa: BLE001 - discovery is fail-open
        logger.warning("corridor: OSRM geometry unavailable (%s)", exc)
        return []


def sample_points(
    polyline: list[tuple[float, float]],
    every_km: float | None = None,
) -> list[tuple[float, float]]:
    """Points spaced ~every_km along the polyline, excluding both endpoints."""
    if len(polyline) < 2:
        return []
    spacing = every_km if every_km is not None else settings.corridor_sample_km
    if spacing <= 0:
        return []
    # Trim the ends so we never rediscover the origin or the temple itself.
    trim = settings.corridor_endpoint_skip_km
    samples: list[tuple[float, float]] = []
    travelled = 0.0
    next_at = trim
    total = 0.0
    for previous, current in zip(polyline, polyline[1:]):
        step = _haversine(previous, current)
        if step <= 0:
            continue
        while next_at <= travelled + step:
            ratio = (next_at - travelled) / step
            lat = previous[0] + (current[0] - previous[0]) * ratio
            lng = previous[1] + (current[1] - previous[1]) * ratio
            samples.append((lat, lng))
            next_at += spacing
        travelled += step
        total = travelled
    # Drop anything within the trim distance of the far end.
    return [p for p in samples if _haversine(p, polyline[-1]) > trim and total > 2 * trim]


def distance_to_polyline_km(
    point: tuple[float, float],
    polyline: list[tuple[float, float]],
) -> float:
    """Shortest distance from a point to the route polyline, in km.

    Uses point-to-segment projection in a local equirectangular frame, which is
    accurate to well under 1% at these distances and avoids a geodesic lib.
    """
    if not polyline:
        return float("inf")
    if len(polyline) == 1:
        return _haversine(point, polyline[0])
    lat0 = math.radians(point[0])
    kx = math.cos(lat0) * 111.320  # km per degree of longitude at this latitude
    ky = 110.574  # km per degree of latitude

    px, py = point[1] * kx, point[0] * ky
    best = float("inf")
    for (alat, alng), (blat, blng) in zip(polyline, polyline[1:]):
        ax, ay = alng * kx, alat * ky
        bx, by = blng * kx, blat * ky
        dx, dy = bx - ax, by - ay
        seg_sq = dx * dx + dy * dy
        if seg_sq <= 1e-12:
            dist = math.hypot(px - ax, py - ay)
        else:
            t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg_sq))
            dist = math.hypot(px - (ax + t * dx), py - (ay + t * dy))
        if dist < best:
            best = dist
    return best


# --------------------------------------------------------------------------- #
# 2. POIs around a point
# --------------------------------------------------------------------------- #
def _overpass_corridor(
    points: list[tuple[float, float]],
    radius_m: int,
    kinds: tuple[str, ...],
) -> list[dict]:
    """All POIs of the given kinds near *any* sample point, in ONE request.

    Overpass rate-limits aggressively (HTTP 429) and answers route-wide regex
    sweeps with 502, so this deliberately sends a single union query made of
    exact tag=value matches against a handful of `around:` circles. One request
    per route instead of one per point is the difference between working and
    being throttled off the service.
    """
    from app.agents.accommodation import _OVERPASS_EXACT

    if not points:
        return []
    pairs = [pair for kind in kinds for pair in _OVERPASS_EXACT[kind]]
    clauses = [
        f'nwr["{key}"="{value}"](around:{radius_m},{lat:.5f},{lng:.5f});'
        for lat, lng in points
        for key, value in pairs
    ]
    query = (
        "[out:json][timeout:25];"
        f"({''.join(clauses)});"
        f"out tags center {settings.corridor_max_per_query * max(1, len(points))};"
    )
    urls = [u.strip() for u in settings.overpass_urls.split(",") if u.strip()]
    for base in urls:
        try:
            payload = _request_json(
                base,
                # A route sweep is heavier than one radius lookup, so it gets
                # its own (longer) budget than overpass_timeout_s.
                settings.corridor_overpass_timeout_s,
                method="POST",
                body=urllib.parse.urlencode({"data": query}).encode("utf-8"),
            )
            return list(payload.get("elements") or [])
        except Exception as exc:  # noqa: BLE001 - try the next mirror
            logger.warning("corridor: overpass mirror failed (%s): %s", base, exc)
    return []


def _name_of(tags: dict) -> str:
    for key in _NAME_KEYS:
        value = str(tags.get(key) or "").strip()
        if value:
            return value
    return ""


def _kind_of(tags: dict) -> str:
    for kind, key in (
        ("historic", "historic"),
        ("park", "leisure"),
        ("worship", "amenity"),
    ):
        if tags.get(key):
            return kind
    if tags.get("tourism"):
        return "sight"
    return "sight"


def discover_corridor(
    legs: list[dict],
    *,
    exclude_names: set[str] | None = None,
) -> list[dict]:
    """POIs along one or more driving legs, deduplicated and scored.

    `legs` is a list of {"from": (lat,lng), "to": (lat,lng), "label": str}.
    Returns evidence dicts sorted most-worth-a-stop first. Empty on any failure.
    """
    if not settings.corridor_enabled:
        return []

    exclude = {n.strip().lower() for n in (exclude_names or set()) if n}
    radius_m = int(settings.corridor_detour_km * 1000)

    # 1-2. Geometry once per leg, then sample points across all of them.
    #      The geometries are reused in step 4 for the detour test.
    geometries: list[list[tuple[float, float]]] = []
    sampled: list[tuple[tuple[float, float], str]] = []
    for leg in legs:
        geometry = route_geometry(leg["from"], leg["to"])
        if not geometry:
            continue
        geometries.append(geometry)
        for point in sample_points(geometry):
            sampled.append((point, leg.get("label", "")))
    if not sampled or not geometries:
        return []

    # 3. ONE Overpass request for the whole corridor (see _overpass_corridor).
    found: list[dict] = []
    for element in _overpass_corridor(
        [point for point, _ in sampled], radius_m, _CORRIDOR_KINDS
    ):
        tags = element.get("tags") or {}
        if any(str(tags.get(k, "")).strip() for k in _NOISE_TAGS):
            continue
        name = _name_of(tags)
        if not name:
            continue  # an unnamed POI is not a stop you can plan
        centre = element.get("center") or {}
        lat = centre.get("lat", element.get("lat"))
        lng = centre.get("lon", element.get("lon"))
        if lat is None or lng is None:
            continue
        found.append(
            {
                "osm_id": f"{element.get('type')}/{element.get('id')}",
                "name": name,
                "kind": _kind_of(tags),
                "lat": float(lat),
                "lng": float(lng),
                "tags": tags,
            }
        )

    # 4. Keep only what is genuinely near the road, and dedupe by OSM id.
    #    Distance is measured against the *whole* corridor, not the nearest
    #    sample, so a POI just outside one sample's radius still counts when
    #    the road itself passes closer.
    best: dict[str, dict] = {}
    for poi in found:
        if poi["name"].strip().lower() in exclude:
            continue
        if not geometries:
            continue
        detour = min(
            distance_to_polyline_km((poi["lat"], poi["lng"]), geometry)
            for geometry in geometries
        )
        if detour > settings.corridor_detour_km:
            continue
        existing = best.get(poi["osm_id"])
        if existing is None or detour < existing["detour_km"]:
            best[poi["osm_id"]] = {**poi, "detour_km": round(detour, 2)}

    # 5. Score: close to the road wins; allow a little credit for a stated
    #    wikipedia/wikidata link, which usually means a documented site.
    items = list(best.values())
    for item in items:
        documented = 1 if (item["tags"].get("wikidata") or item["tags"].get("wikipedia")) else 0
        item["score"] = round(100 - item["detour_km"] * 6 + documented * 5, 2)
    items.sort(key=lambda item: (-item["score"], item["name"]))

    return items[: settings.corridor_max_stops]


def to_attraction(item: dict, primary_name: str) -> dict:
    """Shape a corridor POI like an attraction entry the UI already renders."""
    tags = item.get("tags") or {}
    query = urllib.parse.quote(f"{item['name']}, {primary_name}")
    return {
        "id": item["osm_id"],
        "name": item["name"],
        "url": f"https://www.google.com/maps/search/?api=1&query={query}",
        # No opening hours in OSM for most of these, so it must never become a
        # timed stop — same contract the radius search uses.
        "classification": "optional",
        "reason": "along_route",
        "detour_km": item["detour_km"],
        "corridor_kind": item["kind"],
        "source": "openstreetmap",
        "verification": "osm_live",
        "score": item["score"],
    }
