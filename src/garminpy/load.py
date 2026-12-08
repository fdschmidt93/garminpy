"""Cardiovascular training-load model: acute:chronic workload ratio (ACWR).

Companion to ``tendon.py``. Where tendon.py models *mechanical* load on the
chassis, this tracks *cardiovascular* load on the engine.

Garmin already computes a Firstbeat EPOC-based ACWR every day and stores it in
the ``training_status`` metric (``acuteTrainingLoadDTO``):

    dailyTrainingLoadAcute            ~7-day exponentially-weighted load
    dailyTrainingLoadChronic          ~28-day exponentially-weighted load
    dailyAcuteChronicWorkloadRatio    the authoritative ACWR
    acwrStatus                        Garmin's classification (LOW/OPTIMAL/HIGH/…)
    min/maxTrainingLoadChronic        the productive chronic-load band

So this module primarily *surfaces that authoritative series*, and additionally
recomputes a simple 7d:28d ACWR from per-activity ``activityTrainingLoad`` using
the **same windowing as tendon.py**, so the engine and the chassis can be
compared on equal terms (and so the local computation can be sanity-checked
against the watch).
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from statistics import median

from garminpy.activities import Activity
from garminpy.store import load as store_load, list_dates
from garminpy.windows import (
    ACUTE_DAYS, CHRONIC_DAYS, ACWR_HIGH, ACWR_DANGER, ACWR_LOW, GARMIN_OPTIMAL_MAX,
    MIN_HISTORY_DAYS, LOW_BASE_FRAC, BASE_LOOKBACK_DAYS, STALE_AFTER_DAYS,
    collapse_runs, daily_series, in_range, iso_week, rolling_acwr, series_end,
)

__all__ = [
    "ACUTE_DAYS", "CHRONIC_DAYS", "ACWR_HIGH", "ACWR_DANGER", "ACWR_LOW", "GARMIN_OPTIMAL_MAX",
    "GarminLoad", "garmin_load_series", "current_garmin_load", "ComputedLoad", "computed_load_series",
    "WeeklyLoad", "weekly_load", "LoadEvent", "detect_load_spikes",
]


# ── Garmin's authoritative daily ACWR (from training_status) ────────────────

@dataclass
class GarminLoad:
    date: date
    acute: float | None
    chronic: float | None
    acwr: float | None
    status: str | None
    chronic_min: float | None
    chronic_max: float | None
    age_days: int = 0              # today - date
    stale: bool = False            # age_days > 3: do not treat as "current"
    ratio_reliable: bool = True    # False early in history or when chronic collapsed vs trailing 90d


def _acute_dto(payload: dict) -> dict | None:
    """Pull acuteTrainingLoadDTO out of a training_status payload (device id varies)."""
    try:
        ts = payload["mostRecentTrainingStatus"]["latestTrainingStatusData"]
    except (KeyError, TypeError):
        return None
    if not ts:
        return None
    for dev in ts.values():
        dto = (dev or {}).get("acuteTrainingLoadDTO")
        if dto and dto.get("dailyAcuteChronicWorkloadRatio") is not None:
            return dto
    return None


def garmin_load_series(data_dir: Path, from_date: date | None = None, to_date: date | None = None,
                       today: date | None = None) -> list[GarminLoad]:
    """Read the daily Garmin ACWR series from the training_status store.

    Reliability is judged on the full stored history; only rows within
    [from_date, to_date] are returned. Days without a stored row are NOT
    forward-filled; each row carries ``age_days``/``stale`` relative to ``today``
    (the latest row can be weeks old: check ``stale`` before calling it current,
    or use ``current_garmin_load``).
    """
    today = today or date.today()
    series: list[GarminLoad] = []
    for d in list_dates("training_status", data_dir):
        if to_date and d > to_date:
            continue
        payload = store_load("training_status", d, data_dir)
        dto = _acute_dto(payload) if payload else None
        if not dto:
            continue
        age = (today - d).days
        series.append(GarminLoad(
            date=d,
            acute=dto.get("dailyTrainingLoadAcute"),
            chronic=dto.get("dailyTrainingLoadChronic"),
            acwr=dto.get("dailyAcuteChronicWorkloadRatio"),
            status=dto.get("acwrStatus"),
            chronic_min=dto.get("minTrainingLoadChronic"),
            chronic_max=dto.get("maxTrainingLoadChronic"),
            age_days=age, stale=age > STALE_AFTER_DAYS,
        ))
    series.sort(key=lambda g: g.date)
    first = series[0].date if series else None
    for i, g in enumerate(series):
        prior = [h.chronic for h in series[:i] if h.chronic is not None
                 and 0 < (g.date - h.date).days <= BASE_LOOKBACK_DAYS]
        low = bool(prior) and g.chronic is not None and g.chronic < LOW_BASE_FRAC * median(prior)
        g.ratio_reliable = (first is not None and (g.date - first).days + 1 >= MIN_HISTORY_DAYS and not low)
    return [g for g in series if in_range(g.date, from_date, to_date)]


def current_garmin_load(series: list[GarminLoad]) -> GarminLoad | None:
    """Latest Garmin row, or None if it is stale (never silently forward-filled)."""
    if series and not series[-1].stale:
        return series[-1]
    return None


# ── Local 7d:28d ACWR from per-activity training load ───────────────────────

@dataclass
class ComputedLoad:
    date: date
    load: float
    sessions: int
    acute: float
    chronic: float
    acwr: float | None             # coupled: acute window is inside chronic
    low_base: bool                 # chronic < 40% of trailing-90d median chronic
    acwr_uncoupled: float | None = None   # acute 7d vs preceding 21d weekly average
    ratio_reliable: bool = False
    n_missing_load: int = 0        # sessions that day without a training_load value


def computed_load_series(acts: list[Activity], *, from_date: date | None = None,
                         to_date: date | None = None, today: date | None = None) -> list[ComputedLoad]:
    """Recompute ACWR from summed activityTrainingLoad, same windows as tendon.py.

    Pass the FULL history; the series extends to ``to_date`` (or max(last
    activity, today)) with trailing rest days as zero load, and only rows in
    [from_date, to_date] are returned. Activities with ``training_load`` None
    are treated as missing (contribute nothing but are counted in
    ``n_missing_load``).
    """
    if not acts:
        return []
    by_date: dict[date, float] = defaultdict(float)
    cnt: dict[date, int] = defaultdict(int)
    miss: dict[date, int] = defaultdict(int)
    for a in acts:
        cnt[a.date] += 1
        if a.training_load is None:
            miss[a.date] += 1
        else:
            by_date[a.date] += a.training_load
    start = min(cnt)
    end = series_end(max(cnt), to_date, today)
    if end < start:
        return []
    days = daily_series(by_date, start, end)
    pts = rolling_acwr([v for _, v in days], ACUTE_DAYS, CHRONIC_DAYS)
    return [
        ComputedLoad(day, v, cnt.get(day, 0), p.acute, p.chronic, p.acwr, p.low_base,
                     p.acwr_uncoupled, p.ratio_reliable, miss.get(day, 0))
        for (day, v), p in zip(days, pts) if in_range(day, from_date, to_date)
    ]


# ── Weekly merge + spike detection ──────────────────────────────────────────

@dataclass
class WeeklyLoad:
    week: str
    sessions: int
    wk_load: float
    acute: float | None            # Garmin, last row of the week
    chronic: float | None
    acwr: float | None
    status: str | None
    my_acwr: float | None          # computed (coupled), last day of week
    my_acwr_uncoupled: float | None
    low_base: bool
    ratio_reliable: bool           # computed ratio on the last day
    peak_acwr: float | None        # Garmin peak within the week
    my_peak_acwr: float | None     # computed peak within the week
    n_missing_load: int            # sessions without training_load
    n_garmin_days: int             # days with a Garmin row
    n_days_with_data: int          # days with at least one session


def weekly_load(garmin: list[GarminLoad], computed: list[ComputedLoad], *, from_date: date | None = None,
                to_date: date | None = None, today: date | None = None) -> list[WeeklyLoad]:
    """Align Garmin's authoritative ACWR and the local computation by ISO week."""
    g_by_week: dict[str, list[GarminLoad]] = defaultdict(list)
    for g in garmin:
        if g.acwr is not None and in_range(g.date, from_date, to_date):
            g_by_week[iso_week(g.date)].append(g)
    c_by_week: dict[str, list[ComputedLoad]] = defaultdict(list)
    for c in computed:
        if in_range(c.date, from_date, to_date):
            c_by_week[iso_week(c.date)].append(c)

    rows = []
    for week in sorted(set(g_by_week) | set(c_by_week)):
        gs = g_by_week.get(week, [])
        cs = c_by_week.get(week, [])
        g_last = gs[-1] if gs else None
        c_last = cs[-1] if cs else None
        rows.append(WeeklyLoad(
            week=week,
            sessions=sum(c.sessions for c in cs),
            wk_load=sum(c.load for c in cs),
            acute=g_last.acute if g_last else None,
            chronic=g_last.chronic if g_last else None,
            acwr=g_last.acwr if g_last else None,
            status=g_last.status if g_last else None,
            my_acwr=c_last.acwr if c_last else None,
            my_acwr_uncoupled=c_last.acwr_uncoupled if c_last else None,
            low_base=any(c.low_base for c in cs),
            ratio_reliable=c_last.ratio_reliable if c_last else False,
            peak_acwr=max((g.acwr for g in gs), default=None),
            my_peak_acwr=max((c.acwr for c in cs if c.acwr is not None), default=None),
            n_missing_load=sum(c.n_missing_load for c in cs),
            n_garmin_days=len(gs),
            n_days_with_data=sum(1 for c in cs if c.sessions),
        ))
    return rows


@dataclass
class LoadEvent:
    date: date
    kind: str       # "acwr_high" | "acwr_danger" | "detraining" | "low_base"
    detail: str     # human message (convenience)
    value: float    # peak (or trough) Garmin ACWR
    acute: float | None = None
    chronic: float | None = None
    status: str | None = None


def _fmt_ev(g: GarminLoad, what: str) -> str:
    a = f"{g.acute:.0f}" if g.acute is not None else "?"
    c = f"{g.chronic:.0f}" if g.chronic is not None else "?"
    return f"ACWR {g.acwr:.2f} ({g.status}); {what} (acute {a} vs chronic {c})"


def detect_load_spikes(garmin: list[GarminLoad], *, from_date: date | None = None,
                       to_date: date | None = None, today: date | None = None) -> list[LoadEvent]:
    """Collapse runs of high-ACWR and detraining days into single events.

    High: Garmin ACWR >= ACWR_HIGH, except days Garmin itself labels OPTIMAL
    below ACWR_DANGER. ``acwr_danger`` if the run peaks >= ACWR_DANGER, else
    ``acwr_high``. Unreliable days (``ratio_reliable`` False) emit a distinct
    ``low_base`` event instead of high/danger. Detraining: ACWR < ACWR_LOW with
    chronic > 0 and a reliable base. Events are filtered to the range.
    """
    def is_high(g: GarminLoad) -> bool:
        if g.acwr is None or g.acwr < ACWR_HIGH:
            return False
        return not (g.status == "OPTIMAL" and g.acwr < ACWR_DANGER)

    def ev(g: GarminLoad, kind: str, what: str) -> LoadEvent:
        return LoadEvent(g.date, kind, _fmt_ev(g, what), g.acwr, g.acute, g.chronic, g.status)

    events: list[LoadEvent] = []
    for g in collapse_runs(garmin, lambda g: is_high(g) and g.ratio_reliable, lambda g: g.acwr,
                           date_of=lambda g: g.date):
        events.append(ev(g, "acwr_danger" if g.acwr >= ACWR_DANGER else "acwr_high", "ramp"))
    for g in collapse_runs(garmin, lambda g: is_high(g) and not g.ratio_reliable, lambda g: g.acwr,
                           date_of=lambda g: g.date):
        events.append(ev(g, "low_base", "unreliable: low chronic base"))
    for g in collapse_runs(garmin, lambda g: g.acwr is not None and g.acwr < ACWR_LOW
                           and (g.chronic or 0) > 0 and g.ratio_reliable,
                           lambda g: -g.acwr, date_of=lambda g: g.date):
        events.append(ev(g, "detraining", "fitness bleeding"))
    events = [e for e in events if in_range(e.date, from_date, to_date)]
    events.sort(key=lambda e: e.date)
    return events
