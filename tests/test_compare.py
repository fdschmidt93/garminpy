import pytest

from garminpy.compare import (DEFAULT_HR_PACE_SLOPE, decoupling_pct, normalise_hr, pooled_hr_pace_slope,
                              run_report, steady_metrics, trend)
from garminpy.timeseries import load_samples
from tests.conftest import write_activity


def samples(tmp_path, aid="1", **kw):
    write_activity(tmp_path, aid, **kw)
    return load_samples(aid, base=tmp_path)


def test_normalise_hr():
    assert normalise_hr(144.8, 341, 350) == pytest.approx(144.8 + DEFAULT_HR_PACE_SLOPE * 9)
    assert normalise_hr(140, 350, 350) == 140
    assert normalise_hr(140, 330, 350) < 140 + 0.0001 + 20  # sanity
    assert normalise_hr(140, 330, 350) == pytest.approx(140 - 0.178 * 20)


def test_steady_metrics_basic(tmp_path):
    s = samples(tmp_path, speed=3.0, duration_s=2400, hr=lambda t: 140.0)
    m = steady_metrics("1", s, activity_date="2026-01-10")
    assert m and m.pace_s_per_km == pytest.approx(333.3, abs=0.5)
    assert m.hr_bpm == pytest.approx(140)
    assert m.m_per_beat == pytest.approx(3.0 * 60 / 140)
    assert m.w_per_bpm == pytest.approx(250 / 140)
    assert m.cadence_spm == 180 and m.gct_ms == 240 and m.date == "2026-01-10"
    assert m.hr_at_ref_bpm == pytest.approx(140 + DEFAULT_HR_PACE_SLOPE * (350 - 333.33), abs=0.05)
    assert m.drift_bpm == pytest.approx(0, abs=1e-6) and m.decoupling_pct == pytest.approx(0, abs=0.1)


def test_steady_none_when_few_or_no_hr(tmp_path):
    s = samples(tmp_path, speed=3.0, duration_s=60)
    assert steady_metrics("1", s) is None
    s2 = samples(tmp_path, "2", hr_fn_none=True, duration_s=2400)
    assert steady_metrics("2", s2) is None


def test_missing_power_gives_none(tmp_path):
    s = samples(tmp_path, duration_s=2400, power=False, cadence=False, gap=False)
    m = steady_metrics("1", s)
    assert m and m.w_per_bpm is None and m.cadence_spm is None


def test_decoupling_sign(tmp_path):
    s = samples(tmp_path, duration_s=3000, hr=lambda t: 130 + t / 60)  # HR rising, constant pace
    d = decoupling_pct(s, km_window=(0.5, 8.0))
    assert d is not None and d > 3
    s2 = samples(tmp_path, "2", duration_s=3000, hr=lambda t: 170 - t / 60)
    assert decoupling_pct(s2, km_window=(0.5, 8.0)) < -3


def test_drift_positive(tmp_path):
    s = samples(tmp_path, duration_s=3000, hr=lambda t: 130 + t / 60)
    m = steady_metrics("1", s, km_window=(0.5, 8.5), drift_kms=(1.0, 5.0))
    assert m.drift_bpm == pytest.approx(4000 / 3 / 60, abs=0.5)  # 4 km at 3 m/s


def test_pooled_slope(tmp_path):
    # HR = 200 - 0.2*pace  (slower -> lower), varying speed
    import math
    def sp(t): return 2.9 + 0.3 * math.sin(t / 150)
    def hr(t): return 200 - 0.2 * (1000 / sp(t))
    s = samples(tmp_path, duration_s=3000, speed_fn=sp, hr=hr)
    slope = pooled_hr_pace_slope([s], pace_band_s_per_km=(300, 400))
    assert slope == pytest.approx(-0.2, abs=0.03)
    assert pooled_hr_pace_slope([]) is None


def test_run_report_with_artifact(tmp_path):
    def hr(t):
        if t < 200: return 158.0
        if t < 215: return 158.0 - (t - 200) * 27 / 15
        return 131.0
    write_activity(tmp_path, "9", hr=hr, duration_s=1800, stops=[(900, 20)])
    r = run_report("9", base=tmp_path)
    assert r.date == "2026-01-10" and r.name == "Test" and r.avg_hr_bpm == 140.0
    assert r.training_load == 80.0
    assert any(a.kind == "implausible_jump" for a in r.artifacts)
    assert r.avg_hr_excluding_artifacts_bpm < 150
    assert r.stops and r.splits and set(r.hr_at_minutes) >= {"2", "3"}
    assert r.hr_at_minutes["2"] == pytest.approx(158, abs=1)


def test_run_report_nested_summary_and_no_summary(tmp_path):
    write_activity(tmp_path, "5", summary_nested=True, duration_s=1200)
    r = run_report("5", base=tmp_path)
    assert r.date == "2026-01-10" and r.training_load == 80.0
    write_activity(tmp_path, "6", write_summary=False, duration_s=1200)
    r = run_report("6", base=tmp_path)
    assert r.date == "" and r.distance_km > 3 and r.avg_hr_bpm is None


def test_trend_sorted_and_skips(tmp_path):
    write_activity(tmp_path, "2", duration_s=2400)
    write_activity(tmp_path, "1", duration_s=2400, hr=lambda t: 150.0)
    out = trend([("2", "2026-02-01"), ("1", "2026-01-01"), ("missing", "2026-03-01")], base=tmp_path)
    assert [m.activity_id for m in out] == ["1", "2"]
