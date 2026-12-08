"""Synthetic activity fixtures (no real data)."""
import json
from pathlib import Path

import pytest

KEYS = ["sumElapsedDuration", "sumDuration", "sumMovingDuration", "sumDistance", "directHeartRate",
        "directSpeed", "directGradeAdjustedSpeed", "directPower", "directDoubleCadence",
        "directGroundContactTime", "directStrideLength", "directElevation"]


def write_activity(base: Path, aid: str, *, duration_s=1800, dt=2, speed=3.0, hr=lambda t: 140.0,
                   gap=True, power=True, cadence=True, drop_keys=(), stops=(), hr_fn_none=False,
                   cadence_fn=None, speed_fn=None, date="2026-01-10 08:00:00", name="Test",
                   summary_nested=False, write_summary=True, atype="running") -> Path:
    """stops: list of (start_s, length_s); during a stop elapsed advances but moving time and
    distance do not and speed is 0."""
    keys = [k for k in KEYS if k not in drop_keys]
    desc = [{"metricsIndex": i, "key": k} for i, k in enumerate(keys)]
    rows = []
    dist = 0.0
    moving = 0.0
    t = 0.0
    while t <= duration_s:
        stopped = any(a <= t < a + l for a, l in stops)
        v = 0.0 if stopped else (speed_fn(t) if speed_fn else speed)
        vals = {
            "sumElapsedDuration": t, "sumDuration": t, "sumMovingDuration": moving,
            "sumDistance": dist, "directHeartRate": None if hr_fn_none else hr(t),
            "directSpeed": v, "directGradeAdjustedSpeed": v if gap else None,
            "directPower": 250.0 if power else None,
            "directDoubleCadence": (cadence_fn(t) if cadence_fn else 180.0) if cadence else None,
            "directGroundContactTime": 240.0, "directStrideLength": 100.0, "directElevation": 100.0 + t * 0.01,
        }
        rows.append({"metrics": [vals[k] for k in keys]})
        # stops: coarse sampling so moving lags elapsed by > 5 s
        step = dt
        if stopped:
            nxt = min(a + l for a, l in stops if a <= t < a + l)
            step = max(dt, nxt - t)
        if not stopped:
            moving += step
            dist += v * step
        t += step
    d = Path(base) / "activities" / atype / aid
    d.mkdir(parents=True, exist_ok=True)
    (d / "details.json").write_text(json.dumps({"metricDescriptors": desc, "activityDetailMetrics": rows}))
    if write_summary:
        s = {"activityId": int(aid), "activityName": name, "startTimeLocal": date,
             "activityType": {"typeKey": atype}, "distance": dist, "duration": float(duration_s),
             "movingDuration": moving, "averageHR": 140.0, "maxHR": 155.0, "activityTrainingLoad": 80.0}
        (d / "summary.json").write_text(json.dumps({"summaryDTO": s, "activityName": name,
                                                    "activityId": int(aid), "startTimeLocal": date,
                                                    "activityType": {"typeKey": atype}} if summary_nested else s))
    return d


@pytest.fixture
def mk(tmp_path):
    def _mk(aid, **kw):
        write_activity(tmp_path, aid, **kw)
        return tmp_path
    return _mk


# ── CLI fixtures (synthetic data dir) ────────────────────────────────────────

def _summary(aid, day, km, dur_s, hr=145.0):
    return {
        "activityId": aid, "activityName": f"Run {aid}", "startTimeLocal": f"{day} 08:00:00",
        "activityType": {"typeKey": "running"}, "distance": km * 1000.0, "duration": dur_s,
        "movingDuration": dur_s, "averageHR": hr, "maxHR": hr + 15, "averageRunningCadenceInStepsPerMinute": 180.0,
        "avgPower": 280.0, "elevationGain": 40.0, "calories": 500, "activityTrainingLoad": 90.0,
        "hrTimeInZone_1": 300, "hrTimeInZone_2": 1500, "hrTimeInZone_3": 600, "hrTimeInZone_4": 100,
        "hrTimeInZone_5": 0, "locationName": "Testville",
    }


@pytest.fixture
def synth_store(tmp_path):
    """Data dir with a few runs (one with details+splits), plus hrv/rhr/sleep days."""
    from datetime import date, timedelta

    base = tmp_path / "data"
    start = date(2026, 1, 1)
    acts_dir = base / "activities" / "running"
    for i in range(12):
        d = start + timedelta(days=i * 2)
        aid = str(1000 + i)
        ad = acts_dir / aid
        ad.mkdir(parents=True)
        (ad / "summary.json").write_text(json.dumps(_summary(1000 + i, d.isoformat(), 8 + i % 3, 2700 + 60 * i)))
    (acts_dir / "1001" / "splits.json").write_text(json.dumps({"lapDTOs": [
        {"lapIndex": k, "distance": 1000, "duration": 330 + k, "averageHR": 140 + k} for k in range(1, 5)]}))
    write_activity(base, "2000", duration_s=1800, date="2026-02-01 08:00:00", name="Detail run")
    for i in range(30):
        d = (start + timedelta(days=i)).isoformat()
        for metric, obj in (
            ("hrv", {"hrvSummary": {"lastNightAvg": 60 + i % 5, "weeklyAvg": 62, "status": "BALANCED"}}),
            ("rhr", {"allMetrics": {"metricsMap": {"WELLNESS_RESTING_HEART_RATE": [{"value": 50 + i % 3}]}}}),
            ("sleep", {"dailySleepDTO": {"sleepTimeSeconds": 21600, "awakeSleepSeconds": 600}, "restingHeartRate": 50}),
        ):
            p = base / metric
            p.mkdir(exist_ok=True)
            (p / f"{d}.json").write_text(json.dumps(obj))
    return base
