"""Recovery & autonomic readiness: HRV baseline/trend + resting-HR trend.

Overnight HRV (rMSSD) is tracked against calendar-window baselines (7-day and
28-day trailing, EXCLUDING the current night, minimum 4 observations) with the
coefficient of variation of the 7-day window, next to Garmin's own "balanced"
band, status and weekly average. Resting HR gets the same baselines. A
suppressed HRV baseline or rising variability, especially alongside an elevated
RHR, flags accumulating fatigue: the cue to back off before it compounds. Read
the trend, not single nights (Plews et al. 2013, Sports Med); treat as a
confirmatory signal, not a verdict.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta

from garminpy.store import DEFAULT_DATA_DIR, list_dates, load as store_load

RHR_FLAG_DELTA = 5.0      # RHR this many bpm over baseline = flag
HRV_LOW_FRAC = 0.90       # night HRV below 90% of 7d baseline = flag
MIN_OBS = 4               # minimum observations in a window for a baseline
SHORT_WINDOW = 7
LONG_WINDOW = 28


def _hrv(payload):
    s = (payload or {}).get("hrvSummary") or {}
    return s.get("lastNightAvg"), s.get("weeklyAvg"), s.get("status"), (s.get("baseline") or {})


def _rhr(payload, d: date | None = None):
    """RHR value for date ``d`` (entry whose calendarDate matches; if entries
    carry no date, the first one)."""
    try:
        arr = payload["allMetrics"]["metricsMap"]["WELLNESS_RESTING_HEART_RATE"]
    except (KeyError, TypeError):
        return None
    if not arr:
        return None
    if d is not None:
        for e in arr:
            if str(e.get("calendarDate")) == d.isoformat():
                return e.get("value")
        if any(e.get("calendarDate") for e in arr):
            return None
    return arr[0].get("value")


def window_stats(obs: dict[date, float], d: date, days: int, min_obs: int = MIN_OBS):
    """(mean, cv_percent, n) over the ``days`` calendar days BEFORE ``d``.
    mean/cv are None when fewer than ``min_obs`` observations."""
    vals = [obs[d - timedelta(days=i)] for i in range(1, days + 1) if (d - timedelta(days=i)) in obs]
    n = len(vals)
    if n < min_obs:
        return None, None, n
    m = sum(vals) / n
    sd = (sum((x - m) ** 2 for x in vals) / n) ** 0.5
    return m, (sd / m * 100 if m else None), n


@dataclass
class RecoveryDay:
    date: date
    hrv_night: float | None
    hrv_baseline7: float | None      # mean of nights in the 7 days before this one
    hrv_cv: float | None             # CV% over that 7-day window
    hrv_status: str | None           # Garmin status (BALANCED, LOW, ...)
    rhr: float | None
    rhr_baseline7: float | None
    flag: str                        # "; "-joined messages (convenience)
    hrv_baseline28: float | None = None
    rhr_baseline28: float | None = None
    hrv_weekly_avg: float | None = None   # Garmin weeklyAvg
    hrv_balanced_low: float | None = None
    hrv_balanced_upper: float | None = None
    n_hrv_7: int = 0
    n_hrv_28: int = 0
    rhr_delta: float | None = None   # rhr - rhr_baseline7
    flags: list[str] = field(default_factory=list)  # codes: hrv_below_band, hrv_below_baseline, rhr_elevated
    age_days: int = 0
    stale: bool = False


def recovery_series(data_dir=DEFAULT_DATA_DIR, from_date: date | None = None, to_date: date | None = None,
                    today: date | None = None) -> list[RecoveryDay]:
    """Daily recovery rows for days with HRV or RHR data in [from_date, to_date].

    Baselines look back on all stored history (not truncated by ``from_date``).
    Each JSON file is read once. ``today`` (default date.today()) caps the
    series when ``to_date`` is None and sets ``age_days``/``stale`` (>3 days).
    """
    today = today or date.today()
    cap = to_date or today
    dates = sorted(d for d in set(list_dates("hrv", data_dir)) | set(list_dates("rhr", data_dir)) if d <= cap)

    hrv_obs: dict[date, float] = {}
    rhr_obs: dict[date, float] = {}
    meta: dict[date, tuple] = {}
    for d in dates:
        night, weekly, status, baseline = _hrv(store_load("hrv", d, data_dir))
        rhr = _rhr(store_load("rhr", d, data_dir), d)
        if night is not None:
            hrv_obs[d] = night
        if rhr is not None:
            rhr_obs[d] = rhr
        meta[d] = (night, weekly, status, baseline, rhr)

    out = []
    for d in dates:
        if from_date and d < from_date:
            continue
        night, weekly, status, baseline, rhr = meta[d]
        hb7, cv, n7 = window_stats(hrv_obs, d, SHORT_WINDOW)
        hb28, _, n28 = window_stats(hrv_obs, d, LONG_WINDOW)
        rb7, _, _ = window_stats(rhr_obs, d, SHORT_WINDOW)
        rb28, _, _ = window_stats(rhr_obs, d, LONG_WINDOW)

        codes, msgs = [], []
        bl_low = baseline.get("balancedLow")
        if night is not None and bl_low is not None and night < bl_low:
            codes.append("hrv_below_band"); msgs.append("HRV below balanced band")
        elif night is not None and hb7 is not None and night < hb7 * HRV_LOW_FRAC:
            codes.append("hrv_below_baseline"); msgs.append("HRV >10% below 7d baseline")
        delta = (rhr - rb7) if (rhr is not None and rb7 is not None) else None
        if delta is not None and delta > RHR_FLAG_DELTA:
            codes.append("rhr_elevated"); msgs.append(f"RHR +{delta:.0f} over baseline")
        age = (today - d).days
        out.append(RecoveryDay(
            d, night, hb7, cv, status, rhr, rb7, "; ".join(msgs), hb28, rb28, weekly,
            bl_low, baseline.get("balancedUpper"), n7, n28, delta, codes, age, age > 3))
    return out
