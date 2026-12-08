"""Aerobic decoupling / cardiac drift — the per-run durability metric.

Decoupling = % rise in HR relative to pace (and power) from the first half of a
steady effort to the second. <5% = well-coupled (good aerobic durability). Also
reports EF decline (last third vs first third). Tracked over time, a falling
decoupling at a given intensity = improving durability — the marathon-relevant
"fourth dimension" that EF-across-runs can't see (Smyth et al. 2022, Sports Med;
Jones 2024, J Physiol).

Only meaningful for STEADY efforts (easy/long/tempo) — progressions and intervals
deliberately decouple, so they're excluded by default. Requires details.json
(time-series), so coverage is limited to runs fetched with details.

Method: elapsed-time axis, time-weighted means (sum v*dt / sum hr*dt), warm-up
(first 10 min or km 1.5, whichever is later) and 60 s after any stop excluded, and a
run is only reported as decoupling-valid if pace was steady (CV of GAP < 0.15) and
enough clean data remains. Invalid runs carry decouple_valid=False plus a reason
and no decoupling number.

Caveat: heat, dehydration, fueling and terrain inflate drift independently of
fitness — standardise conditions before comparing across runs.
"""

import statistics
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from garminpy.activities import Activity
from garminpy.efficiency import classify, compute_ef, infer_max_hr
from garminpy.store import DEFAULT_DATA_DIR
from garminpy.timeseries import Sample, detect_stops, load_samples, rolling_mean, weights

STEADY_TYPES = {"easy", "tempo", "long"}
MIN_DURATION_S = 25 * 60      # need enough duration for drift to mean something
WARMUP_S = 600                # exclude first 10 min ...
WARMUP_KM = 1.5               # ... or first 1.5 km, whichever ends later
STOP_EXCLUDE_S = 60           # drop samples this long after a stop (HR recovery)
MAX_GAP_CV = 0.15             # pace steadiness gate (CV of smoothed GAP)
MAX_HALF_PACE_CHANGE = 0.06   # |speed change| between halves; larger = progression/fade, not drift
MIN_USED_S = 15 * 60          # minimum clean seconds needed for a valid number
DECOUPLE_GOOD = 5.0
MIN_SPEED = 0.3


@dataclass
class _Selection:
    idx: list[int]
    w: list[float]            # time weight per selected sample
    used_s: float
    cv_gap: float | None
    warmup_end_s: float


def _prepare(samples: list[Sample], warmup_s: float, warmup_km: float,
             stop_exclude_s: float) -> tuple[list[Sample], _Selection]:
    """Clean samples (0 bpm/0 W -> missing) and select the usable ones."""
    clean = [Sample(**{**s.__dict__,
                       "hr_bpm": s.hr_bpm or None, "power_w": s.power_w or None}) for s in samples]
    w_all = weights(clean)
    stops = detect_stops(clean)
    t0 = clean[0].t_s if clean else 0.0
    warm_end = t0 + warmup_s
    for s in clean:  # km-based warm-up end: first time distance reaches warmup_km
        if s.dist_m is not None and s.dist_m >= warmup_km * 1000:
            warm_end = max(warm_end, s.t_s)
            break
    else:
        warm_end = float("inf")
    gap_sm = rolling_mean(clean, "gap_m_s", 60)
    spd_sm = rolling_mean(clean, "speed_m_s", 60)
    idx, paces = [], []
    for i, s in enumerate(clean):
        if s.t_s < warm_end:
            continue
        if any(st.t_start_s <= s.t_s <= st.t_start_s + st.duration_s + stop_exclude_s for st in stops):
            continue
        v = s.gap_m_s if s.gap_m_s and s.gap_m_s > MIN_SPEED else s.speed_m_s
        if s.hr_bpm is None or not v or v <= MIN_SPEED:
            continue
        idx.append(i)
        sv = gap_sm[i] if gap_sm[i] else spd_sm[i]
        if sv and sv > 0:
            paces.append(1000.0 / sv)
    cv = None
    if len(paces) >= 10:
        m = statistics.fmean(paces)
        cv = statistics.pstdev(paces) / m if m else None
    return clean, _Selection(idx, [w_all[i] for i in idx], sum(w_all[i] for i in idx), cv, warm_end)


def _speed(s: Sample) -> float | None:
    return s.gap_m_s if s.gap_m_s and s.gap_m_s > MIN_SPEED else s.speed_m_s


def _ef_of(samples: list[Sample], idx: list[int], w: list[float], value) -> float | None:
    """Time-weighted EF: (sum v*dt / sum dt) / (sum hr*dt / sum dt) via the shared EF."""
    nv = nh = dv = 0.0
    for i, wi in zip(idx, w):
        v = value(samples[i])
        if v is None:
            continue
        nv += v * wi
        nh += samples[i].hr_bpm * wi
        dv += wi
    if dv <= 0 or nh <= 0:
        return None
    return compute_ef(nv / dv, nh / dv)


def _half_speed_change(samples, sel: _Selection) -> float | None:
    """Relative change in time-weighted GAP speed, second half vs first."""
    if len(sel.idx) < 20:
        return None
    mid = (samples[sel.idx[0]].t_s + samples[sel.idx[-1]].t_s) / 2
    num = [0.0, 0.0]; den = [0.0, 0.0]
    for i, wi in zip(sel.idx, sel.w):
        v = _speed(samples[i])
        if v is None:
            continue
        k = 0 if samples[i].t_s <= mid else 1
        num[k] += v * wi; den[k] += wi
    if not den[0] or not den[1] or not num[0]:
        return None
    return (num[1] / den[1]) / (num[0] / den[0]) - 1.0


def _halves(samples, sel: _Selection, value) -> float | None:
    """Decoupling % of value:HR, first vs second half of the selected elapsed time."""
    if len(sel.idx) < 20:
        return None
    ta, tb = samples[sel.idx[0]].t_s, samples[sel.idx[-1]].t_s
    mid = (ta + tb) / 2
    parts = [([], []), ([], [])]
    for i, wi in zip(sel.idx, sel.w):
        k = 0 if samples[i].t_s <= mid else 1
        parts[k][0].append(i)
        parts[k][1].append(wi)
    e1, e2 = (_ef_of(samples, ii, ww, value) for ii, ww in parts)
    if not e1 or not e2:
        return None
    return (e1 - e2) / e1 * 100.0


@dataclass
class RunDurability:
    date: date
    id: str
    type: str
    distance_km: float
    duration_min: float
    decouple_pace: float | None     # GAP:HR decoupling % (None unless decouple_valid)
    decouple_power: float | None    # power:HR decoupling % (None unless decouple_valid)
    ef_early: float | None
    ef_late: float | None
    ef_decline_pct: float | None
    # added fields
    decouple_valid: bool = False
    reason: str | None = None       # why decoupling is not valid (None when valid)
    used_s: float = 0.0             # clean seconds used
    gap_cv: float | None = None     # CV of 60 s-smoothed GAP over the used samples
    warmup_end_s: float | None = None


def run_durability(a: Activity, base: Path = DEFAULT_DATA_DIR, *,
                   warmup_s: float = WARMUP_S, warmup_km: float = WARMUP_KM,
                   stop_exclude_s: float = STOP_EXCLUDE_S, max_gap_cv: float = MAX_GAP_CV,
                   min_used_s: float = MIN_USED_S) -> RunDurability | None:
    try:
        samples = load_samples(a.id, a.activity_type, base)
    except FileNotFoundError:
        return None
    if len(samples) < 20:
        return None
    clean, sel = _prepare(samples, warmup_s, warmup_km, stop_exclude_s)
    reason = None
    if len(sel.idx) < 20:
        reason = "too few clean samples after excluding warm-up, stops and missing HR"
    elif sel.used_s < min_used_s:
        reason = f"only {sel.used_s / 60:.0f} min of clean data (< {min_used_s / 60:.0f} min)"
    elif sel.cv_gap is None:
        reason = "pace steadiness could not be computed"
    elif sel.cv_gap >= max_gap_cv:
        reason = f"pace not steady (GAP CV {sel.cv_gap:.2f} >= {max_gap_cv:.2f})"
    chg = _half_speed_change(clean, sel) if reason is None else None
    if reason is None and chg is not None and abs(chg) > MAX_HALF_PACE_CHANGE:
        reason = f"pace changed {chg * 100:+.0f}% between halves (progression/fade, not drift)"
    valid = reason is None
    dec_pace = _halves(clean, sel, _speed) if valid else None
    dec_pow = _halves(clean, sel, lambda s: s.power_w) if valid else None
    if valid and dec_pace is None:
        valid, reason = False, "decoupling could not be computed"
    n = len(sel.idx)
    third = max(1, n // 3)
    ef_e = _ef_of(clean, sel.idx[:third], sel.w[:third], _speed) if n else None
    ef_l = _ef_of(clean, sel.idx[-third:], sel.w[-third:], _speed) if n else None
    decline = ((ef_e - ef_l) / ef_e * 100) if (ef_e and ef_l) else None
    r = lambda x, d: round(x, d) if x is not None else None
    if not valid:
        decline = None  # EF halves of a non-steady run are not a durability signal
    return RunDurability(
        a.date, a.id, classify(a), round(a.distance_km, 1), round(a.duration_s / 60, 1),
        r(dec_pace, 1), r(dec_pow, 1), r(ef_e, 2), r(ef_l, 2), r(decline, 1),
        decouple_valid=valid, reason=reason, used_s=round(sel.used_s, 1),
        gap_cv=r(sel.cv_gap, 3),
        warmup_end_s=None if sel.warmup_end_s == float("inf") else round(sel.warmup_end_s, 1),
    )


def durability_runs(acts: list[Activity], base: Path = DEFAULT_DATA_DIR,
                    steady_only: bool = True, min_duration_s: float = MIN_DURATION_S,
                    include_invalid: bool = False, max_hr: float | None = None,
                    **kwargs) -> list[RunDurability]:
    """Per-run durability. Runs whose decoupling is not valid are dropped unless
    include_invalid=True (then they carry decouple_valid=False and a reason)."""
    if max_hr is None:
        max_hr = infer_max_hr(acts)
    out = []
    for a in acts:
        if steady_only and classify(a, max_hr=max_hr) not in STEADY_TYPES:
            continue
        if a.duration_s < min_duration_s:
            continue
        rd = run_durability(a, base, **kwargs)
        if rd is None:
            continue
        rd.type = classify(a, max_hr=max_hr)
        if rd.decouple_valid or include_invalid:
            out.append(rd)
    out.sort(key=lambda r: r.date)
    return out
