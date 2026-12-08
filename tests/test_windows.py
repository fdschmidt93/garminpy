from datetime import date

from garminpy.windows import (
    collapse_runs, daily_series, iso_week, rolling_acwr, rolling_sum,
)


def test_iso_week():
    assert iso_week(date(2026, 11, 16)) == "2026-W47"
    assert iso_week(date(2021, 1, 3)) == "2020-W53"


def test_daily_series_fills_zero():
    s = daily_series({date(2026, 1, 1): 5.0, date(2026, 1, 3): 2.0}, date(2026, 1, 1), date(2026, 1, 4))
    assert [v for _, v in s] == [5.0, 0.0, 2.0, 0.0]
    assert s[-1][0] == date(2026, 1, 4)


def test_rolling_sum_partial_then_full():
    assert rolling_sum([1, 1, 1, 1], 2) == [1, 2, 2, 2]


def test_rolling_acwr_coupled_uncoupled():
    daily = [10.0] * 28 + [20.0] * 7
    p = rolling_acwr(daily)
    assert p[26].acwr is None  # warm-up
    assert p[27].acwr == 1.0 and p[27].ratio_reliable
    # day 34: acute=140, chronic sum = 21*10+7*20=350 -> 87.5/wk -> 1.6
    assert abs(p[34].acwr - 1.6) < 1e-9
    # uncoupled: preceding 21d avg = 70/wk -> 2.0
    assert abs(p[34].acwr_uncoupled - 2.0) < 1e-9
    pu = rolling_acwr(daily, coupled=False)
    assert abs(pu[34].acwr - 2.0) < 1e-9


def test_rolling_acwr_layoff_unreliable():
    daily = [10.0] * 60 + [0.0] * 21 + [10.0] * 3
    p = rolling_acwr(daily)
    assert p[-1].low_base and not p[-1].ratio_reliable
    assert p[59].ratio_reliable


def test_collapse_runs_peak_and_gap():
    items = [(date(2026, 1, 1), 1), (date(2026, 1, 2), 3), (date(2026, 1, 3), 2), (date(2026, 1, 4), 0),
             (date(2026, 1, 5), 5), (date(2026, 1, 9), 4)]
    out = collapse_runs(items, lambda x: x[1] > 0, lambda x: x[1], date_of=lambda x: x[0])
    assert [o[1] for o in out] == [3, 5, 4]
