"""Detect and analyse interval segments from activity detail time-series data.

Built on :mod:`garminpy.timeseries`. Pace is smoothed over *time* (not sample count),
fast reps are found with a hysteresis state machine, and fast segments separated by a
brief mild dip are merged back into one rep. Segment pace is always
``delta distance / delta time``. 0 W power, 0 bpm HR and stopped samples are treated
as missing.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from pathlib import Path

from garminpy.store import DEFAULT_DATA_DIR
from garminpy.timeseries import Sample, load_samples, rolling_mean, weighted_mean

MIN_MOVING_SPEED = 0.3  # m/s; below this a sample counts as stopped (pace missing)


@dataclass
class Segment:
    kind: str  # "fast", "recovery", "warmup", "cooldown"
    start_sec: float
    end_sec: float
    distance_m: float
    avg_pace_min_km: float | None
    avg_hr: float | None
    max_hr: float | None
    avg_power: float | None
    peak_speed_min_km: float | None  # (name kept) peak pace in min/km
    # added fields
    start_idx: int = 0   # index of first sample in the segment
    end_idx: int = 0     # index of the boundary sample (exclusive for sample statistics)
    avg_pace_s_per_km: float | None = None
    peak_pace_s_per_km: float | None = None

    @property
    def duration_sec(self) -> float:
        return self.end_sec - self.start_sec

    @property
    def duration_min(self) -> float:
        return self.duration_sec / 60


def _clean(samples: list[Sample]) -> list[Sample]:
    """Copies with stopped speed, 0 W power and 0 bpm HR turned into None."""
    out = []
    for s in samples:
        out.append(dataclasses.replace(
            s,
            speed_m_s=s.speed_m_s if s.speed_m_s is not None and s.speed_m_s > MIN_MOVING_SPEED else None,
            gap_m_s=s.gap_m_s if s.gap_m_s is not None and s.gap_m_s > MIN_MOVING_SPEED else None,
            hr_bpm=s.hr_bpm if s.hr_bpm else None,
            power_w=s.power_w if s.power_w else None,
        ))
    return out


def _pace_series(samples: list[Sample], smoothing_s: float, use_gap: bool) -> list[float | None]:
    """Time-smoothed pace in s/km per sample (None while stopped)."""
    attr = "gap_m_s" if use_gap and any(s.gap_m_s for s in samples) else "speed_m_s"
    sm = rolling_mean(samples, attr, smoothing_s)
    return [1000.0 / v if v and v > 0 else None for v in sm]


def detect_intervals(
    activity_id: str,
    activity_type: str = "running",
    base: Path = DEFAULT_DATA_DIR,
    fast_pace_threshold: float = 4.8,  # min/km — enter "fast" at or below this
    slow_pace_threshold: float = 5.8,  # min/km — leave "fast" at or above this
    min_fast_duration: float = 30,     # seconds — minimum for a real fast segment
    smoothing_window: float = 10,      # seconds of centred time smoothing
    exit_hold_s: float = 15,           # leave fast after this long above fast threshold
    merge_gap_s: float = 45,           # merge reps separated by less than this ...
    use_gap: bool = False,             # use grade-adjusted pace (hills)
) -> list[Segment]:
    """Detect fast/recovery intervals. Returns Segments in chronological order.

    Hysteresis: a rep starts when smoothed pace <= fast threshold and ends when pace
    >= slow threshold, or when pace has stayed above the fast threshold for
    ``exit_hold_s``. Consecutive reps separated by < ``merge_gap_s`` whose in-between
    pace stays faster than the slow threshold are merged (a brief dip is not a rest).
    """
    samples = _clean(load_samples(str(activity_id), activity_type, base))
    n = len(samples)
    if n < 10:
        return []
    fast_thr = fast_pace_threshold * 60
    slow_thr = slow_pace_threshold * 60
    pace = _pace_series(samples, smoothing_window, use_gap)
    ts = [s.t_s for s in samples]

    # hysteresis state machine -> (start_idx, end_idx) with end_idx = first non-fast sample
    runs: list[list[int]] = []
    start = None
    above_since = None
    for i in range(n):
        p = pace[i]
        if start is None:
            if p is not None and p <= fast_thr:
                start, above_since = i, None
            continue
        if p is not None and p <= fast_thr:
            above_since = None
            continue
        if above_since is None:
            above_since = i
        if p is None or p >= slow_thr or ts[i] - ts[above_since] >= exit_hold_s:
            # the rep ended where pace first left the fast zone
            runs.append([start, above_since])
            start, above_since = None, None
    if start is not None:
        runs.append([start, n - 1])

    # merge reps across brief dips that stay faster than the slow threshold
    merged: list[list[int]] = []
    for r in runs:
        if merged:
            a, b = merged[-1]
            gap_t = ts[r[0]] - ts[b]
            gap = [p for p in pace[b:r[0]] if p is not None]
            gap_ok = len(gap) == (r[0] - b) and (not gap or sum(gap) / len(gap) < slow_thr)
            if gap_t < merge_gap_s and gap_ok:
                merged[-1][1] = r[1]
                continue
        merged.append(list(r))
    reps = [r for r in merged if ts[min(r[1], n - 1)] - ts[r[0]] >= min_fast_duration]

    segments: list[Segment] = []
    prev = 0
    for a, b in reps:
        if a - prev >= 5 and ts[a] - ts[prev] >= 10:
            segments.append(_build_segment("recovery", samples, prev, a))
        segments.append(_build_segment("fast", samples, a, b))
        prev = b
    if reps and n - 1 - prev >= 5:
        segments.append(_build_segment("recovery", samples, prev, n - 1))

    if segments and segments[0].kind == "recovery":
        segments[0].kind = "warmup"
    if len(segments) > 1 and segments[-1].kind == "recovery":
        segments[-1].kind = "cooldown"
    return segments


def _build_segment(kind: str, samples: list[Sample], start_idx: int, end_idx: int) -> Segment:
    """Segment over samples[start_idx:end_idx]; time/distance span start -> boundary sample."""
    end_b = min(end_idx, len(samples) - 1)
    part = samples[start_idx:max(end_idx, start_idx + 1)]
    t0, t1 = samples[start_idx].t_s, samples[end_b].t_s
    d0, d1 = samples[start_idx].dist_m, samples[end_b].dist_m
    dist = (d1 - d0) if d0 is not None and d1 is not None else 0.0
    dur = t1 - t0
    pace_s = dur / dist * 1000.0 if dist > 0 and dur > 0 else None
    speeds = [s.speed_m_s for s in part if s.speed_m_s]
    hrs = [s.hr_bpm for s in part if s.hr_bpm]
    peak = rolling_mean(part, "speed_m_s", 10)
    peak_v = max((v for v in peak if v), default=None)
    peak_s = 1000.0 / peak_v if peak_v else (1000.0 / max(speeds) if speeds else None)
    return Segment(
        kind=kind, start_sec=t0, end_sec=t1, distance_m=dist,
        avg_pace_min_km=pace_s / 60 if pace_s else None,
        avg_hr=weighted_mean(part, "hr_bpm"), max_hr=max(hrs) if hrs else None,
        avg_power=weighted_mean(part, "power_w"),
        peak_speed_min_km=peak_s / 60 if peak_s else None,
        start_idx=start_idx, end_idx=end_idx,
        avg_pace_s_per_km=pace_s, peak_pace_s_per_km=peak_s,
    )
