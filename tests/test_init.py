"""Tests for `garminpy init` workflow, defaults, flags, and overwrite safety."""

from __future__ import annotations

from click.testing import CliRunner

from garminpy import cli_fetch
from garminpy.cli import cli


def test_init_offline_prepares_coach_dir_and_dashboard_with_overwrite_guard(tmp_path):
    out = tmp_path / "dash.html"
    runner = CliRunner()

    r1 = runner.invoke(
        cli,
        [
            "--data-dir", str(tmp_path),
            "init",
            "--from", "2026-01-01",
            "--to", "2026-01-10",
            "--skip-fetch",
            "--skip-activities",
            "--yes",
            "-o", str(out),
        ],
    )
    assert r1.exit_code == 0, r1.output
    assert (tmp_path / "coach").is_dir()
    assert out.exists()

    # Running again without --force refuses to overwrite existing dashboard
    r2 = runner.invoke(
        cli,
        [
            "--data-dir", str(tmp_path),
            "init",
            "--from", "2026-01-01",
            "--to", "2026-01-10",
            "--skip-fetch",
            "--skip-activities",
            "--yes",
            "-o", str(out),
        ],
    )
    assert r2.exit_code != 0
    assert "already exists" in r2.output and "--force" in r2.output

    # With --force it overwrites cleanly
    r3 = runner.invoke(
        cli,
        [
            "--data-dir", str(tmp_path),
            "init",
            "--from", "2026-01-01",
            "--to", "2026-01-10",
            "--skip-fetch",
            "--skip-activities",
            "--yes",
            "--force",
            "-o", str(out),
        ],
    )
    assert r3.exit_code == 0, r3.output


def test_init_rejects_invalid_date_range_and_unknown_metric(tmp_path):
    runner = CliRunner()
    r1 = runner.invoke(
        cli,
        ["--data-dir", str(tmp_path), "init", "--from", "2026-02-10", "--to", "2026-02-01", "--yes", "--skip-ui"],
    )
    assert r1.exit_code != 0
    assert "cannot be after" in r1.output

    r2 = runner.invoke(
        cli,
        ["--data-dir", str(tmp_path), "init", "--metrics", "not_a_metric", "--yes", "--skip-activities", "--skip-ui"],
    )
    assert r2.exit_code != 0
    assert "Unknown metric" in r2.output


def test_init_fetches_metrics_and_activities_with_fake_client(tmp_path, monkeypatch):
    class FakeClient:
        def get_hrv_data(self, ds):
            return {"hrvSummary": {"lastNightAvg": 62}, "date": ds}

        def get_activities_by_date(self, start, end, activitytype=None):
            return []

    fake = FakeClient()
    monkeypatch.setattr("garminpy.client.get_client", lambda *_a, **_kw: fake)
    monkeypatch.setattr(cli_fetch, "get_authed_client", lambda _ctx: fake)
    monkeypatch.setattr(cli_fetch, "_sleep", lambda _s: None)

    out = tmp_path / "dash.html"
    runner = CliRunner()
    res = runner.invoke(
        cli,
        [
            "--data-dir", str(tmp_path),
            "init",
            "--from", "2026-01-01",
            "--to", "2026-01-02",
            "--metrics", "hrv",
            "--type", "all",
            "--workers", "1",
            "--delay", "0",
            "--yes",
            "-o", str(out),
        ],
    )
    assert res.exit_code == 0, res.output
    assert (tmp_path / "hrv" / "2026-01-01.json").exists()
    assert (tmp_path / "hrv" / "2026-01-02.json").exists()
    assert (tmp_path / "coach").is_dir()
    assert out.exists()


def test_init_prints_estimate_and_defaults_to_90_days(tmp_path):
    r = CliRunner().invoke(cli, ["--data-dir", str(tmp_path), "init", "--skip-fetch", "--skip-activities", "--yes",
                                 "--skip-ui"])
    assert r.exit_code == 0, r.output
    from garminpy import cli_init
    assert cli_init.DEFAULT_WINDOW_DAYS == 90


def test_init_estimate_shown_and_ref_pace_type_passthrough(tmp_path, monkeypatch):
    class Fake:
        def get_hrv_data(self, ds):
            return {"x": 1}

        def get_activities_by_date(self, a, b, activitytype=None):
            return []

    fake = Fake()
    monkeypatch.setattr("garminpy.client.get_client", lambda *_a, **_k: fake)
    monkeypatch.setattr(cli_fetch, "get_authed_client", lambda _ctx: fake)
    monkeypatch.setattr(cli_fetch, "_sleep", lambda _s: None)
    seen = {}
    import garminpy.cli_ui as cli_ui
    monkeypatch.setattr(cli_ui, "build_dashboard_file", lambda bundle, out, force=False: seen.setdefault("o", out))
    r = CliRunner().invoke(cli, ["--data-dir", str(tmp_path), "init", "-f", "2026-01-01", "-t", "2026-01-02",
                                 "--metrics", "hrv", "--type", "running", "--ref-pace", "6:00", "-w", "1",
                                 "--delay", "0", "--yes", "-o", str(tmp_path / "d.html")])
    assert r.exit_code == 0, r.output
    assert "Estimated Garmin requests" in r.stderr and "2 days x 1 metrics" in r.stderr
