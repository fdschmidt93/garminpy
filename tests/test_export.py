import json
from datetime import date

from click.testing import CliRunner

from garminpy.cli import cli
from garminpy.export import export_bundle
from tests.conftest import write_activity


def test_export_bundle_shape(tmp_path):
    write_activity(tmp_path, "1", duration_s=3000, date="2026-01-10 08:00:00")
    write_activity(tmp_path, "2", duration_s=2400, date="2026-01-12 08:00:00")
    b = export_bundle(tmp_path, from_date=date(2026, 1, 1), to_date=date(2026, 1, 31))
    assert b["schema_version"] == 1
    assert [r["id"] for r in b["runs"]] == ["1", "2"]
    r = b["runs"][0]
    for k in ("date", "distance_km", "pace_s_per_km", "hr_at_ref_bpm", "decoupling_pct", "splits"):
        assert k in r
    assert r["splits"] and "gap_pace_s_per_km" in r["splits"][0]
    assert b["weekly"] and b["weekly"][0]["week"].startswith("2026-W")
    assert len(b["health"]) == 31
    json.dumps(b)  # serialisable


def test_export_empty_store(tmp_path):
    b = export_bundle(tmp_path, from_date=date(2026, 1, 1), to_date=date(2026, 1, 2))
    assert b["runs"] == [] and b["weekly"] == []


def test_ui_build_cli(tmp_path):
    write_activity(tmp_path, "1", duration_s=3000, date="2026-01-10 08:00:00")
    out = tmp_path / "dash.html"
    res = CliRunner().invoke(cli, ["--data-dir", str(tmp_path), "ui", "build", "-o", str(out),
                                   "--from", "2026-01-01", "--to", "2026-01-31"])
    assert res.exit_code == 0, res.output
    html = out.read_text()
    assert html.startswith("<!") or "<html" in html[:500].lower()
    assert '"schema_version": 1' in html or '"schema_version":1' in html
