"""Planner tests on synthetic activities."""
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from garminpy.activities import Activity
from garminpy import planner
from garminpy.planner import (AthleteState, LONG_RUN_JUMP, MARATHON_READY_LONG_KM, derive_state,
                              generate_plan, _phase_plan)

TODAY = date(2026, 12, 8)  # Tuesday


def act(i, d, km, race=False):
    return Activity(
        id=str(i), name="r", activity_type="running", date=d, start_time=datetime(d.year, d.month, d.day, 8),
        distance_m=km * 1000, duration_s=km * 330, moving_duration_s=None, elevation_gain=None, elevation_loss=None,
        avg_hr=None, max_hr=None, avg_cadence=None, avg_power=None, norm_power=None, avg_stride_length=None,
        avg_ground_contact_time=None, avg_vertical_oscillation=None, avg_vertical_ratio=None, calories=None,
        vo2max=None, training_effect_aerobic=None, training_effect_anaerobic=None, training_load=None,
        location=None, raw={"eventType": {"typeKey": "race"}} if race else {})


def history(weeks=20, km=(8, 10, 8, 21)):
    acts, n = [], 0
    for w in range(weeks):
        for k, off in zip(km, (1, 3, 5, 6)):
            d = TODAY - timedelta(days=7 * w + off - 1)
            if d <= TODAY:
                n += 1
                acts.append(act(n, d, k))
    return acts


@pytest.fixture
def state(tmp_path):
    return derive_state(list(reversed(history())), tmp_path, today=TODAY)


@pytest.mark.parametrize("weeks", range(3, 31))
def test_phases_end_with_taper_and_race(weeks):
    ph = _phase_plan(weeks)
    assert len(ph) == weeks and ph[-1] == "Race" and ph[-2] == "Taper"
    if weeks >= 3:
        assert ph[-3] == "Taper"


def test_past_race_raises(state):
    with pytest.raises(ValueError):
        generate_plan(state, TODAY - timedelta(days=5), TODAY, "3:30")
    with pytest.raises(ValueError):
        generate_plan(state, TODAY + timedelta(days=3), TODAY, "3:30")


def test_short_runway_verdict(state):
    r = generate_plan(state, TODAY + timedelta(weeks=4), TODAY, "3:30")
    assert not r["feasibility"]["runway_ok"] and "short" in r["feasibility"]["verdict"].lower()
    assert r["plan"][-1].phase == "Race"


def test_peak_never_exceeds_ceiling(state):
    for goal in ("3:00", "3:15", "3:25"):
        r = generate_plan(state, date(2027, 4, 25), TODAY, goal)
        ceil = r["volume_ceiling"]["peak_km_ceiling"]
        assert max(w.target_km for w in r["plan"]) <= ceil + 0.05
    r = generate_plan(state, date(2027, 4, 25), TODAY, "3:00", peak_km=40)
    assert r["peak_week_km"] <= 40.05 or r["peak_week_km"] <= state.weekly_km + 0.1
    assert r["volume_ceiling"]["goal_exceeds_ceiling"]
    assert any("ceiling" in w for w in r["feasibility"]["warnings"])


def test_long_run_progresses_and_respects_110(state):
    r = generate_plan(state, date(2027, 4, 25), TODAY, "3:15")
    lrs = [(w.start, w.long_run_km) for w in r["plan"]]
    hist = [(TODAY - timedelta(days=1), state.longest_30d_km)]
    for d, km in lrs:
        prior = max([k for (dd, k) in hist if 0 <= (d - dd).days <= 30] or [0])
        assert km <= max(prior, planner.LONG_RUN_MIN_ANCHOR_KM) * LONG_RUN_JUMP + 0.06
        hist.append((d, km))
    assert r["peak_long_run_km"] > state.longest_30d_km
    assert r["peak_long_run_km"] >= MARATHON_READY_LONG_KM
    capped = generate_plan(state, date(2027, 4, 25), TODAY, "3:15", peak_long_run=24)
    assert capped["peak_long_run_km"] <= 24.05


def test_guardrails_mode_shape(state):
    r = generate_plan(state, date(2027, 4, 25), TODAY, "3:25", mode="guardrails")
    assert r["plan"] is None and r["mode"] == "guardrails"
    g = r["guardrails"]
    assert len(g) == r["weeks"]
    for w in g:
        for f in ("max_weekly_km", "max_long_run_km", "acwr_min", "acwr_max", "quality_sessions_max", "phase_focus"):
            assert hasattr(w, f)
    assert g[-1].phase == "Race" and g[-1].quality_sessions_max == 0
    with pytest.raises(ValueError):
        generate_plan(state, date(2027, 4, 25), TODAY, "3:25", mode="x")


def test_acwr_is_single_volume_ratio(state):
    w = generate_plan(state, date(2027, 4, 25), TODAY, "3:25")["plan"][0]
    assert not hasattr(w, "tendon_acwr") and not hasattr(w, "cardio_acwr")


def test_stale_garmin_row_ignored(tmp_path, monkeypatch):
    class Row:
        date = TODAY - timedelta(days=21)
        acwr, chronic, chronic_min, chronic_max = 1.4, 500.0, 400.0, 600.0
        stale = False  # age check must not rely on the flag alone

    monkeypatch.setattr(planner, "garmin_load_series", lambda *a, **k: [Row()])
    s = derive_state(history(), tmp_path, today=TODAY)
    assert s.acwr_source == "computed" and s.latest_acwr != 1.4 and s.chronic_cardio is None
    Row.date = TODAY - timedelta(days=1)
    s = derive_state(history(), tmp_path, today=TODAY)
    assert s.acwr_source == "garmin" and s.latest_acwr == 1.4
    Row.stale = True
    assert derive_state(history(), tmp_path, today=TODAY).acwr_source == "computed"


def test_unsorted_input_and_races_excluded(tmp_path):
    acts = history() + [act(999, TODAY - timedelta(days=60), 42.2, race=True)]
    s = derive_state(acts, tmp_path, today=TODAY)
    assert s.proven_longest_km == 21.0 and s.as_of == TODAY
