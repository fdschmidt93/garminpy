import json
from datetime import date, timedelta

import click
from click.testing import CliRunner

from garminpy.health import HealthDay, daily_health, health_flags
from garminpy.cli_health import register

D0 = date(2026, 1, 1)


def w(base, metric, d, obj):
    p = base / metric
    p.mkdir(parents=True, exist_ok=True)
    (p / f"{d.isoformat()}.json").write_text(json.dumps(obj))


def full_day(base, d, rhr=50, hrv=65, awake=600, resp=13.0, status="BALANCED"):
    w(base, "hrv", d, {"hrvSummary": {"lastNightAvg": hrv, "weeklyAvg": 64, "status": status}})
    w(base, "sleep", d, {"dailySleepDTO": {"sleepTimeSeconds": 7 * 3600, "awakeSleepSeconds": awake,
                                          "sleepScores": {"overall": {"value": 88}}}, "restingHeartRate": rhr})
    w(base, "stats", d, {"restingHeartRate": 99, "averageStressLevel": 25})
    w(base, "respiration", d, {"avgSleepRespirationValue": resp})
    w(base, "spo2", d, {"avgSleepSpO2": 98.0, "averageSpO2": 95.0})
    w(base, "body_battery", d, [{"charged": 80}])
    w(base, "training_readiness", d, [{"score": 70, "level": "MODERATE"}])


def test_full_day(tmp_path):
    full_day(tmp_path, D0)
    (h,) = daily_health(tmp_path, D0, D0)
    assert h.hrv_last_night_ms == 65 and h.hrv_weekly_ms == 64 and h.hrv_status == "BALANCED"
    assert h.rhr_bpm == 50 and h.sleep_h == 7.0 and h.awake_min == 10.0 and h.sleep_score == 88
    assert h.respiration_brpm == 13.0 and h.stress_avg == 25 and h.spo2_pct == 98.0
    assert h.body_battery_charged == 80 and h.readiness_score == 70 and h.readiness_level == "MODERATE"


def test_missing_and_range_inclusive(tmp_path):
    full_day(tmp_path, D0)
    days = daily_health(tmp_path, D0, D0 + timedelta(days=2))
    assert [d.date for d in days] == ["2026-01-01", "2026-01-02", "2026-01-03"]
    assert days[1] == HealthDay(date="2026-01-02")


def test_default_range_28_days(tmp_path):
    assert len(daily_health(tmp_path)) == 28


def test_shape_variants(tmp_path):
    w(tmp_path, "hrv", D0, None)
    w(tmp_path, "sleep", D0, {"dailySleepDTO": None})
    w(tmp_path, "body_battery", D0, [])
    w(tmp_path, "training_readiness", D0, [])
    (h,) = daily_health(tmp_path, D0, D0)
    assert h.hrv_last_night_ms is None and h.sleep_h is None and h.body_battery_charged is None
    d = D0 + timedelta(days=1)
    w(tmp_path, "training_readiness", d, {"score": 40, "level": "LOW"})  # dict
    w(tmp_path, "spo2", d, {"averageSpO2": 96.0, "avgSleepSpO2": None})  # fallback
    w(tmp_path, "stats", d, {"restingHeartRate": 52})  # stats rhr fallback
    w(tmp_path, "respiration", d, {"avgSleepRespirationValue": -1.0})
    (h,) = daily_health(tmp_path, d, d)
    assert h.readiness_score == 40 and h.spo2_pct == 96.0 and h.rhr_bpm == 52 and h.respiration_brpm is None


def test_rhr_metric_fallback_and_corrupt(tmp_path):
    w(tmp_path, "rhr", D0, {"allMetrics": {"metricsMap": {"WELLNESS_RESTING_HEART_RATE": [{"value": 49.0}]}}})
    (tmp_path / "hrv").mkdir()
    (tmp_path / "hrv" / f"{D0.isoformat()}.json").write_text("{not json")
    (h,) = daily_health(tmp_path, D0, D0)
    assert h.rhr_bpm == 49.0 and h.hrv_last_night_ms is None


def test_readiness_prefers_morning(tmp_path):
    w(tmp_path, "training_readiness", D0, [
        {"timestamp": "2026-01-01T21:55", "score": 50, "level": "MODERATE", "inputContext": "UPDATE_REALTIME_VARIABLES"},
        {"timestamp": "2026-01-01T06:06", "score": 71, "level": "HIGH", "inputContext": "AFTER_WAKEUP_RESET"},
    ])
    (h,) = daily_health(tmp_path, D0, D0)
    assert (h.readiness_score, h.readiness_level) == (71, "HIGH")


def build(tmp_path, n=30, overrides=None):
    overrides = overrides or {}
    for i in range(n):
        d = D0 + timedelta(days=i)
        kw = {"rhr": 50 + (i % 2), "hrv": 65 + (i % 3) - 1}
        kw.update(overrides.get(i, {}))
        full_day(tmp_path, d, **kw)
    return daily_health(tmp_path, D0, D0 + timedelta(days=n - 1))


def kinds(flags, day_idx):
    ds = (D0 + timedelta(days=day_idx)).isoformat()
    return {f.kind for f in flags if f.date == ds}


def test_single_night_dip_no_multiday(tmp_path):
    days = build(tmp_path, overrides={20: {"rhr": 58, "hrv": 40}})
    fl = health_flags(days)
    assert {"rhr_elevated", "hrv_low"} <= kinds(fl, 20)
    assert not any(f.kind == "multi_day" for f in fl)


def test_two_day_signature(tmp_path):
    days = build(tmp_path, overrides={20: {"rhr": 58, "hrv": 40}, 21: {"rhr": 59, "hrv": 41}})
    fl = health_flags(days)
    assert "multi_day" in kinds(fl, 21)
    assert "multi_day" not in kinds(fl, 20)


def test_other_flags_and_baseline_minimum(tmp_path):
    days = build(tmp_path, overrides={20: {"resp": 15.0, "awake": 50 * 60, "status": "LOW"}})
    k = kinds(health_flags(days), 20)
    assert {"respiration_elevated", "sleep_fragmented", "hrv_status_low"} <= k
    # first days lack a baseline (< 7 values): no relative flags
    days2 = build(tmp_path, n=5, overrides={4: {"rhr": 70}})
    assert not any(f.kind == "rhr_elevated" for f in health_flags(days2))


def test_cli_json(tmp_path):
    build(tmp_path, n=30, overrides={29: {"rhr": 60}})
    root = click.Group()
    register(root)
    r = CliRunner()
    to = (D0 + timedelta(days=29)).isoformat()
    res = r.invoke(root, ["health", "daily", "--from", "2026-01-25", "--to", to, "--json"], obj={"data_dir": tmp_path})
    assert res.exit_code == 0, res.output
    rows = json.loads(res.output)["data"]
    assert len(rows) == 6 and rows[-1]["rhr_bpm"] == 60 and "hrv_last_night_ms" in rows[0]
    res = r.invoke(root, ["health", "flags", "--from", "2026-01-25", "--to", to, "--json"], obj={"data_dir": tmp_path})
    assert res.exit_code == 0, res.output
    fl = json.loads(res.output)["data"]
    assert any(f["kind"] == "rhr_elevated" and f["date"] == to for f in fl)
    assert set(fl[0]) == {"date", "kind", "detail"}
    res = r.invoke(root, ["health", "daily", "--from", "2026-01-25", "--to", to], obj={"data_dir": tmp_path})
    assert res.exit_code == 0 and "date" in res.output.splitlines()[0]
