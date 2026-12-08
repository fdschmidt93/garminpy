"""Efficiency Factor (EF) analysis — aerobic fitness & durability tracking.

EF = grade-adjusted speed (m/s) / average HR, scaled ×1000 (see compute_ef). Within a run-type,
a rising EF over time = more speed per heartbeat = improving aerobic fitness. It
tracks VO2max / race-prediction trajectories without a lab, and is computable
from the summary alone (no time-series needed), so it covers the full history.

The headline output is the **durability gap** = mean easy-run EF − mean long-run
EF. A large gap means the aerobic engine has outrun the endurance (long runs are
relatively inefficient); when the gap closes, durability has caught up — which,
for a marathon, is the readiness signal that matters most.

Caveats baked into interpretation, not the math:
  * EF drifts slightly with the effort "easy" was run at — trust within-type,
    over-time trends; treat cross-period jumps as directional.
  * EF sags at very slow paces, so ultra-easy long-run shuffles under-read
    (inflating the durability gap). Flagged, not corrected.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date

from garminpy.activities import Activity

EF_SCALE = 1000.0
# Neutral defaults; every one is a parameter of classify()/efficiency_runs().
LONG_RUN_KM = 18.0          # distance that counts as a "long" run (parameter long_run_km)
SPEED_ANAEROBIC_TE = 1.5    # anaerobic training effect that marks a speed session
THRESHOLD_HR_FRAC = 0.88    # avg HR >= this fraction of max HR = threshold effort
TEMPO_HR_FRAC = 0.83        # avg HR >= this fraction of max HR = tempo effort
MIN_KM = 3.0                # ignore very short runs
RUN_TYPES = ["easy", "tempo", "threshold", "speed", "long"]


def compute_ef(speed_m_s: float | None, hr_bpm: float | None) -> float | None:
    """The single EF definition used everywhere: speed (m/s) / HR (bpm) * 1000.
    Pass grade-adjusted speed for GAP-EF. None if either input is missing/<=0."""
    if not speed_m_s or not hr_bpm or speed_m_s <= 0 or hr_bpm <= 0:
        return None
    return speed_m_s / hr_bpm * EF_SCALE


def run_ef_detail(a: Activity) -> tuple[float | None, str | None]:
    """(EF, source) for one run. source is "gap" (avgGradeAdjustedSpeed) or "speed"
    (distance/duration fallback, which is NOT grade-adjusted)."""
    gap = a.raw.get("avgGradeAdjustedSpeed")
    if gap:
        return compute_ef(gap, a.avg_hr), "gap"
    if a.duration_s and a.distance_m:
        return compute_ef(a.distance_m / a.duration_s, a.avg_hr), "speed"
    return None, None


def run_ef(a: Activity) -> float | None:
    """Grade-adjusted EF for one run; falls back to raw speed if GAP missing
    (see run_ef_detail for which one was used)."""
    return run_ef_detail(a)[0]


def infer_max_hr(acts: list[Activity]) -> float | None:
    """Highest max HR observed across the activities (None if none recorded)."""
    vals = [a.max_hr for a in acts if a.max_hr]
    return max(vals) if vals else None


def classify(a: Activity, *, long_run_km: float = LONG_RUN_KM,
             speed_anaerobic_te: float = SPEED_ANAEROBIC_TE,
             max_hr: float | None = None,
             threshold_hr: float | None = None, tempo_hr: float | None = None,
             speed_over_long: bool = False) -> str:
    """Bucket a run into easy / tempo / threshold / speed / long.

    Rule order: long (distance >= long_run_km) wins over speed, so an 18 km+ session
    with intervals is "long"; set speed_over_long=True to test speed first. Then
    speed (anaerobic TE or intensity intervals), then HR bands. HR thresholds are
    absolute bpm (threshold_hr/tempo_hr) or derived from max_hr fractions; with
    neither, HR bands are skipped and non-long/non-speed runs are "easy".
    """
    if threshold_hr is None and max_hr:
        threshold_hr = THRESHOLD_HR_FRAC * max_hr
    if tempo_hr is None and max_hr:
        tempo_hr = TEMPO_HR_FRAC * max_hr
    is_long = a.distance_km >= long_run_km
    is_speed = (a.training_effect_anaerobic or 0) >= speed_anaerobic_te or bool(a.raw.get("hasIntensityIntervals"))
    if speed_over_long and is_speed:
        return "speed"
    if is_long:
        return "long"
    if is_speed:
        return "speed"
    if a.avg_hr is None:
        return "easy"
    if threshold_hr is not None and a.avg_hr >= threshold_hr:
        return "threshold"
    if tempo_hr is not None and a.avg_hr >= tempo_hr:
        return "tempo"
    return "easy"


def run_power_ef(a: Activity) -> float | None:
    """Power:HR — grade-independent economy proxy (W per bpm). Complements EF on
    hilly routes. Note: footpod 'power' is modelled, not measured — read as a
    relative trend, not a calibrated value (Imbach et al. 2020)."""
    if not a.avg_power or not a.avg_hr:
        return None
    return a.avg_power / a.avg_hr


@dataclass
class RunEF:
    date: date
    type: str
    distance_km: float
    avg_hr: float | None
    pace_min_km: float | None
    ef: float
    power_ef: float | None = None
    ef_source: str = "gap"   # "gap" or "speed" (non-grade-adjusted fallback)


def efficiency_runs(acts: list[Activity], *, max_hr: float | None = None,
                    min_km: float = MIN_KM, **classify_kwargs) -> list[RunEF]:
    """EF per run. max_hr defaults to the highest max HR seen in `acts`; extra kwargs
    go to classify() (long_run_km, threshold_hr, tempo_hr, ...)."""
    if max_hr is None and "threshold_hr" not in classify_kwargs:
        max_hr = infer_max_hr(acts)
    out = []
    for a in acts:
        if a.distance_km < min_km:
            continue
        ef, src = run_ef_detail(a)
        if ef is None:
            continue
        pef = run_power_ef(a)
        out.append(RunEF(a.date, classify(a, max_hr=max_hr, **classify_kwargs), round(a.distance_km, 1),
                         a.avg_hr, a.pace_min_per_km, round(ef, 2), round(pef, 3) if pef else None,
                         src or "gap"))
    out.sort(key=lambda r: r.date)
    return out


def _period_key(d: date, by: str) -> str:
    if by == "week":
        iso = d.isocalendar()
        return f"{iso.year}-W{iso.week:02d}"
    return d.strftime("%Y-%m")


def _mean(xs: list[float]) -> float | None:
    return round(sum(xs) / len(xs), 2) if xs else None


def by_period(runs: list[RunEF], by: str = "month") -> list[dict]:
    """EF aggregated per period, broken out by run-type, with the durability gap."""
    periods: dict[str, list[RunEF]] = defaultdict(list)
    for r in runs:
        periods[_period_key(r.date, by)].append(r)

    rows = []
    for p in sorted(periods):
        pruns = periods[p]
        row = {"period": p, "n": len(pruns), "all_ef": _mean([r.ef for r in pruns]),
               "n_speed_fallback": sum(1 for r in pruns if r.ef_source == "speed")}
        for t in RUN_TYPES:
            tr = [r for r in pruns if r.type == t]
            row[t] = {"ef": _mean([r.ef for r in tr]), "n": len(tr)} if tr else None
        easy, lng = row["easy"], row["long"]
        row["durability_gap"] = round(easy["ef"] - lng["ef"], 2) if (easy and lng) else None
        rows.append(row)
    return rows


def efficiency_summary(runs: list[RunEF], by: str = "month") -> dict:
    """Overall stats: current vs peak easy-EF, and the durability gap."""
    if not runs:
        return {}
    periods = by_period(runs, by)
    easy = [r.ef for r in runs if r.type == "easy"]
    lng = [r.ef for r in runs if r.type == "long"]
    easy_by_period = [(p["period"], p["easy"]["ef"]) for p in periods if p["easy"]]
    peak = max(easy_by_period, key=lambda x: x[1]) if easy_by_period else None
    latest = easy_by_period[-1] if easy_by_period else None
    gap = round(_mean(easy) - _mean(lng), 2) if (easy and lng) else None
    pef = [r.power_ef for r in runs if r.power_ef]
    return {
        "n_runs": len(runs),
        "n_speed_fallback": sum(1 for r in runs if r.ef_source == "speed"),
        "mean_ef": _mean([r.ef for r in runs]),
        "mean_power_ef": _mean(pef),
        "easy_ef": _mean(easy),
        "long_ef": _mean(lng),
        "durability_gap": gap,
        "peak_easy_ef": {"period": peak[0], "ef": peak[1]} if peak else None,
        "latest_easy_ef": {"period": latest[0], "ef": latest[1]} if latest else None,
        "off_peak": round(peak[1] - latest[1], 2) if (peak and latest) else None,
    }
