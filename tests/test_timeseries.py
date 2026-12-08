import pytest

from garminpy.timeseries import (detect_hr_artifacts, detect_stops, hr_at, load_samples,
                                 rolling_mean, select_steady, splits, weighted_mean, Sample)
from tests.conftest import write_activity


def load(tmp_path, aid="1", **kw):
    write_activity(tmp_path, aid, **kw)
    return load_samples(aid, base=tmp_path)


def test_load_missing_metrics_gives_none(tmp_path):
    s = load(tmp_path, gap=False, power=False, cadence=False,
             drop_keys=("directGroundContactTime", "directStrideLength", "directPower",
                        "directGradeAdjustedSpeed", "directSumMissing"))
    assert s and s[0].gct_ms is None and s[0].stride_cm is None and s[0].gap_m_s is None
    assert s[0].power_w is None and s[0].cadence_spm is None and s[0].speed_m_s is not None
    sp = splits(s)
    assert sp[0].power_w is None and sp[0].gct_ms is None and sp[0].gap_pace_s_per_km == pytest.approx(333.3, abs=1)


def test_load_file_missing(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_samples("nope", base=tmp_path)


def test_rolling_mean_time_based():
    s = [Sample(t_s=0, hr_bpm=100), Sample(t_s=1, hr_bpm=110), Sample(t_s=20, hr_bpm=200)]
    r = rolling_mean(s, "hr_bpm", window_s=4)
    assert r[0] == pytest.approx(105) and r[2] == 200
    assert rolling_mean([Sample(t_s=0)], "hr_bpm") == [None]


def test_detect_stops(tmp_path):
    s = load(tmp_path, stops=[(600, 30)], duration_s=1200)
    stops = detect_stops(s)
    assert len(stops) == 1
    assert 590 <= stops[0].t_start_s <= 602 and stops[0].duration_s >= 25
    assert detect_stops(load(tmp_path, "2")) == []


def test_steady_excludes_after_stop_and_window(tmp_path):
    s = load(tmp_path, stops=[(600, 30)], duration_s=1800)
    sel = select_steady(s)
    assert sel
    assert not any(600 <= x.t_s <= 630 + 60 - 1 for x in sel)
    assert any(x.t_s > 700 for x in sel)
    win = select_steady(s, km_window=(1.0, 2.0))
    assert win and all(1000 <= x.dist_m <= 2000 for x in win)


def test_pace_band(tmp_path):
    s = load(tmp_path, speed=3.0)  # 333 s/km
    assert select_steady(s, pace_band_s_per_km=(320, 385))
    assert select_steady(s, pace_band_s_per_km=(250, 300)) == []
    # fallback to speed when GAP absent
    s2 = load(tmp_path, "2", speed=3.0, gap=False)
    assert select_steady(s2, pace_band_s_per_km=(320, 385))


def test_splits_1000_and_250(tmp_path):
    s = load(tmp_path, duration_s=1000, speed=4.0, hr=lambda t: 100 + t / 10)  # 4 km
    sp = splits(s)
    assert len(sp) == 4 and sp[0].start_m == 0 and sp[0].end_m == 1000
    assert sp[0].pace_s_per_km == pytest.approx(250, abs=1)
    assert sp[0].hr_bpm < sp[1].hr_bpm < sp[2].hr_bpm
    assert sp[0].hr_max_bpm >= sp[0].hr_bpm
    assert sp[0].cadence_spm == 180 and sp[0].power_w == 250
    assert len(splits(s, every_m=250)) == 16


def test_time_weighted_mean():
    # a 2-second sample at 100 followed by an 8-second sample at 200 -> weighted
    s = [Sample(t_s=0, hr_bpm=100), Sample(t_s=2, hr_bpm=200), Sample(t_s=10, hr_bpm=200)]
    assert weighted_mean(s, "hr_bpm") == pytest.approx((100 * 2 + 200 * 8 + 200 * 8) / 18)


def test_hr_at(tmp_path):
    s = load(tmp_path, hr=lambda t: 100 + t / 60)
    r = hr_at(s, [120, 100000])
    assert r[120] == pytest.approx(102, abs=0.5) and r[100000] is None


def test_artifact_jump_flagged(tmp_path):
    def hr(t):
        if t < 200: return 158.0
        if t < 215: return 158.0 - (t - 200) * 27 / 15
        return 131.0
    s = load(tmp_path, hr=hr, duration_s=900)
    arts = detect_hr_artifacts(s)
    assert any(a.kind == "implausible_jump" and 195 <= a.t_start_s <= 220 for a in arts)


def test_smooth_trace_not_flagged(tmp_path):
    s = load(tmp_path, hr=lambda t: 130 + t / 60, duration_s=1800)
    assert detect_hr_artifacts(s) == []


def test_jump_with_speed_change_not_flagged(tmp_path):
    def sp(t): return 2.5 if t < 200 else 4.5
    def hr(t): return 140.0 if t < 200 else 140 + min(t - 200, 15) * 2
    s = load(tmp_path, hr=hr, speed_fn=sp, duration_s=600)
    assert not [a for a in detect_hr_artifacts(s) if a.kind == "implausible_jump"]


def test_start_spike(tmp_path):
    def hr(t):
        if t < 60: return 120.0
        if t < 200: return 160.0
        return 135.0 if t >= 215 else 160 - (t - 200) * 25 / 15
    s = load(tmp_path, hr=hr, duration_s=900)
    arts = detect_hr_artifacts(s)
    sp = [a for a in arts if a.kind == "start_spike"]
    assert sp and sp[0].t_start_s <= 70


def test_cadence_lock(tmp_path):
    def hr(t): return 180.0 if 300 <= t < 360 else 140.0
    s = load(tmp_path, hr=hr, duration_s=900)
    assert any(a.kind == "cadence_lock" for a in detect_hr_artifacts(s))


def test_no_hr_no_crash(tmp_path):
    s = load(tmp_path, hr_fn_none=True)
    assert detect_hr_artifacts(s) == []
    assert splits(s)[0].hr_bpm is None
