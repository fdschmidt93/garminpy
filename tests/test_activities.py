import json
from datetime import datetime

from conftest import write_activity
from garminpy.activities import (
    Activity, Lap, list_activity_types, load_activities,
    sport_category, store_bucket_for_activity,
)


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


def test_sport_categories_and_store_buckets():
    assert sport_category("trail_running") == "running"
    assert sport_category("gravel_cycling") == "cycling"
    assert sport_category("mountaineering") == "hiking"
    assert sport_category("indoor_climbing") == "climbing"
    assert sport_category("backcountry_skiing") == "skiing"
    assert store_bucket_for_activity({"activityType": {"typeKey": "trail_running", "parentTypeId": 1}}) == "running"
    assert store_bucket_for_activity({"activityType": {"typeKey": "gravel_cycling", "parentTypeId": 2}}) == "cycling"
    assert store_bucket_for_activity({"activityType": {"typeKey": "resort_skiing", "parentTypeId": 165}}) == "winter_sports"


def test_load_activities_all_and_sport_filters(tmp_path):
    write_activity(tmp_path, "1", duration_s=1800, date="2026-01-10 08:00:00", atype="running")
    write_activity(tmp_path, "2", duration_s=3600, speed=7.0, date="2026-01-11 08:00:00", atype="cycling")
    # Write a cycling subtype stored in cycling dir
    p = tmp_path / "activities" / "cycling" / "2" / "summary.json"
    s = json.loads(p.read_text())
    s["activityType"] = {"typeKey": "gravel_cycling", "parentTypeId": 2}
    p.write_text(json.dumps(s))

    assert list_activity_types(tmp_path) == ["cycling", "running"]
    all_acts = load_activities("all", base=tmp_path)
    assert [a.id for a in all_acts] == ["1", "2"]
    assert all_acts[1].sport == "cycling" and all_acts[1].activity_type == "gravel_cycling"
    assert [a.id for a in load_activities("gravel_cycling", base=tmp_path)] == ["2"]
    assert [a.id for a in load_activities("running,cycling", base=tmp_path)] == ["1", "2"]
