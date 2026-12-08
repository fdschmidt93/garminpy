"""Daily overnight-health table (HRV, RHR, sleep, respiration, ...) and anomaly flags."""

from __future__ import annotations

import json
import statistics
from dataclasses import dataclass, asdict
from datetime import date, timedelta
from pathlib import Path

from garminpy.store import DEFAULT_DATA_DIR

# --- flag thresholds -------------------------------------------------------
RHR_ELEVATED_BPM = 3.0        # rhr >= baseline mean + 3 bpm
HRV_LOW_SD = 1.0              # hrv < baseline mean - 1 SD
RESP_ELEVATED_BRPM = 1.0      # respiration >= baseline mean + 1 brpm
AWAKE_FRAGMENTED_MIN = 45.0   # awake minutes during sleep
MIN_BASELINE_VALUES = 7       # baseline needs >= 7 values to flag
MULTI_DAY_MIN = 2             # rhr_elevated AND hrv_low on >= 2 consecutive days


@dataclass
class HealthDay:
    date: str
    hrv_last_night_ms: float | None = None
    hrv_weekly_ms: float | None = None
    hrv_status: str | None = None
    rhr_bpm: float | None = None
    sleep_h: float | None = None
    awake_min: float | None = None
    sleep_score: float | None = None
    respiration_brpm: float | None = None
    stress_avg: float | None = None
    body_battery_charged: float | None = None
    spo2_pct: float | None = None
    readiness_score: float | None = None
    readiness_level: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class HealthFlag:
    date: str
    kind: str
    detail: str

    def to_dict(self) -> dict:
        return asdict(self)


def _read(base: Path, metric: str, d: date):
    path = Path(base) / metric / f"{d.isoformat()}.json"
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def _num(v, positive: bool = False) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    if v != v or (positive and v <= 0):
        return None
    return float(v)


def _get(o, *keys):
    for k in keys:
        if isinstance(o, list):
            o = o[0] if o else None
        if not isinstance(o, dict):
            return None
        o = o.get(k)
    return o


def _first_dict(o) -> dict | None:
    if isinstance(o, dict):
        return o
    if isinstance(o, list):
        for e in o:
            if isinstance(e, dict):
                return e
    return None


def _readiness(o) -> dict | None:
    """Pick the morning entry: AFTER_WAKEUP_RESET, else earliest timestamp.

    The store holds several entries per day in arbitrary order.
    """
    if isinstance(o, dict):
        return o
    entries = [e for e in o if isinstance(e, dict)] if isinstance(o, list) else []
    if not entries:
        return None
    for e in entries:
        if e.get("inputContext") == "AFTER_WAKEUP_RESET" and _num(e.get("score")) is not None:
            return e
    return min(entries, key=lambda e: str(e.get("timestamp") or "~"))


def _rhr_metric(o) -> float | None:
    vals = _get(o, "allMetrics", "metricsMap", "WELLNESS_RESTING_HEART_RATE")
    if isinstance(vals, list):
        for e in vals:
            if isinstance(e, dict) and _num(e.get("value"), True) is not None:
                return float(e["value"])
    return None


def _day(base: Path, d: date) -> HealthDay:
    hrv = _read(base, "hrv", d)
    sleep = _read(base, "sleep", d)
    stats = _read(base, "stats", d)
    resp = _read(base, "respiration", d)
    spo2 = _read(base, "spo2", d)
    bb = _read(base, "body_battery", d)
    rd = _readiness(_read(base, "training_readiness", d))

    status = _get(hrv, "hrvSummary", "status")
    rhr = (
        _num(_get(sleep, "restingHeartRate"), True)
        or _num(_get(stats, "restingHeartRate"), True)
        or _rhr_metric(_read(base, "rhr", d))
    )
    sleep_s = _num(_get(sleep, "dailySleepDTO", "sleepTimeSeconds"), True)
    awake_s = _num(_get(sleep, "dailySleepDTO", "awakeSleepSeconds"))
    # Garmin writes -1 for "no data" in some respiration/spo2 fields
    resp_v = _num(_get(resp, "avgSleepRespirationValue"), True)
    spo2_v = _num(_get(spo2, "avgSleepSpO2"), True) or _num(_get(spo2, "averageSpO2"), True)
    bbd = _first_dict(bb)
    level = rd.get("level") if rd else None
    return HealthDay(
        date=d.isoformat(),
        hrv_last_night_ms=_num(_get(hrv, "hrvSummary", "lastNightAvg"), True),
        hrv_weekly_ms=_num(_get(hrv, "hrvSummary", "weeklyAvg"), True),
        hrv_status=status if isinstance(status, str) else None,
        rhr_bpm=rhr,
        sleep_h=round(sleep_s / 3600, 2) if sleep_s is not None else None,
        awake_min=round(awake_s / 60, 1) if sleep_s is not None and awake_s is not None else None,
        sleep_score=_num(_get(sleep, "dailySleepDTO", "sleepScores", "overall", "value")),
        respiration_brpm=resp_v,
        stress_avg=_num(_get(stats, "averageStressLevel"), True),
        body_battery_charged=_num(bbd.get("charged")) if bbd else None,
        spo2_pct=spo2_v,
        readiness_score=_num(rd.get("score")) if rd else None,
        readiness_level=level if isinstance(level, str) else None,
    )


def daily_health(
    base: Path = DEFAULT_DATA_DIR,
    from_date: date | None = None,
    to_date: date | None = None,
) -> list[HealthDay]:
    """One HealthDay per calendar day in [from_date, to_date] inclusive.

    Defaults: last 28 days up to today. Missing data yields None fields.
    """
    to_date = to_date or date.today()
    from_date = from_date or (to_date - timedelta(days=27))
    out = []
    d = from_date
    while d <= to_date:
        out.append(_day(Path(base), d))
        d += timedelta(days=1)
    return out


def _baseline(days: list[HealthDay], i: int, n: int, attr: str) -> list[float]:
    """Values of `attr` over the n calendar days before days[i] (excluding it)."""
    cur = date.fromisoformat(days[i].date)
    lo = cur - timedelta(days=n)
    vals = []
    for j in range(i - 1, -1, -1):
        dj = date.fromisoformat(days[j].date)
        if dj < lo:
            break
        v = getattr(days[j], attr)
        if v is not None:
            vals.append(v)
    return vals


def health_flags(days: list[HealthDay], baseline_days: int = 28) -> list[HealthFlag]:
    """Flag anomalies per day vs. the trailing baseline (day itself excluded).

    `days` should be consecutive calendar days (as returned by daily_health);
    the baseline only looks at days present in the list, so pass a range that
    starts `baseline_days` before the period of interest.
    """
    flags: list[HealthFlag] = []
    rhr_hi: dict[str, bool] = {}
    hrv_lo: dict[str, bool] = {}
    for i, h in enumerate(days):
        if h.rhr_bpm is not None:
            b = _baseline(days, i, baseline_days, "rhr_bpm")
            if len(b) >= MIN_BASELINE_VALUES:
                m = statistics.fmean(b)
                if h.rhr_bpm >= m + RHR_ELEVATED_BPM:
                    rhr_hi[h.date] = True
                    flags.append(HealthFlag(h.date, "rhr_elevated",
                                            f"RHR {h.rhr_bpm:.0f} vs baseline {m:.1f} bpm (+{h.rhr_bpm - m:.1f})"))
        if h.hrv_last_night_ms is not None:
            b = _baseline(days, i, baseline_days, "hrv_last_night_ms")
            if len(b) >= MIN_BASELINE_VALUES:
                m = statistics.fmean(b)
                sd = statistics.pstdev(b)
                if h.hrv_last_night_ms < m - HRV_LOW_SD * sd:
                    hrv_lo[h.date] = True
                    flags.append(HealthFlag(h.date, "hrv_low",
                                            f"HRV {h.hrv_last_night_ms:.0f} vs baseline {m:.1f} ms (SD {sd:.1f})"))
        if h.hrv_status and h.hrv_status.upper() != "BALANCED":
            flags.append(HealthFlag(h.date, f"hrv_status_{h.hrv_status.lower()}",
                                    f"Garmin HRV status {h.hrv_status}"))
        if h.respiration_brpm is not None:
            b = _baseline(days, i, baseline_days, "respiration_brpm")
            if len(b) >= MIN_BASELINE_VALUES:
                m = statistics.fmean(b)
                if h.respiration_brpm >= m + RESP_ELEVATED_BRPM:
                    flags.append(HealthFlag(h.date, "respiration_elevated",
                                            f"Respiration {h.respiration_brpm:.1f} vs baseline {m:.1f} brpm"))
        if h.awake_min is not None and h.awake_min >= AWAKE_FRAGMENTED_MIN:
            flags.append(HealthFlag(h.date, "sleep_fragmented", f"{h.awake_min:.0f} min awake"))

    # multi_day: rhr_elevated AND hrv_low on >= MULTI_DAY_MIN consecutive calendar days
    run: list[str] = []
    both = [h.date for h in days if rhr_hi.get(h.date) and hrv_lo.get(h.date)]
    for ds in both + [None]:
        if run and (ds is None or date.fromisoformat(ds) - date.fromisoformat(run[-1]) != timedelta(days=1)):
            if len(run) >= MULTI_DAY_MIN:
                for k, r in enumerate(run):
                    if k >= MULTI_DAY_MIN - 1:
                        flags.append(HealthFlag(r, "multi_day",
                                                f"RHR up and HRV low for {k + 1} consecutive days (illness/overreaching signature)"))
            run = []
        if ds is not None:
            run.append(ds)
    flags.sort(key=lambda f: f.date)
    return flags
