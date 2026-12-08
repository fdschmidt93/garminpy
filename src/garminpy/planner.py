"""Research-grounded marathon training-plan generator.

A tool for *Claude* (and the CLI) to design a marathon build. It fuses the
athlete's current state (derived from the local store) with an explicit,
citeable knowledge base (``RESEARCH``) and emits either

  * ``mode="plan"``: a week-by-week periodized plan, or
  * ``mode="guardrails"``: per-week *bounds* (max weekly km, max long run, ACWR
    band, quality sessions allowed, phase focus) that leave the daily schedule
    to the athlete (feel/availability-driven training inside guardrails).

Design goals, in order:
  1. Stay healthy: every long run <= ~110% of the longest run in the prior 30
     days (Frandsen 2025); weekly volume bounded by a hard ceiling anchored to
     the athlete's own recent history; planned-volume ACWR kept in band as a
     *secondary* guardrail (the construct is contested - Impellizzeri 2020).
  2. Build fitness: progressive overload, down weeks, long-run progression
     toward a marathon-ready long run, ~2-week taper, race week.
  3. Be auditable: constants cite sources in RESEARCH (cited; not independently
     re-verified), and each week reports its projected ACWR.

The ACWR reported here is a **planned-volume ratio**: planned weekly km divided
by an EWMA of previous weekly km. It is not a physiological or mechanical-load
model (use ``analyse load`` / ``analyse tendon`` on executed training for
those). This is not medical advice.
"""

from dataclasses import dataclass
from datetime import date, timedelta

from garminpy.activities import Activity
from garminpy.load import garmin_load_series

MARATHON_KM = 42.195

# ── Evidence base (cited; not independently re-verified - includes URLs, confidence, caveats) ──────────
RESEARCH: list[dict] = [
    {"topic": "Long-run single-session cap (primary guardrail)",
     "finding": "In 5,205 runners over 18 months, single runs well above the prior-30-day longest were associated with higher overuse-injury risk; weekly volume change and ACWR were comparatively weak predictors.",
     "parameter": "Cap each long run at ~110% of the longest run in the prior 30 days; larger single-session jumps were associated with progressively higher overuse-injury risk (see paper for the reported magnitudes).",
     "citation": {"authors": "Frandsen SB et al.", "year": 2025, "title": "How much running is too much? Identifying high-risk running sessions in a 5200-person cohort", "journal": "Br J Sports Med 59(17):1203-1210"},
     "type": "cohort", "url": "https://doi.org/10.1136/bjsports-2024-109380", "confidence": "medium",
     "caveat": "Observational; device cohort; risk-percentage precision should not be over-read; association, not causation."},
    {"topic": "ACWR — sweet spot",
     "finding": "2025 meta-analysis (22 cohorts) found lowest injury incidence with ACWR ~0.8–1.3.",
     "parameter": "Keep 7d:28d ratio ~0.8–1.3; >1.5 = caution. Used as a SECONDARY guardrail.",
     "citation": {"authors": "Qin W, Li R, Chen L", "year": 2025, "title": "ACWR for predicting sports injury risk: systematic review & meta-analysis", "journal": "BMC Sports Sci Med Rehabil"},
     "type": "meta-analysis", "url": "https://pubmed.ncbi.nlm.nih.gov/41029871/", "confidence": "medium",
     "caveat": "Band originates from team-sport work, not runners; high heterogeneity. Extrapolated."},
    {"topic": "ACWR — methodological critique (contested)",
     "finding": "Leading methodologists argue the ACWR 'sweet spot' is statistically flawed (ratio coupling) and not causally established.",
     "parameter": "Do NOT hard-block decisions on ACWR; use absolute load change as primary, ACWR only as heuristic.",
     "citation": {"authors": "Impellizzeri FM et al.", "year": 2020, "title": "Acute:Chronic Workload Ratio: Conceptual Issues and Fundamental Pitfalls", "journal": "Int J Sports Physiol Perform"},
     "type": "critique", "url": "https://pubmed.ncbi.nlm.nih.gov/32502973/", "confidence": "high",
     "caveat": "Position paper; the construct is genuinely contested."},
    {"topic": "Volume progression — '10% rule'",
     "finding": "Evidence for a protective weekly '10% rule' is weak; injury links are clearer for sudden single-session/longest-run jumps.",
     "parameter": "Use ~10%/wk as a soft default, not a validated threshold; prefer per-session caps + down weeks.",
     "citation": {"authors": "Nielsen RO et al.", "year": 2014, "title": "Excessive progression in weekly running distance and risk of running-related injuries", "journal": "J Orthop Sports Phys Ther"},
     "type": "cohort", "url": "https://www.jospt.org/doi/10.2519/jospt.2014.5164", "confidence": "medium",
     "caveat": "The >30% weekly-jump association applied to specific injury categories only, not all running injuries."},
    {"topic": "Intensity distribution — runners",
     "finding": "Highly-trained/elite runners use pyramidal distribution (≥80% easy), shifting toward polarized in the competition phase.",
     "parameter": "~80% low intensity; pyramidal in base/build, polarized in the final block.",
     "citation": {"authors": "Casado A et al.", "year": 2022, "title": "Training Periodization, Methods, Intensity Distribution and Volume in Highly Trained and Elite Distance Runners: A Systematic Review", "journal": "Int J Sports Physiol Perform"},
     "type": "review", "url": "https://journals.humankinetics.com/view/journals/ijspp/17/6/article-p820.xml", "confidence": "high",
     "caveat": "Descriptive of elites; the ≥80% easy share is the transferable part."},
    {"topic": "Intensity sequencing — RCT",
     "finding": "16-wk trial in well-trained runners comparing pyramidal vs polarized intensity distributions; both improved performance, with differences in specific outcomes (VO2peak, threshold velocity, 5 km).",
     "parameter": "Heuristic: ~80% low-intensity; pyramidal in base/build, more polarized near the race. Sequencing is a design choice, not a trial-proven optimum.",
     "citation": {"authors": "Filipas L, Bonato M, Gallo G, Codella R", "year": 2022, "title": "Effects of 16 weeks of pyramidal and polarized training intensity distributions in well-trained endurance runners", "journal": "Scand J Med Sci Sports"},
     "type": "rct", "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC9299127/", "confidence": "medium",
     "caveat": "Compared two groups (it did not test a sequenced pyramidal-then-polarized plan); male, well-trained; modest effects. Marathon transfer is extrapolation."},
    {"topic": "Strength for economy — heavy vs plyometric",
     "finding": "Meta-analysis (21 studies): heavy resistance improved running economy more than plyometrics (g=-0.32 vs -0.13); ≥90% 1RM, ≥10 wks best.",
     "parameter": "Heavy resistance (≥90% 1RM / ≤4–6 reps) 2×/wk for ≥10–14 wks; plyometrics secondary.",
     "citation": {"authors": "Eihara Y et al.", "year": 2022, "title": "Heavy Resistance Training Versus Plyometric Training for Improving Running Economy and Time-Trial Performance: Systematic Review & Meta-analysis", "journal": "Sports Med - Open"},
     "type": "meta-analysis", "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC9653533/", "confidence": "high",
     "caveat": "Heavy slow resistance doubles as tendon therapy; plyometrics add tendon strain — bias heavy, add plyo late."},
    {"topic": "Strength for economy — confirmation",
     "finding": "2024 meta-analysis confirmed strength training improves economy, more at faster speeds / higher VO2max.",
     "parameter": "Maintain strength work through the build (don't drop in-season).",
     "citation": {"authors": "Llanos-Lagos C et al.", "year": 2024, "title": "Effect of Strength Training Programs on Middle- and Long-Distance Runners' Economy at Different Speeds: Systematic Review with Meta-analysis", "journal": "Sports Medicine"},
     "type": "meta-analysis", "url": "https://link.springer.com/article/10.1007/s40279-023-01978-y", "confidence": "high",
     "caveat": "Economy is a surrogate for race time (strongly correlated)."},
    {"topic": "Tendinopathy loading — HSR vs eccentric",
     "finding": "12-wk RCT (Achilles): HSR and eccentric equally effective; HSR better satisfaction/lower time burden.",
     "parameter": "Heavy slow resistance (3–4 sets, 15RM→6RM, ~3s up/3s down) is one evidence-based option for tendon conditioning; tendon-loading dosing for non-Achilles tendons is extrapolated and low-confidence.",
     "citation": {"authors": "Beyer R et al.", "year": 2015, "title": "Heavy Slow Resistance Versus Eccentric Training as Treatment for Achilles Tendinopathy: RCT", "journal": "Am J Sports Med"},
     "type": "rct", "url": "https://pubmed.ncbi.nlm.nih.gov/26018970/", "confidence": "high",
     "caveat": "Achilles tendon; extrapolation to other tendons is by analogy."},
    {"topic": "Tendinopathy — isometrics for pain",
     "finding": "Heavy isometric holds acutely reduced patellar-tendon pain in a small crossover study.",
     "parameter": "Isometric holds as an optional flare adjunct, not the main driver; dosing varies by protocol.",
     "citation": {"authors": "Rio E et al.", "year": 2015, "title": "Isometric exercise induces analgesia and reduces inhibition in patellar tendinopathy", "journal": "Br J Sports Med"},
     "type": "rct", "url": "https://pubmed.ncbi.nlm.nih.gov/26075584/", "confidence": "low",
     "caveat": "Small crossover study (n≈6); replications are mixed. Patellar tendon; the dosing is not taken from the paper."},
    {"topic": "Tendon recovery window",
     "finding": "After loading, tendon collagen shows net loss ~first 24–36h, then net synthesis ~36–72h.",
     "parameter": "Space heavy tendon-loading sessions ~48–72h apart; no back-to-back heavy days during a flare.",
     "citation": {"authors": "Magnusson SP, Langberg H, Kjaer M", "year": 2010, "title": "The pathogenesis of tendinopathy: balancing the response to loading", "journal": "Nat Rev Rheumatol"},
     "type": "landmark", "url": "https://www.nature.com/articles/nrrheum.2010.43", "confidence": "high",
     "caveat": "Spacing is a mechanistic inference, not directly RCT-tested."},
    {"topic": "Tendon adaptation timeline",
     "finding": "Tendon adapts slower than muscle/cardio; stiffness changes take weeks, size changes months.",
     "parameter": "Front-load tendon conditioning; let tendon tolerance rate-limit run ramping (months, not weeks).",
     "citation": {"authors": "Kjaer M et al.", "year": 2009, "title": "From mechanical loading to collagen synthesis, structural changes and function in human tendon", "journal": "Scand J Med Sci Sports"},
     "type": "landmark", "url": "https://pubmed.ncbi.nlm.nih.gov/19706001/", "confidence": "high",
     "caveat": "Tendon as rate-limiter is clinically accepted but not a single number."},
    {"topic": "Taper — landmark",
     "finding": "~2-wk taper with 41–60% volume reduction, intensity & frequency maintained, maximizes performance.",
     "parameter": "Taper ~2 wks; cut volume 41–60% progressively; KEEP intensity & frequency.",
     "citation": {"authors": "Bosquet L, Montpetit J, Arvisais D, Mujika I", "year": 2007, "title": "Effects of tapering on performance: a meta-analysis", "journal": "Med Sci Sports Exerc"},
     "type": "meta-analysis", "url": "https://pubmed.ncbi.nlm.nih.gov/17414804/", "confidence": "high",
     "caveat": "Pooled across sports; ~2 wks is the sweet spot."},
    {"topic": "Taper — endurance confirmation",
     "finding": "2023 meta-analysis (endurance athletes) confirmed ≤21-day taper, 41–60% volume cut, intensity/frequency held; 8–14 days best.",
     "parameter": "Default taper 8–14 days; progressive > step.",
     "citation": {"authors": "Wang Z, Wang Y, Gao W, Zhong Y", "year": 2023, "title": "Effects of tapering on performance in endurance athletes: systematic review & meta-analysis", "journal": "PLoS ONE"},
     "type": "meta-analysis", "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC10171681/", "confidence": "high",
     "caveat": "Endurance-specific, strengthens transfer to marathon."},
    {"topic": "Long run & weekly volume — performance",
     "finding": "In ~997 (half-)marathoners: longest runs <25 km and weekly <40 km → slower; >65 km/wk → faster; no benefit past ~30–35 km.",
     "parameter": "Build long run toward ~30 km; target weekly >40 km (toward 65 for time goals); long run ≤~25–30% of volume (convention).",
     "citation": {"authors": "Fokkema T et al.", "year": 2020, "title": "Training for a (half-)marathon: training volume and longest endurance run related to performance and injuries", "journal": "Scand J Med Sci Sports"},
     "type": "cohort", "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC7496388/", "confidence": "medium",
     "caveat": "Observational; thresholds are performance- not injury-related — use Frandsen 110% as the injury guardrail."},
]


# ── Encoded parameters (driven by RESEARCH above) ───────────────────────────
LONG_RUN_JUMP = 1.10          # PRIMARY: <=110% of prior-30-day longest (Frandsen 2025)
LONG_RUN_LOOKBACK_D = 30
LONG_RUN_MIN_ANCHOR_KM = 8.0  # below this the 110% rule has no meaningful anchor (post-layoff)
LONG_RUN_RAMP_KM = 3.0        # additional absolute cap on a single week-over-week long-run step
LONG_RUN_MAX_KM = 32.0        # no performance benefit past ~30-35 km (Fokkema 2020)
MARATHON_READY_LONG_KM = 28.0 # adequacy threshold for the peak long run (Fokkema 2020: <25 km slower)
LONG_RUN_MAX_FRACTION = 0.40  # long run <= 40% of weekly km in Base/Build (convention ~25-35%)
LONG_RUN_PEAK_FRACTION = 0.55 # relaxed in Peak: a marathon-specific long run at moderate volume exceeds 40%
DELOAD_LONG_FACTOR = 0.70
ACWR_FLOOR = 0.80
ACWR_CEILING = 1.30           # secondary guardrail on the planned-volume ratio (contested)
WEEKLY_RAMP = 1.10            # soft default volume step (10% rule is weak evidence)
EWMA_ALPHA = 0.40             # chronic smoothing (~4 weeks)
DELOAD_EVERY = 4              # 3:1 loading
DELOAD_FACTOR = 0.65
TAPER_WEEKS = 2               # ~2-week taper before race week (Bosquet 2007; Wang 2023)
TAPER_VOL_FACTORS = [0.75, 0.55]   # of achieved peak
TAPER_LONG_FACTORS = [0.70, 0.50]
RACE_WEEK_FACTOR = 0.40       # training km in race week (excl. the race), of peak
MIN_SEED_KM = 12.0            # floor on week-1 volume if recent history is empty
SESSION_SPACING_H = 48        # >=48h between hard sessions (Magnusson 2010, mechanistic inference)
PEAK_CEILING_MULT = 1.5       # hard weekly-volume ceiling = 1.5x best 7-day volume of last 12 months
EASY_OFFSET_S = (60, 90)      # easy pace = MP + 60-90 s/km (heuristic, not from RESEARCH)
STALE_GARMIN_DAYS = 3
MIN_RUNWAY_WEEKS = 8          # below this a marathon build is flagged as too short
DEFAULT_LOAD_PER_KM = 15.0

# Feasibility thresholds (Fokkema 2020). Goal-time volume tiers are a heuristic reading of
# the cohort's volume bands (<40 slower, >65 faster), not a validated prescription.
MARATHON_READY_PEAK_KM = 45.0


def required_weekly_km(goal_min: float) -> float:
    """Heuristic weekly volume suggested for a goal time (minutes)."""
    if goal_min > 270:
        return 40.0
    if goal_min > 225:
        return 45.0
    if goal_min > 195:
        return 55.0
    return 65.0


@dataclass
class AthleteState:
    weekly_km: float                  # mean of last 14 days, per week
    longest_km: float                 # longest run, last 28 days
    proven_longest_km: float          # longest non-race training run in the store
    proven_weekly_km: float           # biggest ISO week in the store
    longest_30d_km: float = 0.0       # anchor of the 110% rule
    best_7d_12m_km: float = 0.0       # best rolling 7-day volume in the last 12 months
    chronic_km: float = 0.0           # EWMA of last 4 weekly volumes
    chronic_cardio: float | None = None
    chronic_band: tuple[float, float] | None = None
    latest_acwr: float | None = None
    acwr_source: str | None = None    # "garmin" (fresh row) | "computed" (from activities) | None
    garmin_age_days: int | None = None
    days_since_last_run: int | None = None
    load_per_km: float = DEFAULT_LOAD_PER_KM
    as_of: date | None = None


def _is_race(a: Activity) -> bool:
    et = (a.raw or {}).get("eventType") or {}
    return isinstance(et, dict) and et.get("typeKey") == "race"


def derive_state(acts: list[Activity], data_dir, today: date | None = None) -> AthleteState:
    """Derive current state from activities (any order). Garmin training_status
    rows older than STALE_GARMIN_DAYS are ignored; ACWR then comes from activities."""
    today = today or date.today()
    acts = sorted((a for a in acts if a.date <= today), key=lambda a: (a.date, a.start_time))

    def km_between(lo: date, hi: date) -> float:
        return sum(a.distance_km for a in acts if lo <= a.date <= hi)

    weekly_km = km_between(today - timedelta(days=13), today) / 2
    longest_km = max((a.distance_km for a in acts if a.date >= today - timedelta(days=28)), default=0.0)
    longest_30 = max((a.distance_km for a in acts if a.date >= today - timedelta(days=LONG_RUN_LOOKBACK_D)), default=0.0)
    proven_longest = max((a.distance_km for a in acts if not _is_race(a)), default=0.0)

    from collections import defaultdict
    wk: dict = defaultdict(float)
    for a in (x for x in acts if not _is_race(x)):   # races are not sustainable training volume
        iso = a.date.isocalendar()
        wk[(iso.year, iso.week)] += a.distance_km
    proven_weekly = max(wk.values(), default=0.0)

    daily: dict[date, float] = defaultdict(float)
    for a in (x for x in acts if not _is_race(x)):
        daily[a.date] += a.distance_km
    best7 = 0.0
    start = today - timedelta(days=364)
    for k in range(365):
        d0 = start + timedelta(days=k)
        best7 = max(best7, sum(daily.get(d0 + timedelta(days=j), 0.0) for j in range(7)))

    blocks = [km_between(today - timedelta(days=7 * (w + 1) - 1), today - timedelta(days=7 * w)) for w in (3, 2, 1, 0)]
    chronic = blocks[0]
    for b in blocks[1:]:
        chronic += (b - chronic) * EWMA_ALPHA
    acute = blocks[-1]
    chronic_prior = blocks[0]
    for b in blocks[1:-1]:
        chronic_prior += (b - chronic_prior) * EWMA_ALPHA
    computed_acwr = round(acute / chronic_prior, 2) if chronic_prior > 0 else None

    loaded = [a for a in acts if a.training_load and a.distance_km]
    lpk = (sum(a.training_load for a in loaded) / sum(a.distance_km for a in loaded)) if loaded else DEFAULT_LOAD_PER_KM

    garmin = garmin_load_series(data_dir, today - timedelta(days=30), today)
    latest = garmin[-1] if garmin else None
    g_age = (today - latest.date).days if latest else None
    fresh = latest is not None and not getattr(latest, "stale", False) and g_age <= STALE_GARMIN_DAYS and latest.acwr is not None
    if fresh:
        acwr, src = latest.acwr, "garmin"
    elif computed_acwr is not None:
        acwr, src = computed_acwr, "computed"
    else:
        acwr, src = None, None
    return AthleteState(
        weekly_km=round(weekly_km, 1), longest_km=round(longest_km, 1),
        proven_longest_km=round(proven_longest, 1), proven_weekly_km=round(proven_weekly, 1),
        longest_30d_km=round(longest_30, 1), best_7d_12m_km=round(best7, 1), chronic_km=round(chronic, 1),
        chronic_cardio=latest.chronic if fresh else None,
        chronic_band=(latest.chronic_min, latest.chronic_max) if fresh and latest.chronic_min else None,
        latest_acwr=acwr, acwr_source=src, garmin_age_days=g_age,
        days_since_last_run=(today - acts[-1].date).days if acts else None,
        load_per_km=round(lpk, 1), as_of=today,
    )


@dataclass
class WeekPlan:
    index: int
    start: date
    phase: str
    target_km: float
    runs: int
    long_run_km: float
    long_run_pct: float
    quality: str
    strength: str
    acwr: float            # planned-volume ratio: target km / EWMA of prior weekly km
    deload: bool
    clamped: bool
    notes: str


@dataclass
class WeekBounds:
    index: int
    start: date
    phase: str
    max_weekly_km: float
    max_long_run_km: float
    acwr_min: float
    acwr_max: float
    quality_sessions_max: int
    min_hours_between_hard: int
    deload: bool
    phase_focus: str
    notes: str


def _parse_goal_minutes(goal_time: str) -> float:
    parts = [int(p) for p in goal_time.split(":")]
    if len(parts) == 2:
        return parts[0] * 60 + parts[1]
    if len(parts) == 3:
        return parts[0] * 60 + parts[1] + parts[2] / 60
    raise ValueError(f"goal_time must be H:MM or H:MM:SS, got {goal_time!r}")


def _phase_plan(n_weeks: int) -> list[str]:
    """Built backwards from race week; a short runway truncates the FRONT."""
    if n_weeks < 1:
        return []
    tail = ["Race"]
    taper = min(TAPER_WEEKS, n_weeks - 1)
    tail = ["Taper"] * taper + tail
    body = n_weeks - len(tail)
    peak = min(body, max(1, round(body * 0.28))) if body else 0
    build = min(body - peak, max(1, round(body * 0.37))) if body - peak else 0
    base = body - peak - build
    return ["Base"] * base + ["Build"] * build + ["Peak"] * peak + tail


def _fmt(pace: float) -> str:
    m = int(pace)
    s = int(round((pace - m) * 60))
    if s == 60:
        m, s = m + 1, 0
    return f"{m}:{s:02d}"


_FOCUS = {
    "Base": "aerobic base, strides, tendon/strength conditioning; no hard quality early",
    "Build": "threshold work, MP touches in long runs, progress the long run",
    "Peak": "marathon-specific long runs with MP blocks; hold volume; hard days spaced",
    "Taper": "cut volume, hold intensity and frequency",
    "Race": "freshness; short shakeouts; race",
}
_QMAX = {"Base": 1, "Build": 2, "Peak": 2, "Taper": 1, "Race": 0}
_RUNS = {"Base": 4, "Build": 5, "Peak": 5, "Taper": 4, "Race": 3}


def generate_plan(state: AthleteState, race_date: date, today: date, goal_time: str,
                  peak_long_run: float | None = None, peak_km: float | None = None,
                  mode: str = "plan", easy_offset_s: tuple[int, int] = EASY_OFFSET_S,
                  runs_per_week: int | None = None) -> dict:
    """Generate a plan (mode="plan") or per-week bounds (mode="guardrails").

    Raises ValueError if race_date <= plan start or mode is unknown.
    peak_long_run: optional cap on the single long run (default LONG_RUN_MAX_KM).
    peak_km: optional weekly-volume cap; the effective ceiling is
    min(peak_km, 1.5x best 7-day volume of the last 12 months).
    The ACWR in the output is a planned-volume ratio, nothing more.
    """
    if mode not in ("plan", "guardrails"):
        raise ValueError(f"mode must be 'plan' or 'guardrails', got {mode!r}")
    plan_start = today + timedelta(days=(7 - today.weekday()) % 7 or 7)
    if race_date <= plan_start:
        raise ValueError(f"race date {race_date} is not after plan start {plan_start}; no full training week remains")
    n_weeks = (race_date - plan_start).days // 7 + 1
    phases = _phase_plan(n_weeks)

    goal_min = _parse_goal_minutes(goal_time)
    needed = required_weekly_km(goal_min)
    mp_s = goal_min / MARATHON_KM * 60
    easy_lo, easy_hi = mp_s + easy_offset_s[0], mp_s + easy_offset_s[1]

    seed_km = max(state.weekly_km, MIN_SEED_KM)
    ref = max(state.best_7d_12m_km, state.weekly_km)
    hist_ceiling = float(round(PEAK_CEILING_MULT * (ref if ref > 0 else seed_km)))
    ceiling = min(peak_km, hist_ceiling) if peak_km else hist_ceiling
    ceiling = max(ceiling, seed_km)
    long_cap = min(peak_long_run, LONG_RUN_MAX_KM) if peak_long_run else LONG_RUN_MAX_KM
    if peak_long_run and peak_long_run > LONG_RUN_MAX_KM:
        long_cap = peak_long_run

    ramp_cap = min(ceiling, max(needed, seed_km))   # no point exceeding what the goal suggests
    chronic = state.chronic_km if state.chronic_km > 0 else seed_km
    build_km = seed_km
    achieved_peak = seed_km
    taper_i = 0
    loading_i = 0
    base_longest = max(state.longest_30d_km or state.longest_km, 0.0)
    long_runs: list[tuple[date, float]] = [(plan_start - timedelta(days=7), base_longest)]
    weeks: list[WeekPlan] = []
    high_start = state.latest_acwr is not None and state.latest_acwr >= ACWR_CEILING

    for i, phase in enumerate(phases):
        wk_start = plan_start + timedelta(weeks=i)
        loading = phase in ("Base", "Build", "Peak")
        if loading:
            loading_i += 1
        nxt = phases[i + 1] if i + 1 < len(phases) else None
        deload = loading and i > 0 and loading_i % DELOAD_EVERY == 0 and nxt not in ("Taper", "Race")

        note = ""
        if i == 0 and phase in ("Base", "Build", "Peak"):
            target = seed_km
            if high_start:
                note = f"current ACWR {state.latest_acwr} is high ({state.acwr_source}); hold volume and let chronic load catch up"
        elif phase == "Taper":
            target = achieved_peak * TAPER_VOL_FACTORS[min(taper_i, len(TAPER_VOL_FACTORS) - 1)]
            note = "taper: cut volume, hold intensity and frequency"
        elif phase == "Race":
            target = achieved_peak * RACE_WEEK_FACTOR
            note = "race week: training km exclude the race itself"
        elif deload:
            target, note = build_km * DELOAD_FACTOR, "down week (3:1) - recovery and adaptation"
        else:
            target = min(build_km * WEEKLY_RAMP, ramp_cap)

        acwr = target / chronic if chronic else 1.0
        clamped = False
        if i > 0 and loading and not deload and acwr > ACWR_CEILING:
            target = ACWR_CEILING * chronic
            acwr, clamped = ACWR_CEILING, True
            note = (note + "; " if note else "") + f"clamped to hold planned-volume ACWR <= {ACWR_CEILING}"
        target = min(target, ramp_cap) if loading else target
        chronic += (target - chronic) * EWMA_ALPHA
        if loading and not deload:
            build_km = target
            achieved_peak = max(achieved_peak, target)

        # long run: 110% of the longest in the prior 30 days
        recent = [km for (d, km) in long_runs if 0 <= (wk_start - d).days <= LONG_RUN_LOOKBACK_D]
        prior = max(recent) if recent else 0.0
        if phase == "Race":
            lr = 0.0
        elif phase == "Taper":
            lr = prior * TAPER_LONG_FACTORS[min(taper_i, len(TAPER_LONG_FACTORS) - 1)]
        elif deload:
            lr = prior * DELOAD_LONG_FACTOR
        else:
            anchor = max(prior, LONG_RUN_MIN_ANCHOR_KM)
            frac = LONG_RUN_PEAK_FRACTION if phase == "Peak" else LONG_RUN_MAX_FRACTION
            frac_cap = max(frac * target, min(prior, 0.5 * target))   # never force below an already-proven run
            lr = min(anchor * LONG_RUN_JUMP, anchor + LONG_RUN_RAMP_KM, long_cap, frac_cap)
            prev = weeks[-1].long_run_km if weeks else 0.0
            if prev >= lr * 0.99 and lr >= long_cap * 0.99:
                lr = long_cap * 0.85   # alternate when already at the cap
            lr = min(lr, anchor * LONG_RUN_JUMP)
        lr = round(lr, 1)
        long_runs.append((wk_start, lr))

        if i == 0 and loading:
            quality = "easy only + short strides; no hard sessions yet"
        elif phase == "Base":
            quality = "pyramidal: 1x hills/cruise intervals + strides"
        elif phase == "Build":
            quality = f"pyramidal: 1x threshold (e.g. 4x8' @ ~{_fmt((mp_s - 15) / 60)}/km) + MP touches in long run + strides"
        elif phase == "Peak":
            quality = (f"more polarized: long run with MP blocks @ {_fmt(mp_s / 60)}/km + 1x VO2/threshold; "
                       f">={SESSION_SPACING_H}h around hard sessions")
        elif phase == "Taper":
            quality = f"sharpen: short MP segments @ {_fmt(mp_s / 60)}/km + strides; volume low, intensity held"
        else:
            quality = "shakeout + strides only; race"
        strength = ("heavy-slow resistance 2x/wk (calf, hip, posterior chain); isometrics if symptomatic"
                    if phase in ("Base", "Build", "Peak") else "maintain 1x/wk; no new loading")
        if phase == "Taper":
            taper_i += 1
        runs = runs_per_week or _RUNS[phase]
        weeks.append(WeekPlan(
            index=i + 1, start=wk_start, phase=phase, target_km=round(target, 1), runs=runs,
            long_run_km=lr, long_run_pct=round(100 * lr / target) if target else 0,
            quality=quality, strength=strength, acwr=round(acwr, 2), deload=deload, clamped=clamped, notes=note,
        ))

    peak_week = max(w.target_km for w in weeks)
    peak_long = max(w.long_run_km for w in weeks)
    runway_ok = n_weeks >= MIN_RUNWAY_WEEKS
    long_ok = peak_long >= MARATHON_READY_LONG_KM
    vol_ok = peak_week >= needed
    marathon_adequate = runway_ok and long_ok and vol_ok

    warnings: list[str] = []
    if not runway_ok:
        warnings.append(f"Runway too short: {n_weeks} weeks (< {MIN_RUNWAY_WEEKS}) - truncated build, taper and race week kept.")
    if needed > ceiling:
        warnings.append(f"Goal {goal_time} suggests ~{needed:.0f} km/wk (Fokkema-based heuristic) but the ceiling is {ceiling:.0f} km/wk "
                        f"(min of 1.5x best recent 7-day volume {state.best_7d_12m_km:.0f} km{', user peak_km' if peak_km else ''}); the goal needs more than the ceiling allows.")
    elif not vol_ok:
        warnings.append(f"Peak volume {peak_week:.0f} km/wk is below the ~{needed:.0f} km/wk suggested for {goal_time}; more runway needed.")
    if not long_ok:
        warnings.append(f"Peak long run {peak_long:.0f} km is below the marathon-ready {MARATHON_READY_LONG_KM:.0f} km (Fokkema 2020).")
    if any(w.long_run_pct > 45 for w in weeks if w.phase != "Race"):
        warnings.append("Long run exceeds 45% of weekly km in some weeks - volume is low relative to the long-run target.")
    if high_start:
        warnings.append(f"Current ACWR {state.latest_acwr} ({state.acwr_source}) is above {ACWR_CEILING}; week 1 holds volume.")

    if marathon_adequate:
        verdict = "Volume and long-run progression reach marathon-adequate levels within the ceiling - supports the goal."
    elif not runway_ok:
        verdict = f"Runway too short ({n_weeks} wk): treat the goal as a stretch or choose a later race."
    elif needed > ceiling:
        verdict = "Goal volume exceeds the history-based ceiling: the goal is not supported at this ceiling; extend the runway or relax the goal."
    elif not long_ok:
        verdict = "Long run does not reach marathon-ready length within the volume available."
    else:
        verdict = "Volume stays below the level suggested for the goal; treat the goal as a stretch."

    out = {
        "race_date": race_date.isoformat(), "plan_start": plan_start.isoformat(), "weeks": n_weeks, "mode": mode,
        "goal_time": goal_time, "marathon_pace_s_per_km": round(mp_s, 1), "marathon_pace_fmt": _fmt(mp_s / 60),
        "easy_pace_range_s_per_km": [round(easy_lo, 1), round(easy_hi, 1)],
        "easy_pace_fmt": f"{_fmt(easy_lo / 60)}-{_fmt(easy_hi / 60)}",
        "easy_pace_note": f"heuristic: MP + {easy_offset_s[0]}-{easy_offset_s[1]} s/km; go by feel/HR",
        "current": {"weekly_km": state.weekly_km, "longest_km": state.longest_km, "longest_30d_km": state.longest_30d_km,
                    "chronic_km": state.chronic_km, "best_7d_12m_km": state.best_7d_12m_km,
                    "latest_acwr": state.latest_acwr, "acwr_source": state.acwr_source,
                    "chronic_cardio": state.chronic_cardio,
                    "productive_chronic_band": list(state.chronic_band) if state.chronic_band else None},
        "volume_ceiling": {"peak_km_ceiling": ceiling, "history_ceiling_km": hist_ceiling, "user_peak_km": peak_km,
                           "goal_needed_km": needed, "goal_exceeds_ceiling": needed > ceiling},
        "peak_week_km": round(peak_week, 1), "peak_long_run_km": round(peak_long, 1),
        "max_projected_acwr": round(max(w.acwr for w in weeks), 2),
        "acwr_note": "planned-volume ratio (planned km / EWMA of prior weekly km); not a mechanical or physiological load model",
        "feasibility": {"marathon_adequate": marathon_adequate, "runway_ok": runway_ok, "verdict": verdict, "warnings": warnings},
    }
    if mode == "plan":
        out["plan"] = weeks
    else:
        out["plan"] = None
        out["guardrails"] = [WeekBounds(
            index=w.index, start=w.start, phase=w.phase, max_weekly_km=w.target_km, max_long_run_km=w.long_run_km,
            acwr_min=ACWR_FLOOR, acwr_max=ACWR_CEILING, quality_sessions_max=_QMAX[w.phase],
            min_hours_between_hard=SESSION_SPACING_H, deload=w.deload, phase_focus=_FOCUS[w.phase],
            notes=(w.notes + "; " if w.notes else "") + "long run <= 110% of longest run in the 30 days before it",
        ) for w in weeks]
    return out
