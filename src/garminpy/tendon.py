"""Tendon mechanical-load model and acute:chronic spike detection.

The cardiovascular load Garmin reports (``activityTrainingLoad``) tracks how hard
the *engine* worked. Tendons don't care about heart rate — they care about
mechanical loading: how far you ran, how hard each foot-strike hit, how much
eccentric (downhill) braking they absorbed, and how long each ground contact
lasted. This module estimates that mechanical load per run, then tracks it as an
acute (7-day) vs chronic (28-day) ratio so that *ramp spikes* — the pattern
behind load-driven tendinopathy — become visible.

Model (per run):

    mech_load = distance_km × intensity_mult × descent_mult × cadence_mult

    intensity_mult  faster running → higher per-step tendon force.
                    Scaled off grade-adjusted pace vs an easy reference.
    descent_mult    downhill running loads tendons eccentrically (a specific
                    aggravator of peroneal and Achilles tendinopathy).
                    Scaled off metres of descent per km.
    cadence_mult    lower cadence → longer ground contact → higher peak force
                    per step. High cadence is protective (multiplier < 1).

All weights are first-pass and documented as constants below so they can be
recalibrated once subjective pain data is available to fit against.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

from garminpy.activities import Activity
from garminpy.windows import (
    ACUTE_DAYS, CHRONIC_DAYS, ACWR_HIGH, ACWR_DANGER, collapse_runs, daily_series,
    in_range, iso_week, rolling_acwr, series_end,
)

# ── Model constants (first-pass; recalibrate against symptom data) ──────────
REF_EASY_PACE = 6.0          # min/km — intensity multiplier == 1.0 here
REF_CADENCE = 180.0          # spm — cadence multiplier == 1.0 here
W_DESCENT = 0.5              # eccentric weight per 10 m/km of descent
INTENSITY_CLAMP = (0.8, 1.8)
CADENCE_CLAMP = (0.85, 1.2)
DESCENT_CLAMP = (1.0, 3.0)

LONG_RUN_JUMP = 1.25       # single run vs trailing-21d longest run
LONG_RUN_LOOKBACK = 21
LONG_RUN_MIN_KM = 12.0     # don't flag jumps on short runs


def _clamp(x: float, bounds: tuple[float, float]) -> float:
    return max(bounds[0], min(bounds[1], x))


def _intensity_mult(a: Activity) -> float:
    gas = a.raw.get("avgGradeAdjustedSpeed")
    pace = (1000 / gas) / 60 if gas and gas > 0 else a.pace_min_per_km
    if not pace or pace <= 0:
        return 1.0
    return _clamp(REF_EASY_PACE / pace, INTENSITY_CLAMP)


def _descent_mult(a: Activity) -> float:
    if not a.elevation_loss or a.distance_km <= 0:
        return 1.0
    desc_per_km = a.elevation_loss / a.distance_km
    return _clamp(1 + W_DESCENT * desc_per_km / 10, DESCENT_CLAMP)


def _cadence_mult(a: Activity) -> float:
    if not a.avg_cadence or a.avg_cadence <= 0:
        return 1.0
    return _clamp(REF_CADENCE / a.avg_cadence, CADENCE_CLAMP)


def run_tendon_load(a: Activity) -> dict:
    """Mechanical tendon load for a single run, with its components."""
    intensity = _intensity_mult(a)
    descent = _descent_mult(a)
    cadence = _cadence_mult(a)
    mech_load = a.distance_km * intensity * descent * cadence
    return {
        "date": a.date,
        "id": a.id,
        "name": a.name,
        "distance_km": round(a.distance_km, 2),
        "pace": a.pace_min_per_km,
        "descent_m": round(a.elevation_loss) if a.elevation_loss else 0,
        "descent_per_km": round(a.elevation_loss / a.distance_km, 1) if (a.elevation_loss and a.distance_km) else 0.0,
        "intensity_mult": round(intensity, 3),
        "descent_mult": round(descent, 3),
        "cadence_mult": round(cadence, 3),
        "mech_load": round(mech_load, 2),
    }


@dataclass
class DailyLoad:
    date: date
    mech_load: float
    runs: int
    acute: float            # 7-day sum
    chronic: float | None   # 28-day weekly average
    acwr: float | None      # coupled (acute inside chronic)
    low_base: bool          # chronic < 40% of trailing-90d median chronic
    acwr_uncoupled: float | None = None   # acute vs preceding 21d weekly average
    ratio_reliable: bool = False          # False in warm-up / after layoffs


def _mech(a: Activity) -> float:
    return a.distance_km * _intensity_mult(a) * _descent_mult(a) * _cadence_mult(a)


def tendon_series(acts: list[Activity], *, from_date: date | None = None,
                  to_date: date | None = None, today: date | None = None) -> list[DailyLoad]:
    """Daily mechanical load with rolling acute (7d) / chronic (28d) / ACWR.

    Pass the FULL activity history. The daily series runs from the first run to
    ``to_date`` (or max(last run, today): trailing rest days count as zero so
    "current" ACWR is current); only rows within [from_date, to_date] are
    returned. ACWR is None during the first 28 days; ``ratio_reliable`` is False
    during the first 21 days and when chronic is < 40% of its trailing-90d median
    (e.g. after a layoff). Runs after ``to_date`` are ignored.
    """
    if not acts:
        return []
    by_date: dict[date, float] = defaultdict(float)
    cnt: dict[date, int] = defaultdict(int)
    for a in acts:
        by_date[a.date] += _mech(a)
        cnt[a.date] += 1
    start = min(by_date)
    end = series_end(max(by_date), to_date, today)
    if end < start:
        return []
    days = daily_series(by_date, start, end)
    pts = rolling_acwr([v for _, v in days], ACUTE_DAYS, CHRONIC_DAYS)
    out = []
    for (day, v), p in zip(days, pts):
        if not in_range(day, from_date, to_date):
            continue
        out.append(DailyLoad(day, v, cnt.get(day, 0), p.acute,
                             p.chronic if p.history_days >= CHRONIC_DAYS else None,
                             p.acwr, p.low_base, p.acwr_uncoupled, p.ratio_reliable))
    return out


@dataclass
class SpikeEvent:
    date: date
    kind: str          # "long_run_jump" | "acwr_high" | "acwr_danger" | "low_base"
    detail: str        # human message (convenience; raw fields below)
    value: float       # jump ratio, or peak ACWR
    acute: float | None = None
    chronic: float | None = None
    distance_km: float | None = None
    prior_max_km: float | None = None


def detect_spikes(acts: list[Activity], series: list[DailyLoad], *, from_date: date | None = None,
                  to_date: date | None = None, today: date | None = None) -> list[SpikeEvent]:
    """Surface single-session long-run jumps and sustained ACWR spikes.

    Long-run jumps look back 21 days over ALL ``acts`` (so ``from_date`` does not
    hide the prior history). ACWR runs >= ACWR_HIGH collapse to one event at the
    peak: ``acwr_danger`` if the peak >= ACWR_DANGER else ``acwr_high``. Runs
    where the ratio is unreliable (warm-up/layoff) yield a ``low_base`` event
    instead; HIGH/DANGER are suppressed there. Events are filtered to the range.
    """
    events: list[SpikeEvent] = []
    ordered = sorted(acts, key=lambda a: a.start_time)
    for i, a in enumerate(ordered):
        if a.distance_km < LONG_RUN_MIN_KM or not in_range(a.date, from_date, to_date):
            continue
        window_start = a.date - timedelta(days=LONG_RUN_LOOKBACK)
        prior = [p.distance_km for p in ordered[:i] if window_start <= p.date < a.date]
        if not prior:
            continue
        prev_max = max(prior)
        if prev_max > 0 and a.distance_km >= LONG_RUN_JUMP * prev_max:
            events.append(SpikeEvent(
                a.date, "long_run_jump", f"{a.distance_km:.1f}km vs {prev_max:.1f}km 21d-max",
                a.distance_km / prev_max, distance_km=a.distance_km, prior_max_km=prev_max))

    for reliable, rel_series in ((True, series), (False, series)):
        peaks = collapse_runs(
            rel_series, lambda d: d.acwr is not None and d.acwr >= ACWR_HIGH and d.ratio_reliable == reliable,
            lambda d: d.acwr, date_of=lambda d: d.date)
        for p in peaks:
            if not in_range(p.date, from_date, to_date):
                continue
            kind = ("acwr_danger" if p.acwr >= ACWR_DANGER else "acwr_high") if reliable else "low_base"
            suffix = "" if reliable else " (unreliable: low chronic base)"
            events.append(SpikeEvent(
                p.date, kind, f"ACWR {p.acwr:.2f} (acute {p.acute:.0f} vs chronic {p.chronic:.0f}/wk){suffix}",
                p.acwr, acute=p.acute, chronic=p.chronic))
    events.sort(key=lambda e: e.date)
    return events


@dataclass
class WeeklyTendon:
    week: str
    runs: int
    mech_load: float
    acute: float                  # as of the last day of the week in the series
    chronic: float | None
    acwr: float | None            # as of last day
    acwr_uncoupled: float | None
    ratio_reliable: bool          # as of last day
    low_base: bool                # any day in the week
    peak_acwr: float | None       # max daily ACWR within the week (any reliability)
    peak_acwr_reliable: float | None
    n_days_with_data: int         # days with at least one run
    n_days: int                   # days of the week present in the series


def weekly_rollup(series: list[DailyLoad], *, from_date: date | None = None,
                  to_date: date | None = None, today: date | None = None) -> list[WeeklyTendon]:
    """Aggregate the daily series into ISO weeks (only days within the range)."""
    weeks: dict[str, list[DailyLoad]] = defaultdict(list)
    for d in series:
        if in_range(d.date, from_date, to_date):
            weeks[iso_week(d.date)].append(d)
    rows = []
    for key in sorted(weeks):
        days = weeks[key]
        last = days[-1]
        rows.append(WeeklyTendon(
            week=key, runs=sum(d.runs for d in days), mech_load=sum(d.mech_load for d in days),
            acute=last.acute, chronic=last.chronic, acwr=last.acwr,
            acwr_uncoupled=last.acwr_uncoupled, ratio_reliable=last.ratio_reliable,
            low_base=any(d.low_base for d in days),
            peak_acwr=max((d.acwr for d in days if d.acwr is not None), default=None),
            peak_acwr_reliable=max((d.acwr for d in days if d.acwr is not None and d.ratio_reliable), default=None),
            n_days_with_data=sum(1 for d in days if d.runs), n_days=len(days)))
    return rows
