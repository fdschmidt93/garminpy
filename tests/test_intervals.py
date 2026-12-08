import json

from conftest import write_activity
from garminpy.intervals import detect_intervals


def _speed(dip=True):
    def f(t):
        if t < 300:
            return 3.0               # warm-up 5:33
        if t < 600:
            return 3.3 if (dip and 420 <= t < 450) else 4.0   # rep 1, 30 s mild dip (5:03)
        if t < 800:
            return 2.5               # recovery 6:40
        if t < 1000:
            return 4.0               # rep 2
        return 2.5
    return f


def test_mild_dip_stays_one_rep(tmp_path):
    write_activity(tmp_path, "10", duration_s=1200, speed_fn=_speed(True))
    segs = detect_intervals("10", base=tmp_path)
    fast = [s for s in segs if s.kind == "fast"]
    assert len(fast) == 2
    assert 270 <= fast[0].duration_sec <= 330
    assert fast[0].avg_pace_s_per_km < 270
    assert segs[0].kind == "warmup" and segs[-1].kind == "cooldown"
    assert fast[0].start_idx < fast[0].end_idx <= fast[1].start_idx


def test_zero_watt_power_filtered(tmp_path):
    d = write_activity(tmp_path, "11", duration_s=1200, speed_fn=_speed(False))
    p = d / "details.json"
    data = json.loads(p.read_text())
    keys = [m["key"] for m in sorted(data["metricDescriptors"], key=lambda m: m["metricsIndex"])]
    pi, ti = keys.index("directPower"), keys.index("sumElapsedDuration")
    for row in data["activityDetailMetrics"]:
        if row["metrics"][ti] < 300:
            row["metrics"][pi] = 0.0
    p.write_text(json.dumps(data))
    segs = detect_intervals("11", base=tmp_path)
    assert segs[0].kind == "warmup" and segs[0].avg_power is None
    assert [s for s in segs if s.kind == "fast"][0].avg_power == 250.0


def test_segment_indices_and_pace(tmp_path):
    write_activity(tmp_path, "12", duration_s=1200, speed_fn=_speed(False))
    fast = [s for s in detect_intervals("12", base=tmp_path) if s.kind == "fast"]
    for s in fast:
        assert abs(s.avg_pace_s_per_km - 250) < 5   # 4.0 m/s
        assert abs(s.distance_m / s.duration_sec - 4.0) < 0.1
