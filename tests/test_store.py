import json
from datetime import date

from garminpy import store


def test_read_does_not_mkdir(tmp_path):
    base = tmp_path / "nope"
    assert store.load("hrv", date(2026, 1, 1), base) is None
    assert store.list_dates("hrv", base) == []
    assert store.list_metrics(base) == []
    assert not base.exists()


def test_corrupt_and_empty_json(tmp_path, capsys):
    d = tmp_path / "hrv"
    d.mkdir()
    (d / "2026-01-01.json").write_text("{not json")
    (d / "2026-01-02.json").write_text("")
    assert store.load("hrv", date(2026, 1, 1), tmp_path) is None
    assert store.load("hrv", date(2026, 1, 2), tmp_path) is None
    err = capsys.readouterr().err
    assert "corrupt" in err and "empty" in err


def test_atomic_save_roundtrip(tmp_path):
    p = store.save("hrv", date(2026, 1, 1), {"a": 1}, tmp_path)
    assert json.loads(p.read_text()) == {"a": 1}
    assert [f.name for f in p.parent.iterdir()] == ["2026-01-01.json"]
    assert store.load("hrv", date(2026, 1, 1), tmp_path) == {"a": 1}


def test_list_metrics_excludes_non_metrics(tmp_path):
    for n in ("hrv", "activities", "random_dir"):
        (tmp_path / n).mkdir()
    (tmp_path / "file.txt").write_text("x")
    assert store.list_metrics(tmp_path) == ["hrv"]


def test_read_json_missing_sentinel_distinguishes_null(tmp_path):
    p_null = store.metric_path("hrv", date(2026, 1, 1), tmp_path)
    p_null.parent.mkdir(parents=True)
    p_null.write_text("null")
    p_missing = store.metric_path("hrv", date(2026, 1, 2), tmp_path)
    assert store.read_json(p_null, default=store.MISSING) is None
    assert store.read_json(p_missing, default=store.MISSING) is store.MISSING
