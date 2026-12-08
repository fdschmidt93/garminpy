import json
from datetime import date, datetime, timedelta

from garminpy.load import (
    computed_load_series, current_garmin_load, detect_load_spikes, garmin_load_series, weekly_load,
)
from garminpy import store
from garminpy.activities import Activity

START = date(2026, 1, 1)


def mk(d: date, km: float = 10.0) -> Activity:
    return Activity(
        id=d.isoformat(), name="r", activity_type="running", date=d,
        start_time=datetime(d.year, d.month, d.day, 8), distance_m=km * 1000, duration_s=km * 360,
        moving_duration_s=None, elevation_gain=None, elevation_loss=None, avg_hr=None, max_hr=None,
        avg_cadence=180.0, avg_power=None, norm_power=None, avg_stride_length=None,
        avg_ground_contact_time=None, avg_vertical_oscillation=None, avg_vertical_ratio=None,
        calories=None, vo2max=None, training_effect_aerobic=None, training_effect_anaerobic=None,
        training_load=None, location=None)


def with_load(d, load):
    a = mk(d)
    a.training_load = load
    return a


def payload(acwr, acute=100, chronic=100, status="OPTIMAL"):
    return {"mostRecentTrainingStatus": {"latestTrainingStatusData": {"dev": {"acuteTrainingLoadDTO": {
        "dailyAcuteChronicWorkloadRatio": acwr, "dailyTrainingLoadAcute": acute,
        "dailyTrainingLoadChronic": chronic, "acwrStatus": status}}}}}


def test_from_date_keeps_chronic_window():
    acts = [with_load(START + timedelta(days=i), 50) for i in range(0, 80, 2)]
    full = computed_load_series(acts, today=START + timedelta(days=80))
    part = computed_load_series(acts, from_date=START + timedelta(days=60), today=START + timedelta(days=80))
    assert part[0].acwr is not None
    m = {c.date: c for c in full}
    assert all(m[c.date] == c for c in part)


def test_missing_load_counted_not_zeroed():
    acts = [with_load(START + timedelta(days=i), 50) for i in range(30)]
    acts.append(mk(START + timedelta(days=30)))  # load None
    rows = computed_load_series(acts, today=START + timedelta(days=30))
    assert rows[-1].n_missing_load == 1 and rows[-1].sessions == 1
    w = weekly_load([], rows)
    assert sum(r.n_missing_load for r in w) == 1


def test_layoff_unreliable():
    acts = [with_load(START + timedelta(days=i), 50) for i in range(0, 70, 2)]
    acts += [with_load(START + timedelta(days=100 + i), 40) for i in range(3)]
    rows = computed_load_series(acts, today=START + timedelta(days=102))
    assert rows[-1].low_base and not rows[-1].ratio_reliable


def test_garmin_stale_flag(tmp_path):
    for i in range(30):
        store.save("training_status", START + timedelta(days=i), payload(1.0), tmp_path)
    today = START + timedelta(days=40)
    s = garmin_load_series(tmp_path, today=today)
    assert s[-1].age_days == 11 and s[-1].stale
    assert current_garmin_load(s) is None
    s2 = garmin_load_series(tmp_path, today=START + timedelta(days=31))
    assert not s2[-1].stale and current_garmin_load(s2) is s2[-1]


def test_garmin_events_and_range_filter(tmp_path):
    for i in range(40):
        a = 1.7 if 30 <= i <= 33 else 1.0
        store.save("training_status", START + timedelta(days=i), payload(a, status="HIGH"), tmp_path)
    s = garmin_load_series(tmp_path, from_date=START + timedelta(days=20), today=START + timedelta(days=40))
    assert s[0].date == START + timedelta(days=20)
    ev = detect_load_spikes(s)
    assert [e.kind for e in ev] == ["acwr_danger"] and ev[0].value == 1.7
    assert detect_load_spikes(s, from_date=START + timedelta(days=35)) == []
