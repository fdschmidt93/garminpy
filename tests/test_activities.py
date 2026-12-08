import json
from datetime import datetime

from conftest import write_activity
from garminpy.activities import Activity, Lap, load_activities


def _summary(**kw):
    s = {"activityId": 1, "startTimeLocal": "2026-01-10 08:00:00", "distance": 5000.0, "duration": 1500.0}
    s.update(kw)
    return s


def test_activity_type_none_is_safe():
    a = Activity.from_summary(_summary(activityType=None))
    assert a.activity_type == "unknown"
    a = Activity.from_summary(_summary(activityType={"typeKey": None}))
    assert a.activity_type == "unknown"


def test_lap_missing_distance_duration_are_none():
    lap = Lap.from_lap_dto({"lapIndex": 2})
    assert lap.distance_m is None and lap.duration_s is None and lap.pace_min_per_km is None
    lap = Lap.from_lap_dto({"distance": 1000, "duration": 300})
    assert lap.pace_min_per_km == 5.0


def test_summary_dto_fallback(tmp_path):
    write_activity(tmp_path, "123", summary_nested=True, duration_s=600)
    acts = load_activities("running", base=tmp_path)
    assert len(acts) == 1 and acts[0].distance_m > 0 and acts[0].avg_hr == 140.0
    assert acts[0].date.isoformat() == "2026-01-10"


def test_start_time_gmt_and_local_date():
    a = Activity.from_summary(_summary(startTimeGMT="2026-01-10 07:00:00"))
    assert a.start_time_gmt == datetime(2026, 1, 10, 7, 0)
    assert a.date.isoformat() == "2026-01-10" and a.start_time.hour == 8
    assert Activity.from_summary(_summary()).start_time_gmt is None
