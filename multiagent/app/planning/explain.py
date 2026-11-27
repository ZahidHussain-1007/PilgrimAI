"""Explain, in the traveller's terms, why a plan did or did not work out.

The solver answers "is there a feasible schedule?" with conflict *codes* like
``NO_VERIFIED_SCHEDULE_FOUND``. That is accurate and useless: a pilgrim reading
"no verified schedule found" learns nothing about what to change.

This module turns the same evidence into numbers a person can act on:

    You asked for 1 day from Adilabad.
    The temple is 321 km away (about 4.6 h driving each way).
    On 5 December the temple's published hours are 7:00-9:00, 10:00-11:45, ...
    Driving there, visiting for 1 h 15 m and driving back needs about 14 h 20 m,
    but your day is 07:00-21:00.
    → Add a second day, or start from a closer town.

Everything here is derived from data the planner already produced (route legs,
opening windows, the request). Nothing is hardcoded per temple or city, so the
explanation works for any origin and any catalogue temple.
"""

from __future__ import annotations

import math

# Human labels for the conflict codes the engine emits. Kept here rather than
# in the frontend so the numbers and the wording stay in one place.
_CONFLICT_SUMMARY = {
    "NO_VERIFIED_SCHEDULE_FOUND": "no workable schedule fitted inside your day",
    "PRIMARY_TEMPLE_MISSING": "the main temple could not be placed",
    "REQUIRED_VISIT_MISSING_OR_DUPLICATED": "a selected temple was not visited exactly once",
    "DAY_UNPLANNED": "a day was left with nothing to do",
    "KNOWN_COSTS_EXCEED_CAP": "known costs already exceed your budget cap",
    "BUDGET_NOT_FULLY_PRICED": "some prices are unknown, so the cap cannot be verified",
    "HOTEL_REQUIREMENTS_UNVERIFIED": "no hotel could be confirmed for your group size",
    "VISIT_EXCEEDS_OPEN_WINDOW": "the visit is longer than any published opening window",
    "ROAD_TIME_UNAVAILABLE": "no road time could be measured to a selected temple",
}


def _hhmm(minutes: float) -> str:
    total = int(round(minutes))
    hours, mins = divmod(max(0, total), 60)
    if hours and mins:
        return f"{hours} h {mins} m"
    if hours:
        return f"{hours} h"
    return f"{mins} m"


def _clock(minutes: float) -> str:
    """Clock time, or a day-aware phrase when the wait exceeds one day.

    A 1,500 km drive arrival can fall at "33:48", which reads as nonsense. Past
    24 h the time is expressed as days and hours instead.
    """
    total = int(round(minutes))
    if total >= 24 * 60:
        days, rest = divmod(total, 24 * 60)
        hours = rest // 60
        return f"{days} day{'s' if days > 1 else ''} {hours} h after departure"
    return f"{total // 60:02d}:{total % 60:02d}"


def _minutes(value: object, default: int) -> int:
    """Parse "HH:MM" into minutes, falling back rather than raising.

    This module runs inside the job body, so malformed input from an old saved
    request must degrade to a sensible default instead of failing the plan.
    return default when the value is not a usable clock time.
    """
    text = str(value or "")
    if len(text) >= 5 and text[2] == ":":
        try:
            hours, mins = int(text[:2]), int(text[3:5])
        except ValueError:
            return default
        if 0 <= hours <= 23 and 0 <= mins <= 59:
            return hours * 60 + mins
    return default


def _window_text(windows: list[list[int]]) -> str:
    if not windows:
        return "no published hours for this date"
    return ", ".join(f"{_clock(lo)}-{_clock(hi)}" for lo, hi in windows)


def _arrival_after_driving(
    req: dict, temple: dict, matrix: dict
) -> tuple[float | None, list[str]]:
    """Arrival clock (minutes after midnight) at the temple, meals included.

    Reuses the solver's own `_journey` instead of re-deriving the rule, so the
    explanation can never drift from what the planner actually does. On a long
    drive the planner inserts meal breaks, which is often the difference
    between "this fits" and "this does not".
    """
    try:
        from app.planning import solver
        from app.planning.models import PlanRequest

        request = PlanRequest.model_validate(req)
        departure = str(req.get("departure") or "07:00")
        start = int(departure[:2]) * 60 + int(departure[3:])
        state = solver.State(
            0,
            0,
            "origin",
            start,
            0,
            [{"date": request.start_date.isoformat(), "items": []}],
        )
        after = solver._journey(state, temple["id"], matrix, request)
        if after is None:
            return None, []
        breaks = [
            item.get("title", "break")
            for item in after.days[-1]["items"]
            if item.get("type") in {"meal", "rest"}
        ]
        return float(after.now), breaks
    except Exception:  # noqa: BLE001 - explanation must never break the plan
        return None, []


def explain(result: dict) -> dict:
    """Build a plain-language account of how the plan was produced.

    Takes the plan *result* dict (the same one the API returns), which carries
    ``request``, ``temples``, ``routes``, ``days`` and ``conflicts``.

    Returns a dict with:
      * ``driving``  - per-leg distance/time actually measured
      * ``day_budget`` - the user's usable window
      * ``visits``   - planned vs required
      * ``reasons``  - why it could not be finished (empty when feasible)
      * ``fixes``    - concrete, ranked things the user can change
      * ``timeline`` - the order the planner works in, for the same inputs
    """
    req = result.get("request") or {}
    origin = result.get("origin") or {}
    temples = result.get("temples") or []
    routes = result.get("routes") or {}
    conflicts = result.get("conflicts") or []
    days = result.get("days") or []

    departure = str(req.get("departure") or "07:00")
    finish = str(req.get("finish") or "21:00")
    dep_min = _minutes(departure, 7 * 60)
    fin_min = _minutes(finish, 21 * 60)
    day_minutes = max(0, fin_min - dep_min)

    # --- measured driving -------------------------------------------------
    primary_id = req.get("primary_temple_id") or (
        temples[0].get("id") if temples else None
    )
    out_leg = routes.get("origin>" + primary_id, {}) if primary_id else {}
    back_leg = routes.get(primary_id + ">origin", {}) if primary_id else {}
    out_min = out_leg.get("minutes")
    back_min = back_leg.get("minutes")
    driving_minutes = (out_min or 0) + (back_min or 0)

    driving = {
        "origin": origin.get("name") or req.get("origin"),
        "temple": temples[0].get("name") if temples else None,
        "out_km": out_leg.get("km"),
        "out_minutes": out_min,
        "back_km": back_leg.get("km"),
        "back_minutes": back_min,
        "round_trip_km": round((out_leg.get("km") or 0) + (back_leg.get("km") or 0), 1)
        if out_leg or back_leg
        else None,
        "source": out_leg.get("source"),
    }

    # --- what was actually scheduled -------------------------------------
    visits = [
        item
        for day in days
        for item in (day.get("items") or [])
        if item.get("type") == "visit"
    ]
    required = req.get("temple_ids") or []
    missing = [
        tid
        for tid in required
        if tid
        not in {
            item.get("place_id")
            for item in visits
        }
    ]

    # --- why it failed ----------------------------------------------------
    reasons: list[str] = []
    fixes: list[dict] = []

    codes = [c.get("code") for c in conflicts if isinstance(c, dict)]

    # A partially built plan needs a different message from a completely
    # unplanned one: the visits exist, so "nothing fitted" would be untrue.
    if visits and conflicts:
        reasons.append(
            f"{len(visits)} visit(s) were placed, but the plan is still incomplete."
        )

    if not visits and temples:
        temple = temples[0]
        temple = {**temple, "name": temple.get("name") or "the selected temple"}
        windows = (temple.get("windows") or {}).get(str(req.get("start_date")), [])
        visit_minutes = temple.get("visit_minutes") or req.get("visit_minutes") or 60
        parking = req.get("parking_buffer_minutes") or 0
        rest = req.get("rest_minutes") or 0

        # The check the solver actually performs: the visit must fit *whole*
        # inside a published opening window, after driving + the arrival
        # buffer, and still leave time to drive home before the day ends.
        # Reporting only "drive + visit" would wrongly suggest the trip fits.
        route_arrival, breaks = _arrival_after_driving(req, temple, routes)
        if not temple.get("id"):
            route_arrival = None
        # The solver spends the arrival/parking buffer BEFORE it matches a
        # visit against an opening window; 10 minutes is often exactly what
        # pushes a visit out of a window, so it must be included here too.
        arrive = (
            (route_arrival + parking)
            if route_arrival is not None
            else dep_min + (out_min or 0) + parking
        )
        if arrive > dep_min + (out_min or 0) + parking + 1:
            reasons.append(
                f"With the meal breaks the plan inserts on a long drive, you would "
                f"reach the temple at {_clock(arrive)} rather than "
                f"{_clock(dep_min + (out_min or 0) + parking)}."
            )
        best_finish = None
        binding_window = None
        fitting: list[tuple[int, int, int]] = []  # (home_at, visit_at, window_lo)
        for lo, hi in windows:
            visit_at = max(arrive, lo)
            # Same gate the solver applies: the whole visit must fit inside the
            # published window. Skipping this is what makes an explanation claim
            # a plan is possible when the solver has already ruled it out.
            if visit_at + visit_minutes > hi:
                continue
            home_at = visit_at + visit_minutes + rest + (back_min or 0)
            fitting.append((home_at, visit_at, lo))
            if best_finish is None or home_at < best_finish:
                best_finish = home_at
                binding_window = (lo, hi)
        if fitting:
            best_finish, best_visit_at, _ = min(fitting)
            reachable_at = best_visit_at
        window_too_short = (
            bool(windows)
            and all((hi - lo) < visit_minutes for lo, hi in windows)
        )

        reasons.append(
            f"{driving['origin']} to {temple.get('name')} is "
            f"{driving.get('out_km') or '?'} km "
            f"({_hhmm(out_min or 0)} driving outward"
            + (f", {_hhmm(back_min or 0)} back" if back_min else "")
            + ")."
        )
        if windows:
            reasons.append(
                f"On {req.get('start_date')} the published hours are "
                f"{_window_text(windows)}."
            )
        else:
            reasons.append(
                f"No opening hours are published for {temple.get('name')} on "
                f"{req.get('start_date')}, so the planner will not guess a visit time."
            )

        if window_too_short:
            reasons.append(
                f"The longest published window is "
                f"{_hhmm(max(hi - lo for lo, hi in windows))}, which is shorter than "
                f"the {_hhmm(visit_minutes)} visit you asked for."
            )
        if best_finish is not None:
            if best_finish > fin_min:
                over = best_finish - fin_min
                reasons.append(
                    f"The earliest you could enter is {_clock(reachable_at)}; after a "
                    f"{_hhmm(visit_minutes)} visit you would get home about "
                    f"{_clock(best_finish)} — {_hhmm(over)} after your {finish} finish."
                )
                fixes.append(
                    {
                        "action": "extend_day",
                        "label": f"Start earlier or finish later: the day needs to run until "
                        f"about {_clock(best_finish)}.",
                        "changes": {
                            "finish": _clock(min(best_finish, 23 * 60 + 59)),
                        },
                    }
                )
                fixes.append(
                    {
                        "action": "stay_near_temple",
                        "label": "Stay overnight near the temple and drive back the next "
                        "morning — the round trip alone is "
                        f"{_hhmm(driving_minutes)}.",
                        "changes": {
                            "stay_mode": "overnight",
                            "days": max(2, int(req.get("days") or 1)),
                        },
                    }
                )
        if window_too_short:
            fixes.append(
                {
                    "action": "shorter_visit",
                    "label": f"Reduce the visit to "
                    f"{_hhmm(max(hi - lo for lo, hi in windows))} or less to fit the "
                    f"published window.",
                    "changes": {
                        "visit_minutes": max(15, max(hi - lo for lo, hi in windows))
                    },
                }
            )
        if windows and not fitting and not window_too_short:
            reasons.append(
                f"None of those windows can hold a {_hhmm(visit_minutes)} visit: the "
                f"earliest you can arrive is {_clock(arrive)}, and every window that "
                f"starts late enough ends before the visit would finish."
            )
        if not windows:
            fixes.append(
                {
                    "action": "choose_other_temple",
                    "label": "Pick a temple with published hours for this date.",
                    "changes": {},
                }
            )
        fixes.append(
            {
                "action": "closer_origin",
                "label": "Start from a town closer to the temple — this drive is most of "
                "your day.",
                "changes": {},
            }
        )

    if "HOTEL_REQUIREMENTS_UNVERIFIED" in codes:
        reasons.append(
            "No listed hotel could be confirmed to hold your group in the rooms requested."
        )
        fixes.append(
            {
                "action": "more_rooms",
                "label": "Increase the number of rooms, or allow an unconfirmed stay.",
                "changes": {},
            }
        )
    if "KNOWN_COSTS_EXCEED_CAP" in codes:
        reasons.append("Known costs already exceed the budget cap you set.")
        fixes.append(
            {
                "action": "raise_cap",
                "label": "Raise the budget cap or switch to a cheaper tier.",
                "changes": {},
            }
        )
    if "VISIT_EXCEEDS_OPEN_WINDOW" in codes:
        reasons.append(
            "A selected temple's published opening window is shorter than the visit time "
            "you asked for."
        )
        fixes.append(
            {
                "action": "shorter_visit",
                "label": "Reduce the visit duration for that temple.",
                "changes": {},
            }
        )
    if "ROAD_TIME_UNAVAILABLE" in codes:
        reasons.append("No road time could be measured to a selected temple.")
        fixes.append(
            {
                "action": "allow_estimates",
                "label": "Allow straight-line estimates when the routing service is down.",
                "changes": {"allow_estimates": True},
            }
        )

    # --- how the plan was assembled (same order every time) --------------
    timeline = [
        {
            "step": 1,
            "what": "Resolve your starting point",
            "detail": f"'{req.get('origin')}' → {driving['origin']}",
        },
        {
            "step": 2,
            "what": "Load temple evidence",
            "detail": ", ".join(t.get("name", "") for t in temples)
            or "no temple",
        },
        {
            "step": 3,
            "what": "Read published opening hours for your date",
            "detail": _window_text(
                (temples[0].get("windows") or {}).get(str(req.get("start_date")), [])
            )
            if temples
            else "",
        },
        {
            "step": 4,
            "what": "Measure the driving (OSRM road routing)",
            "detail": (
                f"{driving.get('round_trip_km')} km round trip, "
                f"{_hhmm(driving_minutes)} driving"
                if driving.get("round_trip_km")
                else "no route measured"
            ),
        },
        {
            "step": 5,
            "what": "Find nearby attractions and stops on the route",
            "detail": f"{len(result.get('attractions') or [])} candidates, "
            f"{len(result.get('corridor') or [])} on the way",
        },
        {
            "step": 6,
            "what": "Search days × order × meal breaks for a feasible schedule",
            "detail": f"{len(visits)} visit(s) placed across {len(days)} day(s)",
        },
        {
            "step": 7,
            "what": "Price it and check your caps",
            "detail": "budget produced" if result.get("budget") else "no budget",
        },
    ]

    return {
        "ok": bool(visits) and not conflicts,
        "summary": "; ".join(
            dict.fromkeys(_CONFLICT_SUMMARY.get(code, code) for code in codes if code)
        )
        or "planned",
        "driving": driving,
        "day_budget": {
            "departure": departure,
            "finish": finish,
            "usable_minutes": day_minutes,
            "usable": _hhmm(day_minutes),
        },
        "visits": {
            "planned": len(visits),
            "required": len(required),
            "missing": missing,
        },
        "reasons": reasons,
        "fixes": fixes,
        "timeline": timeline,
    }
