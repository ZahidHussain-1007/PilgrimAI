"""Rank evidence-bearing catalog destinations; the engine alone schedules them.
Unresolved prose suggestions stay visible but cannot become invented timed stops.
"""

from . import evidence
from .contracts import AttractionEvidence, TempleEvidence


def discover(req, required) -> tuple[list[TempleEvidence], list[AttractionEvidence]]:
    from app.api.temple_suggest import CATALOG
    from app.core.config import settings

    required_ids = set(req.temple_ids)
    primary = next(t for t in required if t["id"] == req.primary_temple_id)
    radius_km = settings.attraction_max_km
    raw_candidates = []
    if req.include_attractions:
        for summary in CATALOG:
            if summary["id"] in required_ids:
                continue
            tm = evidence.catalog([summary["id"]], req.start_date, req.days)[0]
            distance = evidence._distance(primary, tm)
            if distance > radius_km:
                continue
            text = (
                summary["name"]
                + " "
                + summary.get("deity", "")
                + " "
                + summary.get("summary", "")
            ).lower()
            interest = sum(
                1
                for key in req.priorities
                if (
                    key == "shakti"
                    and any(w in text for w in ["shakti", "devi", "durga", "jogulamba"])
                )
                or (
                    key == "history"
                    and any(
                        w in text for w in ["ancient", "historic", "kakatiya", "unesco"]
                    )
                )
                or key in {"darshan", "family"}
            )
            tm.update(
                required=False,
                kind=tm.get("kind", "temple"),
                distance_from_primary_km=round(distance, 1),
                straight_line=True,
                interest_score=interest,
                rank_score=round(100 + interest * 15 - distance, 2),
                classification="optional",
                reason="candidate_pending_route_evaluation",
            )
            if tm.get("effort") == "long_walk" and (
                req.elderly or req.special in {"elder", "wheel", "medical"}
            ):
                tm["rank_score"] -= 60
            if not any(tm["windows"].values()):
                tm.update(classification="excluded", reason="opening_hours_missing")
            if req.avoid_climbing and tm.get("effort") in {
                "climbing",
                "assisted_access",
            }:
                tm.update(
                    classification="excluded",
                    reason="assistance_requires_confirmation"
                    if tm.get("effort") == "assisted_access"
                    else "climbing_conflicts",
                )
            raw_candidates.append(tm)
    raw_candidates.sort(
        key=lambda t: (t["classification"] == "excluded", -t["rank_score"], t["id"])
    )
    # Bound external matrix size. All candidates remain classified in the result.
    for i, t in enumerate(raw_candidates):
        if i >= 8 and t["classification"] != "excluded":
            t.update(reason="outside_search_bound")
    eligible = [t for t in raw_candidates[:8] if t["classification"] != "excluded"]
    names = " ".join(t["name"].lower() for t in required + raw_candidates)
    unresolved = []
    for parent in required:
        for place in parent["nearby"]:
            if place["name"].lower().split(" — ")[0] in names:
                continue
            # Resolve only exact catalog aliases; don't equate similar names.
            import json

            from app.agents import temple

            match = None
            for t in raw_candidates:
                record = json.loads(
                    (temple._TEMPLE_DIR / (t["id"] + ".json")).read_text(
                        encoding="utf-8"
                    )
                )
                aliases = [record["name"]] + record.get("alternate_names", [])
                if any(a.lower() == place["name"].lower() for a in aliases):
                    match = t
                    break
            if not match:
                # A real nearby place from the temple's own curated
                # `nearby_places` list (e.g. "Ramoji Film City (~8 km)").
                # It has no coordinates or opening hours, so it can never
                # become a timed stop — but it must stay visible in the
                # "Nearby attractions" list, with the distance parsed from
                # the record when the dataset states one.
                unresolved.append(
                    {
                        **place,
                        "id": None,
                        "classification": "optional",
                        "reason": "coordinates_or_hours_missing",
                        "verification": "unconfirmed",
                        "source": parent["id"] + "#nearby_places",
                        "distance_from_primary_km": _stated_km(place["name"]),
                    }
                )
    return eligible, raw_candidates + unresolved


def _stated_km(text: str) -> float | None:
    """Pull a distance the dataset already states, e.g. "(~8 km)" -> 8.0.

    Only parses distances written in km; returns None when the record is
    silent, so the UI shows no number rather than an invented one.
    """
    import re

    match = re.search(r"~?\s*(\d+(?:\.\d+)?)\s*km", text, re.I)
    return round(float(match.group(1)), 1) if match else None
