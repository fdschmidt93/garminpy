from datetime import date

from garminpy.activities import Activity
from garminpy.criticalspeed import critical_speed, cs_trend

CS, DP = 4.0, 200.0


def act(i, day, times):
    s = {"activityId": i, "startTimeLocal": f"{day.isoformat()} 08:00:00", "distance": 5000.0, "duration": 1500.0}
    for fld, t in times.items():
        s[fld] = t
    return Activity.from_summary(s)


def t_of(d):
    return (d - DP) / CS


FULL = {"fastestSplit_1000": t_of(1000), "fastestSplit_1609": t_of(1609.34),
        "fastestSplit_5000": t_of(5000), "fastestSplit_10000": t_of(10000)}


def test_valid_fit_drops_long_effort():
    r = critical_speed([act(1, date(2026, 5, 1), FULL)])
    assert r.valid and abs(r.cs_m_s - 4.0) < 0.01 and abs(r.d_prime - 200) < 5
    assert r.n_points == 3 and 10000 in r.dropped_efforts and r.r2 > 0.999
    assert r.cs_pace_s_per_km == 250 or abs(r.cs_pace_s_per_km - 250) < 1
    assert r.heuristic_marathon_time_s and r.heuristic_marathon_pace_s_per_km[0] > r.cs_pace_s_per_km


def test_too_few_points_invalid_no_heuristics():
    r = critical_speed([act(1, date(2026, 5, 1), {"fastestSplit_1000": 200, "fastestSplit_5000": 1200})])
    assert not r.valid and r.heuristic_marathon_time_s is None
    assert any("need" in x for x in r.reasons)


def test_nonlinear_efforts_invalid():
    r = critical_speed([act(1, date(2026, 5, 1), {"fastestSplit_1000": 200, "fastestSplit_1609": 400,
                                                  "fastestSplit_5000": 1000})])
    assert not r.valid


def test_trend_only_valid_periods():
    acts = [act(1, date(2026, 3, 5), {"fastestSplit_1000": 200}),   # March alone: 1 point
            act(2, date(2026, 5, 5), FULL)]
    labels = [t.label for t in cs_trend(acts)]
    assert "2026-03" not in labels and "2026-05" in labels
