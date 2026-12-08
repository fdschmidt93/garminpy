"""Build the dashboard bundle (schema_version 1, see docs/design/primitives.md)."""

from __future__ import annotations

import sys
from dataclasses import asdict
from datetime import date, datetime, timedelta
from pathlib import Path

from garminpy.activities import load_activities
from garminpy.compare import run_report
from garminpy.health import daily_health
from garminpy.stats import weekly
from garminpy.store import DEFAULT_DATA_DIR

SCHEMA_VERSION = 1
# Interval sessions leave only a few in-band samples (warm-up, recovery jogs), whose HR is
# inflated by the preceding reps; require ~10 min of steady running for hr_at_ref.
MIN_STEADY_SAMPLES = 300


def _r(x, nd=1):
    return None if x is None else round(x, nd)


def export_bundle(base: Path = DEFAULT_DATA_DIR, *, activity_type: str = "running",
                  from_date: date | None = None, to_date: date | None = None,
                  ref_pace_s_per_km: float = 350, today: date | None = None,
                  **steady_kwargs) -> dict:
    """Collect runs (with per-km splits and matched-pace metrics), weekly volume and
    overnight health into one JSON-serialisable dict for ``ui.build_dashboard``."""
    today = today or date.today()
    to_date = to_date or today
    from_date = from_date or (to_date - timedelta(days=180))
    acts = load_activities(activity_type, base, from_date, to_date)

    runs = []
    for a in acts:
        try:
            rep = run_report(a.id, activity_type, base, ref_pace_s_per_km=ref_pace_s_per_km, **steady_kwargs)
        except FileNotFoundError:
            rep = None
        except Exception as e:  # one malformed activity must not kill the export
            print(f"warning: skipping details of {a.id}: {e}", file=sys.stderr)
            rep = None
        dist_km = a.distance_km
        runs.append({
            "id": a.id,
            "date": a.date.isoformat(),
            "name": a.name,
            "distance_km": _r(dist_km, 2),
            "duration_s": _r(a.duration_s, 0),
            "pace_s_per_km": _r(a.duration_s / dist_km, 1) if dist_km else None,
            "avg_hr_bpm": a.avg_hr,
            "max_hr_bpm": a.max_hr,
            "training_load": _r(a.training_load, 0),
            "hr_at_ref_bpm": (_r(rep.steady.hr_at_ref_bpm)
                              if rep and rep.steady and rep.steady.n_samples >= MIN_STEADY_SAMPLES else None),
            "decoupling_pct": _r(rep.decoupling_pct) if rep else None,
            "splits": [
                {"index": s.index, "gap_pace_s_per_km": _r(s.gap_pace_s_per_km),
                 "hr_bpm": _r(s.hr_bpm), "power_w": _r(s.power_w, 0),
                 "cadence_spm": _r(s.cadence_spm, 0), "gct_ms": _r(s.gct_ms, 0),
                 "stride_cm": _r(s.stride_cm)}
                for s in (rep.splits if rep else [])
            ],
        })

    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "ref_pace_s_per_km": ref_pace_s_per_km,
        "runs": runs,
        "weekly": [{"week": w.week, "runs": w.runs, "distance_km": w.distance_km,
                    "training_load": w.training_load} for w in weekly(acts)],
        "health": [asdict(d) for d in daily_health(base, from_date, to_date)],
    }
