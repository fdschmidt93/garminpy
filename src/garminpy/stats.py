"""Pure aggregation helpers behind the `analyse` commands.

Everything here returns dataclasses with numeric fields (paces in seconds per
km, durations in seconds); formatting happens at the CLI edge.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import date

from garminpy.activities import Activity, Lap

ZONE_LABELS = {1: "Easy", 2: "Aerobic", 3: "Tempo", 4: "Threshold", 5: "VO2max"}


def _mean(xs: list[float]) -> float | None:
    return sum(xs) / len(xs) if xs else None


def _r(x: float | None, nd: int = 1) -> float | None:
    return None if x is None else round(x, nd)


def pace_s(a: Activity) -> float | None:
    p = a.pace_min_per_km
    return None if p is None else p * 60


# ── list ───────────────────────────────────────────────────────────────────

@dataclass
class ActivityRow:
    id: str
    date: date
    name: str
    distance_km: float
    duration_s: float
    pace_s_per_km: float | None
    avg_hr_bpm: float | None
    max_hr_bpm: float | None
    avg_cadence_spm: float | None
    avg_power_w: float | None
    elevation_gain_m: float | None
    training_load: float | None
    location: str | None
    activity_type: str = "running"
    sport: str = "running"


def activity_rows(acts: list[Activity]) -> list[ActivityRow]:
    return [
        ActivityRow(
            id=a.id, date=a.date, name=a.name, distance_km=round(a.distance_km, 2),
            duration_s=round(a.duration_s, 1), pace_s_per_km=_r(pace_s(a), 1),
            avg_hr_bpm=a.avg_hr, max_hr_bpm=a.max_hr, avg_cadence_spm=a.avg_cadence,
            avg_power_w=a.avg_power, elevation_gain_m=a.elevation_gain,
            training_load=_r(a.training_load, 1), location=a.location,
            activity_type=a.activity_type, sport=a.sport,
        )
        for a in acts
    ]


# ── summary ────────────────────────────────────────────────────────────────

@dataclass
class Summary:
    period_from: date
    period_to: date
    count: int
    total_distance_km: float
    total_duration_s: float
    total_elevation_gain_m: float
    total_calories: float
    avg_distance_km: float
    avg_pace_s_per_km: float | None       # distance-weighted (total time / total distance)
    avg_hr_bpm: float | None
    avg_cadence_spm: float | None
    avg_power_w: float | None
    avg_training_load: float | None
    longest_run_km: float
    fastest_pace_s_per_km: float | None
    runs_per_week: float


def summarize(acts: list[Activity]) -> Summary | None:
    if not acts:
        return None
    acts = sorted(acts, key=lambda a: a.start_time)
    dist = sum(a.distance_km for a in acts)
    dur = sum(a.duration_s for a in acts)
    paces = [p for p in (pace_s(a) for a in acts) if p is not None]
    span_days = (acts[-1].date - acts[0].date).days
    return Summary(
        period_from=acts[0].date,
        period_to=acts[-1].date,
        count=len(acts),
        total_distance_km=round(dist, 1),
        total_duration_s=round(dur),
        total_elevation_gain_m=round(sum(a.elevation_gain or 0 for a in acts)),
        total_calories=round(sum(a.calories or 0 for a in acts)),
        avg_distance_km=round(dist / len(acts), 1),
        avg_pace_s_per_km=_r(dur / dist, 1) if dist > 0 else None,
        avg_hr_bpm=_r(_mean([a.avg_hr for a in acts if a.avg_hr is not None])),
        avg_cadence_spm=_r(_mean([a.avg_cadence for a in acts if a.avg_cadence is not None])),
        avg_power_w=_r(_mean([a.avg_power for a in acts if a.avg_power is not None])),
        avg_training_load=_r(_mean([a.training_load for a in acts if a.training_load is not None])),
        longest_run_km=round(max(a.distance_km for a in acts), 1),
        fastest_pace_s_per_km=_r(min(paces), 1) if paces else None,
        runs_per_week=round(len(acts) / ((span_days + 1) / 7), 1),
    )


# ── weekly ─────────────────────────────────────────────────────────────────

@dataclass
class WeekRow:
    week: str
    runs: int
    distance_km: float
    duration_s: float
    avg_pace_s_per_km: float | None
    avg_hr_bpm: float | None
    training_load: float | None


def weekly(acts: list[Activity]) -> list[WeekRow]:
    weeks: dict[str, list[Activity]] = defaultdict(list)
    for a in acts:
        iso = a.date.isocalendar()
        weeks[f"{iso.year}-W{iso.week:02d}"].append(a)
    rows = []
    for key in sorted(weeks):
        w = weeks[key]
        dist = sum(a.distance_km for a in w)
        dur = sum(a.duration_s for a in w)
        loads = [a.training_load for a in w if a.training_load is not None]
        rows.append(WeekRow(
            week=key, runs=len(w), distance_km=round(dist, 1), duration_s=round(dur),
            avg_pace_s_per_km=_r(dur / dist, 1) if dist > 0 else None,
            avg_hr_bpm=_r(_mean([a.avg_hr for a in w if a.avg_hr is not None])),
            training_load=_r(sum(loads), 1) if loads else None,
        ))
    return rows


# ── progress ───────────────────────────────────────────────────────────────

def rolling_mean(values: list[float | None], n: int) -> list[float | None]:
    """Mean over the last ``n`` consecutive entries (None entries skipped).

    Emitted only once ``n`` entries exist and at least half of them are present;
    0 is a real value, not missing.
    """
    n = max(1, n)
    need = math.ceil(n / 2)
    out: list[float | None] = []
    for i in range(len(values)):
        if i + 1 < n:
            out.append(None)
            continue
        present = [v for v in values[i - n + 1:i + 1] if v is not None]
        out.append(sum(present) / len(present) if len(present) >= need else None)
    return out


@dataclass
class ProgressRow:
    date: date
    distance_km: float
    pace_s_per_km: float | None
    rolling_pace_s_per_km: float | None
    avg_hr_bpm: float | None
    rolling_hr_bpm: float | None
    avg_power_w: float | None
    rolling_power_w: float | None
    avg_cadence_spm: float | None
    rolling_cadence_spm: float | None


def progress(acts: list[Activity], window: int) -> list[ProgressRow]:
    paces = [pace_s(a) for a in acts]
    hrs = [a.avg_hr for a in acts]
    pw = [a.avg_power for a in acts]
    cad = [a.avg_cadence for a in acts]
    rp, rh, rw, rc = (rolling_mean(v, window) for v in (paces, hrs, pw, cad))
    return [
        ProgressRow(
            date=a.date, distance_km=round(a.distance_km, 1),
            pace_s_per_km=_r(paces[i], 1), rolling_pace_s_per_km=_r(rp[i], 1),
            avg_hr_bpm=hrs[i], rolling_hr_bpm=_r(rh[i]),
            avg_power_w=pw[i], rolling_power_w=_r(rw[i], 0),
            avg_cadence_spm=cad[i], rolling_cadence_spm=_r(rc[i]),
        )
        for i, a in enumerate(acts)
    ]


# ── zones ──────────────────────────────────────────────────────────────────

@dataclass
class ZoneRow:
    zone: int
    label: str
    time_s: float
    percent: float


def zones(acts: list[Activity]) -> list[ZoneRow]:
    totals = {z: 0.0 for z in range(1, 6)}
    for a in acts:
        for z, secs in a.hr_zones_seconds.items():
            if z in totals:
                totals[z] += secs
    total = sum(totals.values())
    if total <= 0:
        return []
    return [ZoneRow(z, ZONE_LABELS[z], round(totals[z]), round(totals[z] / total * 100, 1)) for z in range(1, 6)]


# ── splits ─────────────────────────────────────────────────────────────────

@dataclass
class SplitRow:
    lap: int
    distance_m: float
    duration_s: float
    pace_s_per_km: float | None
    avg_hr_bpm: float | None
    max_hr_bpm: float | None
    cadence_spm: float | None
    power_w: float | None
    elevation_gain_m: float | None
    gct_ms: float | None
    stride_length_cm: float | None


def split_rows(laps: list[Lap]) -> list[SplitRow]:
    return [
        SplitRow(
            lap=lap.index, distance_m=round(lap.distance_m), duration_s=round(lap.duration_s, 1),
            pace_s_per_km=None if lap.pace_min_per_km is None else round(lap.pace_min_per_km * 60, 1),
            avg_hr_bpm=lap.avg_hr, max_hr_bpm=lap.max_hr, cadence_spm=lap.avg_cadence,
            power_w=lap.avg_power, elevation_gain_m=lap.elevation_gain,
            gct_ms=lap.ground_contact_time, stride_length_cm=lap.avg_stride_length,
        )
        for lap in laps
    ]
