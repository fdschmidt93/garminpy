from datetime import date, timedelta

from garminpy import store
from garminpy.recovery import recovery_series

D0 = date(2026, 1, 1)


def hrv(d, night, low=None):
    return {"hrvSummary": {"lastNightAvg": night, "weeklyAvg": 60, "status": "BALANCED",
                           "baseline": {"balancedLow": low, "balancedUpper": 90}}}


def rhr(d, v):
    return {"allMetrics": {"metricsMap": {"WELLNESS_RESTING_HEART_RATE": [
        {"value": v, "calendarDate": d.isoformat()}]}}}


def test_calendar_baseline_excludes_current_and_needs_4(tmp_path):
    vals = {0: 60, 1: 60, 2: 60, 3: 60, 10: 100}   # gap days 4-9
    for i, v in vals.items():
        store.save("hrv", D0 + timedelta(days=i), hrv(None, v), tmp_path)
    rows = {r.date: r for r in recovery_series(tmp_path, today=D0 + timedelta(days=11))}
    assert rows[D0 + timedelta(days=3)].hrv_baseline7 is None      # only 3 prior obs
    # day 10: prior 7 calendar days (3..9) hold one obs -> None, not a gap-spanning mean
    assert rows[D0 + timedelta(days=10)].hrv_baseline7 is None
    assert rows[D0 + timedelta(days=10)].hrv_baseline28 == 60.0   # 4 obs in prior 28d, current excluded
    assert rows[D0 + timedelta(days=10)].hrv_weekly_avg == 60
    assert rows[D0 + timedelta(days=10)].hrv_status == "BALANCED"


def test_zero_not_missing_and_flags(tmp_path):
    for i in range(8):
        store.save("hrv", D0 + timedelta(days=i), hrv(None, 60), tmp_path)
        store.save("rhr", D0 + timedelta(days=i), rhr(D0 + timedelta(days=i), 50), tmp_path)
    store.save("hrv", D0 + timedelta(days=8), hrv(None, 40), tmp_path)
    store.save("rhr", D0 + timedelta(days=8), rhr(D0 + timedelta(days=8), 60), tmp_path)
    r = recovery_series(tmp_path, from_date=D0 + timedelta(days=8), today=D0 + timedelta(days=9))[0]
    assert r.hrv_baseline7 == 60 and r.hrv_cv == 0.0
    assert set(r.flags) == {"hrv_below_baseline", "rhr_elevated"}
    assert r.rhr_delta == 10 and not r.stale


def test_rhr_picks_matching_date(tmp_path):
    d = D0
    store.save("rhr", d, {"allMetrics": {"metricsMap": {"WELLNESS_RESTING_HEART_RATE": [
        {"value": 70, "calendarDate": "2025-12-31"}, {"value": 50, "calendarDate": d.isoformat()}]}}}, tmp_path)
    assert recovery_series(tmp_path, today=d)[0].rhr == 50
