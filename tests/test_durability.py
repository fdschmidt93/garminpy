from conftest import write_activity
from garminpy.activities import load_activities
from garminpy.durability import durability_runs


def _run(tmp_path, aid, **kw):
    write_activity(tmp_path, aid, **kw)
    acts = load_activities("running", base=tmp_path)
    rs = durability_runs(acts, base=tmp_path, steady_only=False, include_invalid=True, min_duration_s=0)
    return [r for r in rs if r.id == aid][0]


def test_steady_run_valid_and_drift_detected(tmp_path):
    r = _run(tmp_path, "1", duration_s=2700, speed=3.0, hr=lambda t: 140 + t / 2700 * 10)
    assert r.decouple_valid and r.reason is None
    assert 2 < r.decouple_pace < 9


def test_pause_does_not_pollute(tmp_path):
    # HR collapses during a 5 min pause and is recovering for a while afterwards
    hr = lambda t: 120.0 if 900 <= t < 1200 else (130.0 if 1200 <= t < 1260 else 140.0)
    r = _run(tmp_path, "2", duration_s=2700, speed=3.0, hr=hr, stops=[(900, 300)])
    assert r.decouple_valid
    assert abs(r.decouple_pace) < 1.0


def test_progression_flagged_invalid(tmp_path):
    r = _run(tmp_path, "3", duration_s=2700, speed_fn=lambda t: 2.5 + t / 2700 * 1.5)
    assert not r.decouple_valid and r.reason
    assert r.decouple_pace is None


def test_short_run_invalid(tmp_path):
    r = _run(tmp_path, "4", duration_s=1300)
    assert not r.decouple_valid and "clean" in r.reason
