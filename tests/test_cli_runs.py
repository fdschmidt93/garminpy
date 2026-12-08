import json

import click
import pytest
from click.testing import CliRunner

from garminpy.cli_runs import parse_band, parse_km, parse_pace, register
from tests.conftest import write_activity


@click.group()
@click.option("--data-dir", type=click.Path(), default=None)
@click.pass_context
def root(ctx, data_dir):
    ctx.ensure_object(dict)
    ctx.obj["data_dir"] = __import__("pathlib").Path(data_dir)


@root.group()
def analyse():
    pass


register(analyse)


@pytest.fixture
def store(tmp_path):
    write_activity(tmp_path, "100", date="2026-01-01 08:00:00", duration_s=2400, hr=lambda t: 150.0)
    write_activity(tmp_path, "101", date="2026-01-08 08:00:00", duration_s=2400, hr=lambda t: 145.0)
    write_activity(tmp_path, "102", date="2026-01-15 08:00:00", duration_s=2400, hr=lambda t: 140.0)
    return tmp_path


def run(store, *args):
    r = CliRunner().invoke(root, ["--data-dir", str(store), "analyse", *args])
    assert r.exit_code == 0, r.output
    return r.output


def test_parsers():
    assert parse_pace("5:50") == 350
    assert parse_band("5:20-6:00") == (320, 360)
    assert parse_km("1.5-8.3") == (1.5, 8.3)
    for bad, fn in [("5-50", parse_pace), ("6:00-5:00", parse_band), ("5:20", parse_band), ("8-2", parse_km), ("x", parse_km)]:
        with pytest.raises(click.BadParameter):
            fn(bad)


def test_run_latest_json(store):
    out = json.loads(run(store, "run", "latest", "--json"))["data"]
    assert out["activity_id"] == "102" and out["date"] == "2026-01-15"
    for k in ("splits", "stops", "hr_at_minutes", "artifacts", "steady", "decoupling_pct",
              "avg_hr_excluding_artifacts_bpm", "distance_km", "training_load"):
        assert k in out
    assert out["steady"]["hr_bpm"] == pytest.approx(140)
    assert out["splits"][0]["gap_pace_s_per_km"] == pytest.approx(333.3, abs=1)


def test_run_human(store):
    out = run(store, "run", "101", "--every", "500")
    assert "gap" in out and "5:33" in out and "HR artefacts: none" in out


def test_run_bad_id_and_band(store):
    r = CliRunner().invoke(root, ["--data-dir", str(store), "analyse", "run", "999"])
    assert r.exit_code != 0
    r = CliRunner().invoke(root, ["--data-dir", str(store), "analyse", "run", "100", "--band", "bad"])
    assert r.exit_code == 2 and "invalid pace band" in r.output


def test_compare_json(store):
    out = json.loads(run(store, "compare", "102", "--against", "100", "--against", "101", "--json"))["data"]
    assert out["target"]["activity_id"] == "102" and len(out["references"]) == 2
    assert out["target_minus_reference_mean"]["hr_bpm"] == pytest.approx(-7.5)
    out = json.loads(run(store, "compare", "102", "--band", "5:20-6:00", "--km", "1-6", "--ref-pace", "5:50", "--json"))["data"]
    assert len(out["references"]) == 2 and out["ref_pace_s_per_km"] == 350
    assert "TARGET" in run(store, "compare", "102")


def test_trend_json(store):
    out = json.loads(run(store, "trend", "--since", "2026-01-01", "--min-km", "5", "--json"))["data"]
    assert [r["date"] for r in out] == ["2026-01-01", "2026-01-08", "2026-01-15"]
    assert [r["days_since"] for r in out] == [0, 7, 14]
    assert "hr_at_ref_bpm" in out[0]
    out = json.loads(run(store, "trend", "--from", "2026-01-08", "--json"))["data"]
    assert len(out) == 2 and "days_since" not in out[0]
    assert run(store, "trend").count("\n") >= 4
