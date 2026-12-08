"""Matched-pace comparison metrics and the one-call run report."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from garminpy.store import DEFAULT_DATA_DIR
from garminpy.timeseries import (
    HrArtifact, Sample, Split, Stop, detect_hr_artifacts, detect_stops, hr_at,
    load_samples, select_steady, select_steady_idx, splits as make_splits,
    weighted_mean, weights, rolling_mean,
)

DEFAULT_HR_PACE_SLOPE = -0.178   # bpm per (s/km); pooled within-run estimate from one athlete. Recompute yours with pooled_hr_pace_slope().
                                 # Negative: slower pace (more s/km) -> lower HR.
REPORT_HR_MINUTES = (2, 3, 4, 5, 6, 8, 10, 15)


@dataclass
class SteadyMetrics:
    activity_id: str
    date: str
    n_samples: int
    pace_s_per_km: float
    hr_bpm: float
    m_per_beat: float
    w_per_bpm: float | None
    cadence_spm: float | None
    gct_ms: float | None
    stride_cm: float | None
    hr_at_ref_bpm: float | None
    ref_pace_s_per_km: float | None
    drift_bpm: float | None
    decoupling_pct: float | None


@dataclass
class RunReport:
    activity_id: str
    date: str
    name: str
    distance_km: float
    duration_s: float
    moving_s: float | None
    avg_hr_bpm: float | None
    max_hr_bpm: float | None
    training_load: float | None
    splits: list[Split]
    stops: list[Stop]
    hr_at_minutes: dict
    artifacts: list[HrArtifact]
    steady: SteadyMetrics | None
    decoupling_pct: float | None
    avg_hr_excluding_artifacts_bpm: float | None


def normalise_hr(hr_bpm: float, pace_s_per_km: float, ref_pace_s_per_km: float = 350,
                 slope: float = DEFAULT_HR_PACE_SLOPE) -> float:
    """HR the runner would be expected to show at the reference pace."""
    return hr_bpm + slope * (ref_pace_s_per_km - pace_s_per_km)


def _gap_speed(s: Sample) -> float | None:
    return s.gap_m_s if s.gap_m_s is not None else s.speed_m_s


def _ef_halves(sel: list[Sample]) -> float | None:
    """(EF_first - EF_second)/EF_first * 100, halves split by cumulative time weight."""
    if len(sel) < 4:
        return None
    w = weights(sel)
    half = sum(w) / 2
    acc = 0.0
    cut = len(sel)
    for i, wi in enumerate(w):
        acc += wi
        if acc >= half:
            cut = i + 1
            break
    efs = []
    for part in (sel[:cut], sel[cut:]):
        if not part:
            return None
        pw = weights(part)
        v = _wm_fn(part, pw, _gap_speed)
        h = _wm_fn(part, pw, lambda s: s.hr_bpm)
        if not v or not h:
            return None
        efs.append(v / h)
    return (efs[0] - efs[1]) / efs[0] * 100.0


def _wm_fn(part, pw, fn):
    num = den = 0.0
    for s, wi in zip(part, pw):
        v = fn(s)
        if v is None:
            continue
        num += v * wi
        den += wi
    return num / den if den > 0 else None


def decoupling_pct(samples: list[Sample], *, km_window: tuple[float, float],
                   pace_band_s_per_km: tuple[float, float] | None = None) -> float | None:
    """Aerobic decoupling over the steady selection: (EF1 - EF2)/EF1 * 100 with
    EF = mean GAP speed / mean HR per time-half. Positive = HR rising for same pace."""
    sel = select_steady(samples, pace_band_s_per_km=pace_band_s_per_km, km_window=km_window)
    sel = [s for s in sel if s.hr_bpm is not None]
    return _ef_halves(sel)


def _drift(sel: list[Sample], drift_kms: tuple[float, float]) -> float | None:
    def hr_in(k: float):
        part = [s for s in sel if s.dist_m is not None and k * 1000 <= s.dist_m < (k + 1) * 1000]
        if len(part) < 10:
            return None
        return weighted_mean(part, "hr_bpm")
    a, b = hr_in(drift_kms[0]), hr_in(drift_kms[1])
    return b - a if a is not None and b is not None else None


def steady_metrics(activity_id, samples, *, pace_band_s_per_km=(320, 385),
                   km_window=(1.5, 8.3), ref_pace_s_per_km=350,
                   slope=DEFAULT_HR_PACE_SLOPE, drift_kms=(2.0, 5.5),
                   min_samples=60, activity_date: str = "") -> SteadyMetrics | None:
    """Matched-pace metrics over the steady selection; None if too few samples / no HR."""
    sel = select_steady(samples, pace_band_s_per_km=pace_band_s_per_km, km_window=km_window)
    sel = [s for s in sel if s.hr_bpm is not None]
    if len(sel) < min_samples:
        return None
    w = weights(sel)
    v = _wm_fn(sel, w, _gap_speed)
    hr = _wm_fn(sel, w, lambda s: s.hr_bpm)
    if not v or not hr:
        return None
    pace = 1000.0 / v
    pw = _wm_fn(sel, w, lambda s: s.power_w)
    return SteadyMetrics(
        activity_id=str(activity_id), date=activity_date, n_samples=len(sel),
        pace_s_per_km=pace, hr_bpm=hr, m_per_beat=v * 60.0 / hr,
        w_per_bpm=pw / hr if pw else None,
        cadence_spm=_wm_fn(sel, w, lambda s: s.cadence_spm),
        gct_ms=_wm_fn(sel, w, lambda s: s.gct_ms),
        stride_cm=_wm_fn(sel, w, lambda s: s.stride_cm),
        hr_at_ref_bpm=(normalise_hr(hr, pace, ref_pace_s_per_km, slope)
                       if ref_pace_s_per_km is not None else None),
        ref_pace_s_per_km=ref_pace_s_per_km,
        drift_bpm=_drift(sel, drift_kms) if drift_kms else None,
        decoupling_pct=_ef_halves(sel),
    )


def pooled_hr_pace_slope(sample_sets: list[list[Sample]], **select_kwargs) -> float | None:
    """Pooled within-run OLS slope of HR (bpm) on GAP pace (s/km): sum Sxy / sum Sxx.
    Uses 60 s-smoothed series on the steady selection, thinned to >= 30 s spacing."""
    sxy = sxx = 0.0
    for samples in sample_sets:
        idx = select_steady_idx(samples, **select_kwargs)
        hr_s = rolling_mean(samples, "hr_bpm", 60)
        gap_s = rolling_mean(samples, "gap_m_s", 60)
        spd_s = rolling_mean(samples, "speed_m_s", 60)
        pts, last_t = [], None
        for i in idx:
            v = gap_s[i] if gap_s[i] is not None else spd_s[i]
            if v is None or v <= 0 or hr_s[i] is None:
                continue
            if last_t is not None and samples[i].t_s - last_t < 30:
                continue
            last_t = samples[i].t_s
            pts.append((1000.0 / v, hr_s[i]))
        if len(pts) < 5:
            continue
        mp = sum(p for p, _ in pts) / len(pts)
        mh = sum(h for _, h in pts) / len(pts)
        sxy += sum((p - mp) * (h - mh) for p, h in pts)
        sxx += sum((p - mp) ** 2 for p, _ in pts)
    return sxy / sxx if sxx > 0 else None


def load_summary(activity_id: str, activity_type: str = "running",
                 base: Path = DEFAULT_DATA_DIR) -> dict:
    """Summary dict (flat; `summaryDTO` merged in if present). {} if missing."""
    p = Path(base) / "activities" / activity_type / str(activity_id) / "summary.json"
    if not p.exists():
        return {}
    raw = json.loads(p.read_text())
    dto = raw.get("summaryDTO")
    return {**raw, **dto} if isinstance(dto, dict) else raw


def _date_of(summary: dict) -> str:
    st = summary.get("startTimeLocal") or ""
    return str(st)[:10]


def _hr_excluding(samples: list[Sample], artifacts: list[HrArtifact]) -> float | None:
    w = weights(samples)
    num = den = 0.0
    for s, wi in zip(samples, w):
        if s.hr_bpm is None:
            continue
        if any(a.t_start_s <= s.t_s <= a.t_end_s for a in artifacts):
            continue
        num += s.hr_bpm * wi
        den += wi
    return num / den if den > 0 else None


def run_report(activity_id, activity_type="running", base=DEFAULT_DATA_DIR,
               every_m: float = 1000, **steady_kwargs) -> RunReport:
    """Everything for "analyse my run": splits, stops, early HR, artefacts, steady
    metrics, decoupling (km 1.5..end, no pace band), artefact-free average HR."""
    activity_id = str(activity_id)
    samples = load_samples(activity_id, activity_type, base)
    summ = load_summary(activity_id, activity_type, base)
    date = _date_of(summ)
    dists = [s.dist_m for s in samples if s.dist_m is not None]
    dist_m = summ.get("distance") or (max(dists) if dists else 0.0)
    dur = summ.get("duration") or (samples[-1].t_s - samples[0].t_s if samples else 0.0)
    artifacts = detect_hr_artifacts(samples)
    hr_map = hr_at(samples, [m * 60.0 for m in REPORT_HR_MINUTES])
    hr_min = {str(m): (round(hr_map[m * 60.0], 1) if hr_map[m * 60.0] is not None else None)
              for m in REPORT_HR_MINUTES}
    steady = steady_metrics(activity_id, samples, activity_date=date, **steady_kwargs)
    dec = None
    if dist_m / 1000 > 3.0:
        dec = decoupling_pct(samples, km_window=(1.5, dist_m / 1000))
    return RunReport(
        activity_id=activity_id, date=date, name=summ.get("activityName") or "",
        distance_km=dist_m / 1000, duration_s=dur, moving_s=summ.get("movingDuration"),
        avg_hr_bpm=summ.get("averageHR"), max_hr_bpm=summ.get("maxHR"),
        training_load=summ.get("activityTrainingLoad"),
        splits=make_splits(samples, every_m), stops=detect_stops(samples),
        hr_at_minutes=hr_min, artifacts=artifacts, steady=steady, decoupling_pct=dec,
        avg_hr_excluding_artifacts_bpm=_hr_excluding(samples, artifacts),
    )


def trend(activity_ids_with_dates, *, activity_type: str = "running",
          base: Path = DEFAULT_DATA_DIR, **steady_kwargs) -> list[SteadyMetrics]:
    """SteadyMetrics per (activity_id, iso_date) pair, sorted by date. Runs without
    details or without enough steady samples are skipped."""
    out = []
    for aid, d in activity_ids_with_dates:
        try:
            samples = load_samples(str(aid), activity_type, base)
        except FileNotFoundError:
            continue
        m = steady_metrics(str(aid), samples, activity_date=str(d), **steady_kwargs)
        if m is not None:
            out.append(m)
    out.sort(key=lambda m: m.date)
    return out
