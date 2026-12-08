"""Critical Speed (CS) & D′ from field best-efforts.

Fits the distance–time line  d = CS·t + D′  to your best efforts at several
durations — taken from Garmin's per-run fastest-split fields (the best continuous
1 km / mile / 5 km / 10 km within each run). CS (the slope) ≈ your sustainable
threshold speed; D′ (the intercept) ≈ the finite distance available above it.
Tracked over windows, CS is a lab-free threshold anchor for setting paces and
watching fitness (Jones et al. 2010, MSSE; field protocols: Lipkova et al. 2025).

Caveat: CS is only as good as the efforts are maximal. If a window's bests aren't
truly hard, CS reads LOW. The linear model holds only for efforts of ~2-30 min, so
points outside that window (e.g. the 10 km best, ~40+ min) are dropped. A fit is
`valid` only with >= 3 points spanning a duration ratio >= 3, r2 >= 0.99, small
residuals, D' > 0 and CS below the slowest point speed. The trend uses a rolling
90-day best-envelope window ending at each period end (capped at the last stored
activity, so a partial month is a window, not a calendar month) and lists only
valid windows. All paces/times are in seconds; the CLI formats.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

from garminpy.activities import Activity

MARATHON_M = 42195
# (distance_m, summary fastest-split field)
SPLITS = [(1000, "fastestSplit_1000"), (1609.34, "fastestSplit_1609"),
          (5000, "fastestSplit_5000"), (10000, "fastestSplit_10000")]
MIN_EFFORT_S = 120            # validity window of the linear d = CS*t + D' model
MAX_EFFORT_S = 1800
MIN_POINTS = 3
MIN_DURATION_RATIO = 3.0
MIN_R2 = 0.99
MAX_REL_RESIDUAL = 0.05       # max |residual| / distance
TREND_WINDOW_DAYS = 90
# Heuristic only: marathon pace ~ CS pace + 24..30 s/km
MARATHON_OFFSET_S = (24.0, 30.0)


def _best_efforts(acts: list[Activity]) -> dict:
    """Best (min) time for each split distance across the activities -> {dist: (time_s, date)}."""
    best: dict[float, tuple[float, date]] = {}
    for a in acts:
        for dist, fld in SPLITS:
            t = a.raw.get(fld)
            if t and t > 0 and (dist not in best or t < best[dist][0]):
                best[dist] = (t, a.date)
    return best


def _fit(pts: list[tuple[float, float]]):
    """Least-squares d = CS*t + D'. pts = [(t_s, d_m)]. Returns (cs, dprime, r2, max_resid) or None."""
    n = len(pts)
    if n < 2:
        return None
    sx = sum(t for t, _ in pts); sy = sum(d for _, d in pts)
    sxx = sum(t * t for t, _ in pts); sxy = sum(t * d for t, d in pts)
    denom = n * sxx - sx * sx
    if denom == 0:
        return None
    cs = (n * sxy - sx * sy) / denom
    dp = (sy - cs * sx) / n
    ybar = sy / n
    ss_tot = sum((d - ybar) ** 2 for _, d in pts)
    resid = [d - (cs * t + dp) for t, d in pts]
    ss_res = sum(r * r for r in resid)
    r2 = 1 - ss_res / ss_tot if ss_tot > 0 else 1.0
    max_rel = max(abs(r) / d for r, (_, d) in zip(resid, pts))
    return cs, dp, r2, max(abs(r) for r in resid), max_rel


@dataclass
class CSResult:
    label: str
    cs_m_s: float | None
    cs_pace_s_per_km: float | None   # replaces cs_pace (was min/km)
    d_prime: float | None            # metres
    n_points: int
    efforts: dict                    # {dist_m: time_s} of the points used in the fit
    valid: bool = False
    reasons: list[str] = field(default_factory=list)
    r2: float | None = None
    max_residual_m: float | None = None
    dropped_efforts: dict = field(default_factory=dict)  # {dist_m: time_s} outside 2-30 min
    window_from: date | None = None
    window_to: date | None = None
    # HEURISTICS: only set when valid. Extrapolations, not measurements.
    heuristic_marathon_time_s: float | None = None          # (42195 - D') / CS; optimistic
    heuristic_marathon_pace_s_per_km: tuple[float, float] | None = None  # CS pace + 24..30 s

    # Backward-compatible read-only aliases (not serialised by asdict).
    @property
    def cs_pace(self) -> float | None:
        """Deprecated: CS pace in min/km. Use cs_pace_s_per_km."""
        return self.cs_pace_s_per_km / 60 if self.cs_pace_s_per_km else None

    @property
    def marathon_pred(self) -> float | None:
        """Deprecated alias of heuristic_marathon_time_s."""
        return self.heuristic_marathon_time_s


def _result(label, best, window=(None, None)) -> CSResult | None:
    if not best:
        return None
    used = {d: t for d, (t, _dt) in best.items() if MIN_EFFORT_S <= t <= MAX_EFFORT_S}
    dropped = {int(d): round(t) for d, (t, _dt) in best.items() if d not in used}
    reasons: list[str] = []
    if dropped:
        reasons.append(f"dropped efforts outside {MIN_EFFORT_S // 60}-{MAX_EFFORT_S // 60} min: "
                       + ", ".join(f"{d} m" for d in sorted(dropped)))
    efforts = {int(d): round(t) for d, t in sorted(used.items())}
    base = dict(label=label, n_points=len(used), efforts=efforts, dropped_efforts=dropped,
                window_from=window[0], window_to=window[1])
    pts = [(t, d) for d, t in used.items()]
    if len(pts) < MIN_POINTS:
        reasons.append(f"need >= {MIN_POINTS} efforts in range, have {len(pts)}")
    elif max(t for t, _ in pts) / min(t for t, _ in pts) < MIN_DURATION_RATIO:
        reasons.append(f"effort durations span < {MIN_DURATION_RATIO:g}x")
    fit = _fit(pts)
    if fit is None:
        return CSResult(cs_m_s=None, cs_pace_s_per_km=None, d_prime=None, valid=False,
                        reasons=reasons + ["fit not possible"], **base)
    cs, dp, r2, max_res, max_rel = fit
    if dp <= 0:
        reasons.append("D' <= 0")
    if cs <= 0:
        reasons.append("CS <= 0")
    elif pts and cs > min(d / t for t, d in pts):
        reasons.append("CS above the slowest effort speed")
    if r2 < MIN_R2:
        reasons.append(f"poor linear fit (r2 {r2:.3f} < {MIN_R2})")
    if max_rel > MAX_REL_RESIDUAL:
        reasons.append(f"max residual {max_rel * 100:.1f}% of distance")
    valid = not [r for r in reasons if not r.startswith("dropped")]
    pace = 1000.0 / cs if cs > 0 else None
    res = CSResult(cs_m_s=round(cs, 3), cs_pace_s_per_km=pace, d_prime=round(dp), valid=valid,
                   reasons=reasons, r2=round(r2, 4), max_residual_m=round(max_res, 1), **base)
    if valid and pace:
        res.heuristic_marathon_time_s = round((MARATHON_M - dp) / cs)
        res.heuristic_marathon_pace_s_per_km = (pace + MARATHON_OFFSET_S[0], pace + MARATHON_OFFSET_S[1])
    return res


def critical_speed(acts: list[Activity], from_date: date | None = None,
                   to_date: date | None = None) -> CSResult | None:
    """CS over the date range (None if no split data at all). Check `.valid`."""
    sel = acts
    if from_date:
        sel = [a for a in sel if a.date >= from_date]
    if to_date:
        sel = [a for a in sel if a.date <= to_date]
    dates = [a.date for a in sel]
    return _result("range", _best_efforts(sel), (min(dates), max(dates)) if dates else (None, None))


def _period_end(d: date, by: str) -> date:
    if by == "week":
        return d + timedelta(days=6 - d.weekday())
    nxt = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return nxt - timedelta(days=1)


def cs_trend(acts: list[Activity], by: str = "month",
             window_days: int = TREND_WINDOW_DAYS) -> list[CSResult]:
    """CS per period from a rolling best-envelope window of `window_days` ending at the
    period end (capped at the latest activity). Only VALID fits are returned."""
    if not acts:
        return []
    last = max(a.date for a in acts)
    keys: dict[str, date] = {}
    for a in acts:
        if by == "week":
            iso = a.date.isocalendar(); key = f"{iso.year}-W{iso.week:02d}"
        else:
            key = a.date.strftime("%Y-%m")
        keys[key] = _period_end(a.date, by)
    out = []
    for key in sorted(keys):
        end = min(keys[key], last)
        start = end - timedelta(days=window_days - 1)
        win = [a for a in acts if start <= a.date <= end]
        r = _result(key, _best_efforts(win), (start, end))
        if r and r.valid:
            out.append(r)
    return out
