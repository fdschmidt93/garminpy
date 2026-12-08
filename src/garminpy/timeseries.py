"""Per-sample time-series primitives for a single activity (details.json).

Pure functions over plain dataclasses. Missing metrics are ``None``, never 0.
Smoothing is a centred rolling mean over *time* (not sample count) because the
sampling interval is irregular (1-5 s). Means are time-weighted (weight = time to
the next sample, capped at ``MAX_WEIGHT_S`` so pauses do not dominate).
"""

from __future__ import annotations

import bisect
import json
import statistics
from dataclasses import dataclass
from pathlib import Path

from garminpy.store import DEFAULT_DATA_DIR

MAX_WEIGHT_S = 10.0


@dataclass
class Sample:
    t_s: float
    t_moving_s: float | None = None
    dist_m: float | None = None
    hr_bpm: float | None = None
    speed_m_s: float | None = None
    gap_m_s: float | None = None
    power_w: float | None = None
    cadence_spm: float | None = None
    gct_ms: float | None = None
    stride_cm: float | None = None
    vert_ratio_pct: float | None = None
    elevation_m: float | None = None


@dataclass
class Stop:
    t_start_s: float
    duration_s: float


@dataclass
class Split:
    index: int
    start_m: float
    end_m: float
    gap_pace_s_per_km: float | None
    pace_s_per_km: float | None
    hr_bpm: float | None
    hr_max_bpm: float | None
    power_w: float | None
    cadence_spm: float | None
    gct_ms: float | None
    stride_cm: float | None
    elevation_delta_m: float | None


@dataclass
class HrArtifact:
    kind: str  # "implausible_jump" | "cadence_lock" | "start_spike"
    t_start_s: float
    t_end_s: float
    detail: str


_KEYMAP = {
    "t_moving_s": "sumMovingDuration",
    "dist_m": "sumDistance",
    "hr_bpm": "directHeartRate",
    "speed_m_s": "directSpeed",
    "gap_m_s": "directGradeAdjustedSpeed",
    "power_w": "directPower",
    "cadence_spm": "directDoubleCadence",
    "gct_ms": "directGroundContactTime",
    "stride_cm": "directStrideLength",
    "vert_ratio_pct": "directVerticalRatio",
    "elevation_m": "directElevation",
}


def load_samples(activity_id: str, activity_type: str = "running",
                 base: Path = DEFAULT_DATA_DIR) -> list[Sample]:
    """Load details.json into Samples (sorted by time). Raises FileNotFoundError."""
    p = Path(base) / "activities" / activity_type / str(activity_id) / "details.json"
    if not p.exists():
        raise FileNotFoundError(f"No details.json for activity {activity_id}")
    data = json.loads(p.read_text())
    idx = {m["key"]: m["metricsIndex"] for m in data.get("metricDescriptors") or []}
    t_i = idx.get("sumElapsedDuration", idx.get("sumDuration"))
    if t_i is None and "sumDuration" in idx:
        t_i = idx["sumDuration"]
    cols = {attr: idx.get(key) for attr, key in _KEYMAP.items()}

    def get(m: list, i: int | None):
        if i is None or i >= len(m):
            return None
        v = m[i]
        return float(v) if v is not None else None

    out: list[Sample] = []
    for row in data.get("activityDetailMetrics") or []:
        m = row.get("metrics") or []
        t = get(m, t_i)
        if t is None:
            continue
        out.append(Sample(t_s=t, **{a: get(m, i) for a, i in cols.items()}))
    out.sort(key=lambda s: s.t_s)
    return out


# ── helpers ─────────────────────────────────────────────────────────────

def weights(samples: list[Sample]) -> list[float]:
    """Time-weights: time to next sample, capped at MAX_WEIGHT_S (last = previous)."""
    n = len(samples)
    w = [0.0] * n
    for i in range(n - 1):
        w[i] = min(max(samples[i + 1].t_s - samples[i].t_s, 0.0), MAX_WEIGHT_S)
    if n >= 2:
        w[-1] = w[-2]
    elif n == 1:
        w[0] = 1.0
    return w


def weighted_mean(samples: list[Sample], attr: str) -> float | None:
    """Time-weighted mean of ``attr`` over samples where it is not None."""
    w = weights(samples)
    num = den = 0.0
    for s, wi in zip(samples, w):
        v = getattr(s, attr)
        if v is None:
            continue
        num += v * wi
        den += wi
    return num / den if den > 0 else None


def rolling_mean(samples: list[Sample], attr: str, window_s: float = 30) -> list[float | None]:
    """Centred rolling mean over time (+-window_s/2). None where no valid value in window."""
    n = len(samples)
    ts = [s.t_s for s in samples]
    csum = [0.0] * (n + 1)
    ccnt = [0] * (n + 1)
    for i, s in enumerate(samples):
        v = getattr(s, attr)
        csum[i + 1] = csum[i] + (v if v is not None else 0.0)
        ccnt[i + 1] = ccnt[i] + (1 if v is not None else 0)
    half = window_s / 2.0
    out: list[float | None] = []
    for i in range(n):
        lo = bisect.bisect_left(ts, ts[i] - half)
        hi = bisect.bisect_right(ts, ts[i] + half)
        c = ccnt[hi] - ccnt[lo]
        out.append((csum[hi] - csum[lo]) / c if c else None)
    return out


def detect_stops(samples: list[Sample], min_pause_s: float = 5,
                 min_speed_m_s: float = 1.0) -> list[Stop]:
    """Stops: moving-time lagging elapsed-time by > min_pause_s between consecutive
    samples, or a run of samples with speed < min_speed_m_s lasting >= min_pause_s."""
    raw: list[tuple[float, float]] = []  # (start, end)
    for a, b in zip(samples, samples[1:]):
        if a.t_moving_s is not None and b.t_moving_s is not None:
            lag = (b.t_s - a.t_s) - (b.t_moving_s - a.t_moving_s)
            if lag > min_pause_s:
                raw.append((a.t_s, b.t_s))
    run_start: float | None = None
    for i, s in enumerate(samples):
        slow = s.speed_m_s is not None and s.speed_m_s < min_speed_m_s
        if slow and run_start is None:
            run_start = s.t_s
        if run_start is not None and (not slow or i == len(samples) - 1):
            end = s.t_s if not slow else s.t_s
            if not slow and i > 0:
                end = samples[i].t_s
            if end - run_start >= min_pause_s:
                raw.append((run_start, end))
            run_start = None
    raw.sort()
    merged: list[list[float]] = []
    for st, en in raw:
        if merged and st <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], en)
        else:
            merged.append([st, en])
    return [Stop(t_start_s=a, duration_s=b - a) for a, b in merged]


def _smoothed_gap_speed(samples: list[Sample], smooth_s: float) -> list[float | None]:
    gap = rolling_mean(samples, "gap_m_s", smooth_s)
    spd = rolling_mean(samples, "speed_m_s", smooth_s)
    return [g if g is not None else s for g, s in zip(gap, spd)]


def select_steady_idx(samples: list[Sample], *, pace_band_s_per_km=None, km_window=None,
                      exclude_after_stop_s: float = 60, smooth_s: float = 30) -> list[int]:
    sm = _smoothed_gap_speed(samples, smooth_s)
    stops = detect_stops(samples)
    stop_ivals = [(s.t_start_s, s.t_start_s + s.duration_s + exclude_after_stop_s) for s in stops]
    starts = [a for a, _ in stop_ivals]
    out = []
    for i, s in enumerate(samples):
        v = sm[i]
        if v is None or v <= 0:
            continue
        if pace_band_s_per_km is not None:
            lo, hi = pace_band_s_per_km
            if not (lo <= 1000.0 / v <= hi):
                continue
        if km_window is not None:
            if s.dist_m is None or not (km_window[0] * 1000 <= s.dist_m <= km_window[1] * 1000):
                continue
        k = bisect.bisect_right(starts, s.t_s) - 1
        # intervals are merged-sorted but extension may overlap; check a couple back
        bad = False
        for j in range(max(0, k - 2), k + 1):
            if stop_ivals[j][0] <= s.t_s <= stop_ivals[j][1]:
                bad = True
                break
        if bad:
            continue
        out.append(i)
    return out


def select_steady(samples: list[Sample], *, pace_band_s_per_km: tuple[float, float] | None = None,
                  km_window: tuple[float, float] | None = None,
                  exclude_after_stop_s: float = 60, smooth_s: float = 30) -> list[Sample]:
    """Samples inside the GAP pace band (smoothed GAP, fallback speed) and km window,
    excluding stops and `exclude_after_stop_s` after each stop."""
    idx = select_steady_idx(samples, pace_band_s_per_km=pace_band_s_per_km, km_window=km_window,
                            exclude_after_stop_s=exclude_after_stop_s, smooth_s=smooth_s)
    return [samples[i] for i in idx]


def _wm(items: list[tuple[float, float | None]]) -> float | None:
    num = den = 0.0
    for w, v in items:
        if v is None:
            continue
        num += w * v
        den += w
    return num / den if den > 0 else None


def _pace(speed: float | None) -> float | None:
    return 1000.0 / speed if speed and speed > 0 else None


def splits(samples: list[Sample], every_m: float = 1000) -> list[Split]:
    """Splits per `every_m` of distance, time-weighted means. Pace/GAP means ignore
    samples with speed < 1 m/s (stops). A trailing partial < 10 % of every_m is dropped."""
    w = weights(samples)
    bins: dict[int, list[int]] = {}
    for i, s in enumerate(samples):
        if s.dist_m is None:
            continue
        bins.setdefault(int(s.dist_m // every_m), []).append(i)
    out: list[Split] = []
    for k in sorted(bins):
        ids = bins[k]
        group = [samples[i] for i in ids]
        moving = [(w[i], samples[i]) for i in ids
                  if samples[i].speed_m_s is None or samples[i].speed_m_s >= 1.0]
        last_dist = max(s.dist_m for s in group)
        end_m = (k + 1) * every_m
        if last_dist < end_m and k == max(bins):
            if last_dist - k * every_m < 0.1 * every_m:
                continue
            end_m = last_dist
        hrs = [s.hr_bpm for s in group if s.hr_bpm is not None]
        elev = [s.elevation_m for s in group if s.elevation_m is not None]

        def m(attr, pool=None):
            pool = pool if pool is not None else [(w[i], samples[i]) for i in ids]
            return _wm([(wi, getattr(s, attr)) for wi, s in pool])

        out.append(Split(
            index=len(out), start_m=k * every_m, end_m=end_m,
            gap_pace_s_per_km=_pace(m("gap_m_s", moving) or m("speed_m_s", moving)),
            pace_s_per_km=_pace(m("speed_m_s", moving)),
            hr_bpm=m("hr_bpm"), hr_max_bpm=max(hrs) if hrs else None,
            power_w=m("power_w"), cadence_spm=m("cadence_spm"), gct_ms=m("gct_ms"),
            stride_cm=m("stride_cm"),
            elevation_delta_m=(elev[-1] - elev[0]) if len(elev) >= 2 else None,
        ))
    return out


def hr_at(samples: list[Sample], seconds: list[float],
          tolerance_s: float = 8) -> dict[float, float | None]:
    """Mean HR within +-tolerance_s of each requested elapsed time (None if no data)."""
    ts = [s.t_s for s in samples]
    res: dict[float, float | None] = {}
    for sec in seconds:
        lo = bisect.bisect_left(ts, sec - tolerance_s)
        hi = bisect.bisect_right(ts, sec + tolerance_s)
        vals = [s.hr_bpm for s in samples[lo:hi] if s.hr_bpm is not None]
        res[sec] = sum(vals) / len(vals) if vals else None
    return res


def detect_hr_artifacts(samples: list[Sample]) -> list[HrArtifact]:
    """Heuristic optical-HR artefact detection.

    - implausible_jump: HR changes >= 20 bpm within <= 15 s while 10 s-smoothed speed
      changes < 10 % (e.g. 158 -> 131 in 15 s at constant jog).
    - cadence_lock: |HR - cadence| <= 3 (or |HR - cadence/2| <= 3) for >= 30 s while HR
      is >= 15 bpm off its centred 2-min median.
    - start_spike: within the first 6 min HR sits >= 15 bpm above the median of minutes
      6-10 and then drops >= 15 bpm within 30 s. Window = start of the elevated run to
      the end of the drop.
    """
    out: list[HrArtifact] = []
    hr = [(i, s) for i, s in enumerate(samples) if s.hr_bpm is not None]
    if len(hr) < 2:
        return out
    spd = rolling_mean(samples, "speed_m_s", 10)

    # implausible_jump
    k = 0
    while k < len(hr) - 1:
        i, a = hr[k]
        hit = None
        for m in range(k + 1, len(hr)):
            j, b = hr[m]
            if b.t_s - a.t_s > 15:
                break
            if abs(b.hr_bpm - a.hr_bpm) >= 20:
                k0 = bisect.bisect_left([x.t_s for x in samples[max(0, i - 10):i + 1]], a.t_s - 6) + max(0, i - 10)
                span = [v for v in spd[k0:j + 1] if v is not None]
                if len(span) < 2 or (max(span) - min(span)) / max(min(span), 0.5) < 0.10:
                    hit = (m, b)
                    break
        if hit:
            m, b = hit
            out.append(HrArtifact("implausible_jump", a.t_s, b.t_s,
                                  f"HR {a.hr_bpm:.0f} -> {b.hr_bpm:.0f} in {b.t_s - a.t_s:.0f} s at constant speed"))
            k = m
        else:
            k += 1

    # cadence_lock
    hrs_t = [s.t_s for _, s in hr]
    hrs_v = [s.hr_bpm for _, s in hr]
    run_start = None
    last_t = None

    def flush(t0, t1):
        if t0 is not None and t1 - t0 >= 30:
            out.append(HrArtifact("cadence_lock", t0, t1, "HR tracks cadence (or cadence/2)"))

    for pos, (i, s) in enumerate(hr):
        c = s.cadence_spm
        locked = False
        if c is not None:
            lo = bisect.bisect_left(hrs_t, s.t_s - 60)
            hi = bisect.bisect_right(hrs_t, s.t_s + 60)
            med = statistics.median(hrs_v[lo:hi])
            locked = (abs(s.hr_bpm - c) <= 3 or abs(s.hr_bpm - c / 2) <= 3) and abs(s.hr_bpm - med) >= 15
        if locked:
            if run_start is None:
                run_start = s.t_s
            last_t = s.t_s
        else:
            flush(run_start, last_t) if run_start is not None else None
            run_start = None
    if run_start is not None:
        flush(run_start, last_t)

    # start_spike
    ref_vals = [s.hr_bpm for _, s in hr if 360 <= s.t_s <= 600]
    if len(ref_vals) >= 5:
        ref = statistics.median(ref_vals)
        early = [(p, s) for p, (_, s) in enumerate(hr) if s.t_s < 360]
        drop = None
        for p, s in early:
            if s.hr_bpm < ref + 15:
                continue
            for q in range(p + 1, len(hr)):
                t = hr[q][1]
                if t.t_s - s.t_s > 30:
                    break
                if t.hr_bpm <= s.hr_bpm - 15:
                    drop = (p, q)
                    break
            if drop:
                break
        if drop:
            p, q = drop
            st = p
            while st > 0 and hr[st - 1][1].hr_bpm >= ref + 15:
                st -= 1
            out.append(HrArtifact(
                "start_spike", hr[st][1].t_s, hr[q][1].t_s,
                f"HR {hr[p][1].hr_bpm:.0f} vs median {ref:.0f} (min 6-10), dropped to {hr[q][1].hr_bpm:.0f}"))
    out.sort(key=lambda a: a.t_start_s)
    return out
