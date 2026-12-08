from garminpy.activities import Activity
from garminpy.efficiency import classify, compute_ef, efficiency_runs, run_ef_detail


def act(i=1, km=10.0, hr=140.0, te=0.5, gap=None, max_hr=186.0, dur=3000.0):
    s = {"activityId": i, "startTimeLocal": "2026-01-1%d 08:00:00" % (i % 9), "distance": km * 1000,
         "duration": dur, "averageHR": hr, "maxHR": max_hr, "anaerobicTrainingEffect": te}
    if gap:
        s["avgGradeAdjustedSpeed"] = gap
    return Activity.from_summary(s)


def test_compute_ef_shared():
    assert compute_ef(3.0, 150) == 20.0
    assert compute_ef(None, 150) is None and compute_ef(3.0, 0) is None


def test_ef_source():
    assert run_ef_detail(act(gap=3.2))[1] == "gap"
    ef, src = run_ef_detail(act())
    assert src == "speed" and ef > 0
    runs = efficiency_runs([act(1, gap=3.2), act(2)])
    assert sorted(r.ef_source for r in runs) == ["gap", "speed"]


def test_classify_parameters_and_order():
    assert classify(act(km=20)) == "long"
    assert classify(act(km=15), long_run_km=12) == "long"
    assert classify(act(hr=170), max_hr=186) == "threshold"
    assert classify(act(hr=160), max_hr=186) == "tempo"
    assert classify(act(hr=170)) == "easy"                      # no HR thresholds known
    assert classify(act(hr=170), threshold_hr=165) == "threshold"
    assert classify(act(km=20, te=2.5)) == "long"               # long shadows speed ...
    assert classify(act(km=20, te=2.5), speed_over_long=True) == "speed"  # ... unless asked
