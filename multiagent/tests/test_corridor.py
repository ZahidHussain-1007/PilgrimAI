"""Corridor discovery: geometry and evidence contracts.

These tests never touch the network. They pin the two things that make the
feature correct for ANY route rather than just the one it was built against:

  1. sampling covers the road at the configured spacing, and never re-emits the
     origin or the temple that is already in the plan;
  2. "on the way" is decided by perpendicular distance to the actual road, so a
     famous place 40 km off the route is rejected no matter how famous.
"""

import math

from app.planning import corridor, corridor_llm

# Hyderabad -> Yadadri, the corridor used in manual checks.
START = (17.3850, 78.4867)
TEMPLE = (17.5886069, 78.9412785)


def _straight_line(points):
    return list(points)


def test_haversine_matches_known_distance():
    km = corridor._haversine(START, TEMPLE)
    # Straight line Hyderabad -> Yadadri is about 53 km.
    assert 50 <= km <= 57, km


def test_sample_points_cover_the_route_and_skip_endpoints():
    geometry = [
        (START[0], START[1]),
        ((START[0] + TEMPLE[0]) / 2, (START[1] + TEMPLE[1]) / 2),
        (TEMPLE[0], TEMPLE[1]),
    ]
    samples = corridor.sample_points(geometry, every_km=15)
    assert samples, "a 53 km route must yield samples"
    # Endpoints are excluded: neither the origin nor the temple is a "stop".
    for point in samples:
        assert corridor._haversine(point, START) > 5
        assert corridor._haversine(point, TEMPLE) > 5


def test_sample_spacing_is_respected():
    geometry = [(0.0, 0.0), (0.0, 1.0)]  # ~111 km east-west on the equator
    samples = corridor.sample_points(geometry, every_km=15)
    assert 5 <= len(samples) <= 9, len(samples)


def test_short_route_yields_no_corridor():
    near = (START[0] + 0.01, START[1] + 0.01)
    assert corridor.sample_points([START, near], every_km=15) == []


def test_detour_distance_is_perpendicular_not_endpoint():
    # A point 0.1 deg north of the midpoint of a straight east-west road.
    road = [(17.0, 78.0), (17.0, 79.0)]
    on_road = (17.0, 78.5)
    off_road = (17.1, 78.5)
    assert corridor.distance_to_polyline_km(on_road, road) < 0.5
    assert 10 < corridor.distance_to_polyline_km(off_road, road) < 12


def test_detour_rejects_far_place_and_accepts_near_place():
    road = [(17.0, 78.0), (17.0, 79.0)]
    near = (17.02, 78.5)
    far = (17.4, 78.5)  # ~44 km off the road
    assert corridor.distance_to_polyline_km(near, road) <= 6
    assert corridor.distance_to_polyline_km(far, road) > 6


def test_to_attraction_marks_reference_only():
    item = {
        "osm_id": "node/1",
        "name": "Some Fort",
        "detour_km": 2.4,
        "kind": "historic",
        "score": 90.0,
        "tags": {},
    }
    shaped = corridor.to_attraction(item, "Primary Temple")
    # Never schedulable: no opening hours means no timed stop.
    assert shaped["classification"] == "optional"
    assert shaped["source"] == "openstreetmap"
    assert shaped["detour_km"] == 2.4
    assert "Primary" in shaped["url"] or "Primary%20Temple" in shaped["url"]


def test_llm_fallback_is_geometry_gated():
    """A place the model puts far off the route must be dropped."""
    # Drive on the equator so the segment maths is exact.
    start, end = (0.0, 78.0), (0.0, 79.0)
    on_route = (0.02, 78.5)     # ~2.2 km off
    way_off = (0.5, 78.5)       # ~55 km off
    assert corridor_llm._distance_to_segment_km(on_route, start, end) < 6
    assert corridor_llm._distance_to_segment_km(way_off, start, end) > 6


def test_llm_fallback_disabled_returns_empty(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "corridor_llm_fallback", False)
    assert (
        corridor_llm.discover_via_llm(
            START, TEMPLE, start_label="Hyderabad", end_label="Yadadri"
        )
        == []
    )


def test_llm_fallback_short_route_returns_empty():
    near = (START[0] + 0.01, START[1] + 0.01)
    assert (
        corridor_llm.discover_via_llm(
            START, near, start_label="A", end_label="B"
        )
        == []
    )


def test_corridor_disabled_returns_empty(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "corridor_enabled", False)
    assert corridor.discover_corridor([{"from": START, "to": TEMPLE}]) == []


def test_llm_fallback_filters_keeps_only_on_route_named_places(monkeypatch):
    """End-to-end filtering with a stubbed model response (no network)."""
    start, end = (0.0, 78.0), (0.0, 79.0)

    monkeypatch.setattr(
        corridor_llm,
        "_ask_model",
        lambda *a, **k: {
            "places": [
                # ~2 km off the road: keep
                {"name": "On Route Temple", "kind": "temple", "lat": 0.02,
                 "lng": 78.5, "why": "ancient shrine"},
                # ~55 km off: reject
                {"name": "Far Away Fort", "kind": "fort", "lat": 0.5,
                 "lng": 78.5, "why": "famous"},
                # duplicate of a place already in the plan: reject
                {"name": "Primary Temple", "kind": "temple", "lat": 0.01,
                 "lng": 78.4, "why": "the destination"},
                # unnamed / malformed entries: reject
                {"name": "  ", "kind": "other", "lat": 0.01, "lng": 78.6, "why": "x"},
                {"name": "Bad Coords", "kind": "other", "lat": 999, "lng": 78.6, "why": "x"},
            ]
        },
    )
    monkeypatch.setattr(
        "app.core.config.settings.corridor_min_route_km", 1.0, raising=False
    )

    items = corridor_llm.discover_via_llm(
        start, end, start_label="A", end_label="B",
        exclude_names={"primary temple"},
    )
    names = [i["name"] for i in items]
    assert names == ["On Route Temple"], names
    assert items[0]["detour_km"] <= 6

    shaped = corridor_llm.to_attraction(items[0], "Primary Temple")
    assert shaped["classification"] == "optional"
    assert shaped["verification"] == "llm_knowledge"
    assert shaped["source"] == "llm_knowledge"
