"""The plan explanation must agree with the solver and never break a plan.

The bug this guards against is subtle: an explanation that reports only
"drive + visit" arithmetic tells the traveller a trip is possible when the
solver has already proved it is not, because it ignores (a) the meal breaks the
planner inserts on a long drive, (b) the arrival/parking buffer, and (c) the
rule that the whole visit must fit inside one published opening window.
"""

from app.planning import explain

BASE_REQUEST = {
    "origin": "adilabad",
    "start_date": "2026-12-05",
    "days": 1,
    "departure": "07:00",
    "finish": "21:00",
    "parking_buffer_minutes": 10,
    "rest_minutes": 15,
    "visit_minutes": 75,
    "temple_ids": ["T0001"],
    "primary_temple_id": "T0001",
}

TEMPLE = {
    "id": "T0001",
    "name": "Sri Lakshmi Narasimha Swamy Temple",
    "visit_minutes": 75,
    # Narrow windows in the morning and evening, like the real catalogue entry.
    # Morning windows plus a 17:00-19:00 evening window, like the real entry.
    "windows": {"2026-12-05": [[420, 540], [600, 705], [1020, 1140]]},
}


def _result(**over):
    result = {
        "request": dict(BASE_REQUEST),
        "temples": [dict(TEMPLE)],
        "origin": {"name": "Adilabad, Telangana", "lat": 19.67, "lng": 78.53},
        "routes": {
            "origin>T0001": {"km": 321.27, "minutes": 279, "source": "OSRM"},
            "T0001>origin": {"km": 318.1, "minutes": 282, "source": "OSRM"},
        },
        "days": [{"date": "2026-12-05", "items": []}],
        "conflicts": [
            {"code": "PRIMARY_TEMPLE_MISSING", "details": ["T0001"]},
            {"code": "DAY_UNPLANNED", "details": ["2026-12-05"]},
        ],
        "attractions": [],
        "corridor": [],
        "budget": {"low": 0, "high": 0},
    }
    result.update(over)
    return result


def test_reports_measured_driving_not_a_guess():
    out = explain.explain(_result())
    driving = out["driving"]
    assert driving["out_km"] == 321.27
    assert driving["back_minutes"] == 282
    assert driving["round_trip_km"] == 639.4


def test_detects_that_the_return_arrives_after_finish():
    """The whole reason this module exists: say *when*, not just 'failed'."""
    out = explain.explain(_result())
    joined = " ".join(out["reasons"])
    assert "after your 21:00 finish" in joined, joined
    # The verdict must match the solver, which also found no schedule.
    assert out["ok"] is False


def test_offers_a_finish_time_and_an_overnight_option():
    out = explain.explain(_result())
    actions = {fix["action"] for fix in out["fixes"]}
    assert "stay_near_temple" in actions
    # Extending the day must propose a real clock time, not a vague hint.
    extend = next(f for f in out["fixes"] if f["action"] == "extend_day")
    assert extend["changes"]["finish"] > "21:00"


def test_visit_longer_than_every_window_is_reported():
    temple = dict(TEMPLE)
    temple["windows"] = {"2026-12-05": [[600, 630]]}  # 30-minute window
    out = explain.explain(_result(temples=[temple]))
    joined = " ".join(out["reasons"])
    assert "shorter than" in joined
    actions = {fix["action"] for fix in out["fixes"]}
    assert "shorter_visit" in actions


def test_missing_opening_hours_is_stated_not_guessed():
    temple = dict(TEMPLE)
    temple["windows"] = {"2026-12-05": []}
    out = explain.explain(_result(temples=[temple]))
    joined = " ".join(out["reasons"])
    assert "No opening hours are published" in joined
    actions = {fix["action"] for fix in out["fixes"]}
    assert "choose_other_temple" in actions


def test_feasible_plan_has_no_reasons_and_ok_true():
    days = [
        {
            "date": "2026-12-05",
            "items": [
                {"type": "visit", "place_id": "T0001", "title": "Temple"},
            ],
        }
    ]
    out = explain.explain(_result(days=days, conflicts=[]))
    assert out["ok"] is True
    assert out["reasons"] == []
    assert out["fixes"] == []
    assert out["visits"]["planned"] == 1
    assert out["visits"]["missing"] == []


def test_timeline_documents_the_whole_pipeline():
    out = explain.explain(_result())
    steps = [s["step"] for s in out["timeline"]]
    assert steps == list(range(1, len(steps) + 1))
    whats = " ".join(s["what"] for s in out["timeline"])
    for expected in ("starting point", "temple evidence", "opening hours",
                     "driving", "attractions", "schedule", "Price it"):
        assert expected in whats, expected


def test_explanation_survives_garbage_input():
    """It runs inside the job body; it must never be able to fail a plan."""
    for payload in (
        {},
        {"request": {}, "temples": []},
        {"request": {"departure": "bad"}, "temples": [{}], "routes": {}},
    ):
        out = explain.explain(payload)
        assert isinstance(out, dict)
        assert "reasons" in out and "fixes" in out


def test_past_dates_are_rejected_by_the_model():
    """Past travel dates are refused, but internal callers are not blocked.

    The rule already lives in PlanRequest.coherent() and is evaluated in IST
    (Asia/Kolkata), which is what the plan form submits. It must stay in the
    model rather than being duplicated as an extra API guard: the existing
    suite freezes the clock via a fixture, and a second copy of the rule broke
    those fixtures when it was tried.
    """
    from datetime import date, timedelta

    from app.planning.models import PlanRequest

    def build(day):
        return PlanRequest(
            temple_ids=["T0001"], origin="hyderabad", start_date=day, days=1, adults=2
        )

    # Well in the past -> rejected.
    try:
        build(date.today() - timedelta(days=7))
    except Exception as exc:  # pydantic ValidationError
        assert "past" in str(exc).lower() or "today" in str(exc).lower()
    else:
        raise AssertionError("a week-old date must be rejected")

    # Today and next week -> accepted.
    build(date.today())
    build(date.today() + timedelta(days=7))
