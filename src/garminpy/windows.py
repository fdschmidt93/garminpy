"""Shared rolling-window primitives and threshold constants for load models.

Used by ``tendon.py`` (mechanical load) and ``load.py`` (cardiovascular load) so
both models share one definition of "acute", "chronic", "ACWR" and "reliable".

Threshold constants (single source of truth)
--------------------------------------------
``ACWR_LOW``     (0.8)  below this the chronic base is eroding (detraining).
``ACWR_HIGH``    (1.3)  elevated ramp: caution. Event kind ``acwr_high``.
``ACWR_DANGER``  (1.5)  steep ramp. Event kind ``acwr_danger``.
``GARMIN_OPTIMAL_MAX`` (1.4) informational: Garmin labels ratios up to ~1.4 as
    OPTIMAL, so for Garmin's own series a 1.3-1.5 day labelled OPTIMAL is not
    flagged (see ``load.detect_load_spikes``). The ACWR literature is contested
    (Impellizzeri 2020); treat all of these as heuristics, not verdicts.

Reliability guard
-----------------
A ratio is *unreliable* (``ratio_reliable=False``) when

* there are fewer than ``MIN_HISTORY_DAYS`` (21) days of history, or
* chronic load is below ``LOW_BASE_FRAC`` (40%) of the median chronic load over
  the preceding ``BASE_LOOKBACK_DAYS`` (90) days (athlete-relative: return from
  layoff/illness, where a small absolute load looks like a huge ratio).

Coupled vs uncoupled ACWR
-------------------------
The classic ratio (``coupled=True``) divides the 7-day sum by the 28-day weekly
average, which *contains* the acute week, so it is mathematically bounded and
biased towards 1. The uncoupled ratio divides the 7-day sum by the weekly
average of the *preceding* 21 days only (days 8-28 back). Both are exposed
(``acwr`` and ``acwr_uncoupled``).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from statistics import median
from typing import Callable, Iterable, TypeVar

ACUTE_DAYS = 7
CHRONIC_DAYS = 28
ACWR_LOW = 0.8
ACWR_HIGH = 1.3
ACWR_DANGER = 1.5
GARMIN_OPTIMAL_MAX = 1.4

MIN_HISTORY_DAYS = 21
LOW_BASE_FRAC = 0.4
BASE_LOOKBACK_DAYS = 90
STALE_AFTER_DAYS = 3

T = TypeVar("T")


def iso_week(d: date) -> str:
    """ISO week label, e.g. ``2026-W47``."""
    iso = d.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def daily_series(values_by_date: dict[date, float], start: date, end: date) -> list[tuple[date, float]]:
    """Dense (date, value) list from start..end inclusive; missing days are 0."""
    out: list[tuple[date, float]] = []
    day = start
    while day <= end:
        out.append((day, float(values_by_date.get(day, 0.0))))
        day += timedelta(days=1)
    return out


def rolling_sum(values: list[float], n: int) -> list[float]:
    """Trailing sum over ``n`` items (partial window at the start)."""
    out: list[float] = []
    total = 0.0
    for i, v in enumerate(values):
        total += v
        if i >= n:
            total -= values[i - n]
        out.append(total)
    return out


@dataclass
class AcwrPoint:
    acute: float                 # sum over the acute window
    chronic: float               # weekly-average over the chronic window (or preceding window if uncoupled)
    acwr: float | None           # per ``coupled``; None during warm-up or zero chronic
    acwr_uncoupled: float | None  # acute vs preceding (chronic-acute) days, weekly average
    ratio_reliable: bool
    low_base: bool               # chronic < LOW_BASE_FRAC * trailing-median chronic
    history_days: int


def rolling_acwr(daily: list[float], acute: int = ACUTE_DAYS, chronic: int = CHRONIC_DAYS,
                 coupled: bool = True, *, min_history: int = MIN_HISTORY_DAYS,
                 low_base_frac: float = LOW_BASE_FRAC,
                 base_lookback: int = BASE_LOOKBACK_DAYS) -> list[AcwrPoint]:
    """Rolling acute:chronic workload ratio over a dense daily series.

    ``acwr`` is None until a full ``chronic``-day window exists. With
    ``coupled=False`` the headline ``acwr``/``chronic`` use the preceding window
    (days ``acute``..``chronic``-1 back); ``acwr_uncoupled`` is always provided.
    """
    a_sum = rolling_sum(daily, acute)
    c_sum = rolling_sum(daily, chronic)
    weeks_c = chronic / 7
    weeks_u = (chronic - acute) / 7
    pts: list[AcwrPoint] = []
    chron_hist: list[float | None] = []   # coupled chronic average; None until the window is full
    for i in range(len(daily)):
        c_avg = c_sum[i] / weeks_c
        u_avg = (c_sum[i] - a_sum[i]) / weeks_u if weeks_u > 0 else 0.0
        full = i + 1 >= chronic
        chron_hist.append(c_avg if full else None)
        ref = c_avg if coupled else u_avg
        acwr = a_sum[i] / ref if (full and ref > 0) else None
        unc = a_sum[i] / u_avg if (full and u_avg > 0) else None
        prior = [c for c in chron_hist[max(0, i - base_lookback):i] if c is not None]
        low_base = bool(prior) and c_avg < low_base_frac * median(prior)
        reliable = acwr is not None and (i + 1) >= min_history and not low_base
        pts.append(AcwrPoint(a_sum[i], ref, acwr, unc, reliable, low_base, i + 1))
    return pts


def collapse_runs(items: Iterable[T], hit: Callable[[T], bool], score: Callable[[T], float],
                  *, date_of: Callable[[T], date] | None = None, max_gap_days: int = 1) -> list[T]:
    """Collapse consecutive ``hit`` items into one item per run: the max-``score`` one.

    If ``date_of`` is given a run is also broken when consecutive items are more
    than ``max_gap_days`` apart (for sparse series).
    """
    out: list[T] = []
    best: T | None = None
    prev_date: date | None = None
    for it in items:
        d = date_of(it) if date_of else None
        if best is not None and d is not None and prev_date is not None and (d - prev_date).days > max_gap_days:
            out.append(best)
            best = None
        if hit(it):
            if best is None or score(it) > score(best):
                best = it
        elif best is not None:
            out.append(best)
            best = None
        prev_date = d
    if best is not None:
        out.append(best)
    return out


def in_range(d: date, from_date: date | None, to_date: date | None) -> bool:
    return (from_date is None or d >= from_date) and (to_date is None or d <= to_date)


def series_end(last_data: date, to_date: date | None, today: date | None) -> date:
    """End of the daily series: ``to_date`` if given, else max(last data day, today)."""
    if to_date is not None:
        return to_date
    return max(last_data, today or date.today())
