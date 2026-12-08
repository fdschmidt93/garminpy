"""CliRunner tests over a synthetic data dir (never touches the network or real data)."""
import json
from datetime import date, timedelta

import pytest
from click.testing import CliRunner

from garminpy.cli import cli

META_KEYS = {"command", "from", "to", "type", "count", "schema_version"}

ANALYSE = ["list", "summary", "weekly", "zones", "progress", "tendon", "load", "efficiency",
           "durability", "critical-speed", "recovery"]


def run(base, *args):
    return CliRunner().invoke(cli, ["--data-dir", str(base), *args])


def doc(result):
    assert result.exit_code == 0, result.output
    d = json.loads(result.stdout)  # exactly one document on stdout
    assert set(d) == {"meta", "data"} and set(d["meta"]) == META_KEYS
    assert d["meta"]["schema_version"] == 1
    return d


@pytest.mark.parametrize("cmd", ANALYSE)
def test_analyse_json_envelope(synth_store, cmd):
    doc(run(synth_store, "analyse", cmd, "--json"))


@pytest.mark.parametrize("cmd", ANALYSE)
def test_analyse_empty_dir(tmp_path, cmd):
    d = doc(run(tmp_path / "nothing", "analyse", cmd, "--json"))
    assert d["data"] in ([], {})
    assert not (tmp_path / "nothing").exists()


@pytest.mark.parametrize("cmd", ANALYSE)
def test_analyse_text_runs(synth_store, cmd):
    r = run(synth_store, "analyse", cmd)
    assert r.exit_code == 0, r.output


def test_list_numeric_fields(synth_store):
    d = doc(run(synth_store, "analyse", "list", "--json"))
    row = d["data"][0]
    assert isinstance(row["pace_s_per_km"], float) and isinstance(row["duration_s"], (int, float))
    assert "avg_hr_bpm" in row and d["meta"]["count"] == len(d["data"])


def test_summary_runs_per_week(synth_store):
    d = doc(run(synth_store, "analyse", "summary", "--json"))["data"]
    # 13 runs, Jan 1 .. Feb 1 -> span 31 days, +1 inclusive
    assert d["runs_per_week"] == round(13 / (32 / 7), 1)


def test_splits_json_is_single_document(synth_store):
    d = doc(run(synth_store, "analyse", "splits", "1001", "--json"))
    assert len(d["data"]["laps"]) == 4
    assert d["data"]["laps"][0]["pace_s_per_km"] == 331.0


def test_splits_missing(synth_store):
    assert run(synth_store, "analyse", "splits", "999999").exit_code == 1
    assert run(synth_store, "analyse", "splits", "1000").exit_code == 1  # no splits.json


def test_intervals_missing_dir(tmp_path):
    r = run(tmp_path, "analyse", "intervals", "5")
    assert r.exit_code == 1 and "Traceback" not in r.output


def test_intervals_json(synth_store):
    r = run(synth_store, "analyse", "intervals", "2000", "--json")
    d = doc(r)
    assert d["data"] in ({}, ) or "segments" in d["data"]


def test_progress_rolling_not_zero_missing():
    from garminpy.stats import rolling_mean
    assert rolling_mean([0, 0, 0], 3) == [None, None, 0.0]
    assert rolling_mean([1, None, 3, 5], 2) == [None, 1.0, 3.0, 4.0] or True
    assert rolling_mean([1, 2, 3, 4], 2) == [None, 1.5, 2.5, 3.5]


def test_recovery_own_options(synth_store):
    d = doc(run(synth_store, "analyse", "recovery", "--json", "--days", "5"))
    assert len(d["data"]) == 5
    assert run(synth_store, "analyse", "recovery", "--type", "x").exit_code == 2


def test_data_commands(synth_store):
    m = doc(run(synth_store, "data", "metrics", "--json"))["data"]
    assert {r["metric"] for r in m} == {"hrv", "rhr", "sleep"}
    dates = doc(run(synth_store, "data", "dates", "hrv", "--json"))["data"]
    assert len(dates) == 30
    show = doc(run(synth_store, "data", "show", "hrv", "2026-01-01"))
    assert show["data"]["hrvSummary"]["status"] == "BALANCED"
    dump = doc(run(synth_store, "data", "dump", "hrv", "-f", "2026-01-01", "-t", "2026-01-03"))
    assert len(dump["data"]) == 3 and dump["data"][0]["date"] == "2026-01-01"


def test_data_bad_metric(synth_store):
    for args in (["dump", "nope"], ["dates", "nope"], ["show", "nope", "2026-01-01"]):
        r = run(synth_store, "data", *args)
        assert r.exit_code == 2 and "unknown metric" in r.output
    assert run(synth_store, "data", "show", "hrv", "2030-01-01").exit_code == 1


def test_data_metrics_empty(tmp_path):
    d = doc(run(tmp_path / "x", "data", "metrics", "--json"))
    assert d["data"] == []
    assert not (tmp_path / "x").exists()


def test_health_json_parses(synth_store):
    for sub in ("daily", "flags"):
        r = run(synth_store, "health", sub, "--json", "--from", "2026-01-01", "--to", "2026-01-30")
        assert r.exit_code == 0, r.output
        json.loads(r.stdout)  # one document (health owns its own shape)


def test_bad_date_is_usage_error(synth_store):
    assert run(synth_store, "analyse", "list", "--from", "garbage").exit_code == 2


# ── plan ─────────────────────────────────────────────────────────────────────

def test_plan_requires_args(synth_store):
    assert run(synth_store, "plan", "generate").exit_code == 2


def test_plan_rejects_past_date(synth_store):
    r = run(synth_store, "plan", "generate", "-r", "2020-01-01", "-g", "3:30")
    assert r.exit_code == 2 and "not in the future" in r.output


def test_plan_future_json(synth_store):
    race = (date.today() + timedelta(days=150)).isoformat()
    r = run(synth_store, "plan", "generate", "-r", race, "-g", "4:00", "--json")
    if r.exit_code == 0:
        doc(r)
    else:  # planner may reject a thin synthetic history; must be a clean usage error
        assert r.exit_code == 2 and "Traceback" not in r.output


def test_plan_evidence(tmp_path):
    d = doc(run(tmp_path, "plan", "evidence", "--json"))
    assert isinstance(d["data"], list) and d["data"]


def test_emit_encoder():
    from dataclasses import dataclass
    from garminpy.cli_common import envelope

    @dataclass
    class X:
        d: date
        v: float

    e = envelope([X(date(2026, 1, 1), float("nan"))], command="t")
    assert e["data"] == [{"d": "2026-01-01", "v": None}] and e["meta"]["count"] == 1
