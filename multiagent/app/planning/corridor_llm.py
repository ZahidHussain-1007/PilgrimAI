"""LLM fallback for corridor discovery.

OpenStreetMap is the source of truth for "what is on this road", but the public
Overpass instances are frequently at capacity and answer 502. When that happens
the itinerary should not silently lose the entire on-the-way section.

So discovery runs in two tiers:

  Tier 1  Live OpenStreetMap sweep of the sampled route  (corridor.py)
  Tier 2  This module: ask the LLM for *well-known, widely documented* places
          between two endpoints, and keep only those whose stated distance from
          the straight-line path is inside the same detour budget.

Tier 2 is deliberately conservative:

* It is a KNOWLEDGE fallback, not a source of record. Every item comes back
  with ``verification = "llm_knowledge"`` and the UI labels it as needing
  confirmation, because these are recalled from a model, not measured.
* It is geometry-gated: a place the model places 40 km off the route is
  dropped, no matter how famous, so "on the way" stays true.
* It cannot invent a timed stop. Like every other corridor item these carry no
  opening hours, so the scheduler never puts them in the timeline.
* Any failure (no API key, 429, bad JSON, timeout) returns an empty list. The
  itinerary is generated exactly as it would have been.
"""

from __future__ import annotations

import logging
import urllib.parse

from app.core.config import settings

logger = logging.getLogger(__name__)

_SCHEMA = {
    "type": "object",
    "properties": {
        "places": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "kind": {
                        "type": "string",
                        "enum": ["temple", "fort", "museum", "viewpoint", "park", "historic", "other"],
                    },
                    "lat": {"type": "number"},
                    "lng": {"type": "number"},
                    "why": {"type": "string"},
                },
                "required": ["name", "kind", "lat", "lng", "why"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["places"],
    "additionalProperties": False,
}

_SYSTEM = (
    "You list well-known visitor attractions that lie between two Indian "
    "locations, for a pilgrimage itinerary. Rules: only include places that are "
    "genuinely documented and open to visitors; give real coordinates accurate "
    "to about 0.05 degrees; never invent a place to fill the list; prefer "
    "temples, forts, museums, viewpoints and parks; at most one entry per place. "
    "If you cannot recall any trustworthy place on this route, return an empty "
    "list. Answer only with the requested JSON."
)


def _haversine(a: tuple[float, float], b: tuple[float, float]) -> float:
    import math

    lat1, lng1 = math.radians(a[0]), math.radians(a[1])
    lat2, lng2 = math.radians(b[0]), math.radians(b[1])
    dlat, dlng = lat2 - lat1, lng2 - lng1
    inner = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlng / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(min(1.0, inner)))


def _distance_to_segment_km(
    point: tuple[float, float],
    a: tuple[float, float],
    b: tuple[float, float],
) -> float:
    """Perpendicular distance from a point to the straight a->b segment, in km."""
    import math

    kx = math.cos(math.radians(point[0])) * 111.320
    ky = 110.574
    px, py = point[1] * kx, point[0] * ky
    ax, ay = a[1] * kx, a[0] * ky
    bx, by = b[1] * kx, b[0] * ky
    dx, dy = bx - ax, by - ay
    seg_sq = dx * dx + dy * dy
    if seg_sq <= 1e-12:
        return _haversine(point, a)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg_sq))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _ask_model(start, end, start_label: str, end_label: str) -> dict:
    """Single LLM call. Isolated so tests can substitute it."""
    from app.services.llm import complete_json

    payload = {
        "from": start_label,
        "to": end_label,
        "from_coordinates": [start[0], start[1]],
        "to_coordinates": [end[0], end[1]],
        "max_results": settings.corridor_llm_max_results,
        "note": (
            "List attractions that a traveller could visit while driving "
            "from 'from' to 'to' without a long detour."
        ),
    }
    return complete_json(
        system=_SYSTEM,
        payload=payload,
        schema_name="corridor_places",
        schema=_SCHEMA,
    )


def discover_via_llm(
    start: tuple[float, float],
    end: tuple[float, float],
    *,
    start_label: str,
    end_label: str,
    exclude_names: set[str] | None = None,
    limit: int | None = None,
) -> list[dict]:
    """Route-relevant places from model knowledge, geometry-gated.

    Returns the same dict shape as ``corridor.to_attraction`` so callers can
    treat both tiers identically. Empty on any failure.
    """
    if not settings.corridor_llm_fallback:
        return []
    if _haversine(start, end) < settings.corridor_min_route_km:
        return []

    try:
        reply = _ask_model(start, end, start_label, end_label)
    except Exception as exc:  # noqa: BLE001 - fallback of a fallback
        logger.warning("corridor: LLM fallback unavailable (%s)", exc)
        return []

    exclude = {n.strip().lower() for n in (exclude_names or set()) if n}
    items: list[dict] = []
    for place in (reply.get("places") or [])[: settings.corridor_llm_max_results]:
        try:
            name = str(place["name"]).strip()
            lat = float(place["lat"])
            lng = float(place["lng"])
        except (KeyError, TypeError, ValueError):
            continue
        if not name or name.lower() in exclude:
            continue
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            continue
        detour = _distance_to_segment_km((lat, lng), start, end)
        if detour > settings.corridor_detour_km:
            continue  # not actually on the way - drop it
        items.append(
            {
                "id": f"llm:{urllib.parse.quote(name)[:60]}",
                "name": name,
                "kind": place.get("kind", "other"),
                "lat": lat,
                "lng": lng,
                "detour_km": round(detour, 2),
                "why": str(place.get("why") or "")[:200],
                # 95 - penalty keeps ordering consistent with the OSM tier,
                # where a smaller detour scores higher.
                "score": round(95 - detour * 6, 2),
            }
        )

    items.sort(key=lambda item: (-item["score"], item["name"]))
    return items[: (limit or settings.corridor_max_stops)]


def to_attraction(item: dict, primary_name: str) -> dict:
    """Shape an LLM-sourced place like the attraction entries the UI renders."""
    query = urllib.parse.quote(f"{item['name']}, {primary_name}")
    return {
        "id": item["id"],
        "name": item["name"],
        "url": f"https://www.google.com/maps/search/?api=1&query={query}",
        "classification": "optional",
        "reason": "along_route",
        "detour_km": item["detour_km"],
        "corridor_kind": item.get("kind", "other"),
        "why": item.get("why", ""),
        "source": "llm_knowledge",
        # Explicit: recalled by a model, not measured on the road.
        "verification": "llm_knowledge",
        "score": item["score"],
    }
