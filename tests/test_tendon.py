from datetime import date, datetime, timedelta

from garminpy.activities import Activity
from garminpy.tendon import detect_spikes, tendon_series, weekly_rollup


def mk(d: date, km: float = 10.0, i: int = 0) -> Activity:
    return Activity(
        id=f"{d.isoformat()}-{i}", name="r", activity_type="running", date=d,
        start_time=datetime(d.year, d.month, d.day, 8), distance_m=km * 1000, duration_s=km * 360,
        moving_duration_s=None, elevation_gain=None, elevation_loss=None, avg_hr=None, max_hr=None,
        avg_cadence=180.0, avg_power=None, norm_power=None, avg_stride_length=None,
        avg_ground_contact_time=None, avg_vertical_oscillation=None, avg_vertical_ratio=None,
        calories=None, vo2max=None, training_effect_aerobic=None, training_effect_anaerobic=None,
        training_load=None, location=None)


START = date(2026, 1, 1)


def steady(n_days=90, every=2, km=10.0):
    return [mk(START + timedelta(days=i), km) for i in range(0, n_days, every)]


def test_from_date_does_not_change_values():
    acts = steady()
    full = tendon_series(acts, today=date(2026, 3, 31))
    part = tendon_series(acts, from_date=date(2026, 3, 1), today=date(2026, 3, 31))
    assert part and part[0].date == date(2026, 3, 1)
    fmap = {d.date: d for d in full}
    for d in part:
        assert d == fmap[d.date]
        assert d.acwr is not None


def test_trailing_rest_days_extend_series():
    acts = steady(30)
    s = tendon_series(acts, today=START + timedelta(days=60))
    assert s[-1].date == START + timedelta(days=60)
    assert s[-1].acute == 0.0 and s[-1].runs == 0
    assert s[-1].chronic == 0.0 and s[-1].acwr is None
    s2 = tendon_series(acts, to_date=START + timedelta(days=40), today=START + timedelta(days=60))
    assert s2[-1].date == START + timedelta(days=40)


def test_layoff_unreliable_and_no_high_event():
    acts = steady(70) + [mk(START + timedelta(days=100 + i), 8.0) for i in (0, 1, 2)]
    s = tendon_series(acts, today=START + timedelta(days=102))
    last = s[-1]
    assert last.acwr is not None and last.acwr >= 1.5
    assert last.low_base and not last.ratio_reliable
    ev = detect_spikes(acts, s)
    kinds = {e.kind for e in ev}
    assert "low_base" in kinds
    assert not ({"acwr_high", "acwr_danger"} & kinds)


def test_long_run_jump_sees_history_before_from_date():
    acts = steady(60, km=10.0) + [mk(START + timedelta(days=61), 20.0)]
    s = tendon_series(acts, today=START + timedelta(days=61))
    d = START + timedelta(days=61)
    ev = detect_spikes(acts, s, from_date=d)
    assert any(e.kind == "long_run_jump" and e.value == 2.0 for e in ev)


def test_weekly_peak_acwr():
    acts = steady(60) + [mk(START + timedelta(days=59 + i), 25.0) for i in (1, 2)]
    s = tendon_series(acts, today=START + timedelta(days=62))
    rows = weekly_rollup(s)
    assert all(r.peak_acwr is None or r.peak_acwr >= (r.acwr or 0) for r in rows)
    assert rows[-1].n_days_with_data >= 1
