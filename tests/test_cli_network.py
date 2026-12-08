"""fetch / activities / auth with a fake client; the network is never touched."""
import json
from datetime import date

import pytest
from click.testing import CliRunner

import garminpy.cli_common as common
from garminpy.cli import cli


class FakeClient:
    full_name = "Tester"

    def __init__(self, acts=None, fail_dates=(), auth_fail=False):
        self.acts = acts or []
        self.fail_dates = set(fail_dates)
        self.auth_fail = auth_fail
        self.calls = []

    def get_stats(self, d):
        if self.auth_fail:
            from garminconnect import GarminConnectAuthenticationError
            raise GarminConnectAuthenticationError("expired")
        if d in self.fail_dates:
            raise RuntimeError("boom")
        return {"day": d}

    def get_activities_by_date(self, a, b, activitytype=None):
        return self.acts

    def get_activity_details(self, aid):
        self.calls.append(("details", aid))
        return {"d": aid}

    def get_activity_splits(self, aid):
        self.calls.append(("splits", aid))
        return {"lapDTOs": []}


@pytest.fixture
def patch_client(monkeypatch):
    def _patch(client):
        monkeypatch.setattr("garminpy.client.get_client", lambda token_dir=None: client)
        return client
    return _patch


def run(base, *args):
    return CliRunner().invoke(cli, ["--data-dir", str(base), "--token-dir", str(base / "tok"), *args])


def test_no_tokens_is_click_error(tmp_path):
    r = run(tmp_path, "fetch", "stats")
    assert r.exit_code == 1 and "auth login" in r.output and "Traceback" not in r.output


def test_fetch_print_single_array_and_saves(tmp_path, patch_client):
    patch_client(FakeClient())
    r = run(tmp_path, "fetch", "stats", "-d", "2026-01-03", "-n", "3", "--print")
    assert r.exit_code == 0
    d = json.loads(r.stdout)
    assert [x["date"] for x in d["data"]] == ["2026-01-03", "2026-01-02", "2026-01-01"]
    assert (tmp_path / "stats" / "2026-01-02.json").exists()


def test_fetch_failure_exit_1(tmp_path, patch_client):
    patch_client(FakeClient(fail_dates={"2026-01-02"}))
    r = run(tmp_path, "fetch", "stats", "-d", "2026-01-03", "-n", "3")
    assert r.exit_code == 1
    assert (tmp_path / "stats" / "2026-01-03.json").exists()


def test_fetch_aborts_on_auth_error(tmp_path, patch_client):
    patch_client(FakeClient(auth_fail=True))
    r = run(tmp_path, "fetch", "stats", "-d", "2026-01-03", "-n", "3")
    assert r.exit_code == 1 and "Aborting" in r.output
    assert not (tmp_path / "stats").exists()


def _act(i, day):
    return {"activityId": i, "activityName": f"A{i}", "startTimeLocal": f"{day} 08:00:00"}


def test_activities_merge_and_skip(tmp_path, patch_client):
    lst = tmp_path / "activities" / "running" / "list.json"
    lst.parent.mkdir(parents=True)
    lst.write_text(json.dumps([_act(1, "2026-01-01")]))
    c = patch_client(FakeClient(acts=[_act(2, "2026-01-05"), {"activityName": "no id"}]))
    r = run(tmp_path, "activities", "-f", "2026-01-01", "-t", "2026-01-31")
    assert r.exit_code == 0, r.output
    ids = [a["activityId"] for a in json.loads(lst.read_text())]
    assert sorted(ids) == [1, 2]
    assert len(c.calls) == 2
    run(tmp_path, "activities", "-f", "2026-01-01", "-t", "2026-01-31")
    assert len(c.calls) == 2  # already downloaded -> skipped
    run(tmp_path, "activities", "-f", "2026-01-01", "-t", "2026-01-31", "--force")
    assert len(c.calls) == 4
    assert not list((tmp_path / "activities" / "running" / "2").glob("*.tmp"))


def test_auth_status(tmp_path, patch_client):
    patch_client(FakeClient())
    r = run(tmp_path, "auth", "status")
    assert r.exit_code == 0 and "Tester" in r.output


def test_token_dir_envvar(tmp_path):
    r = CliRunner().invoke(cli, ["--data-dir", str(tmp_path), "fetch", "stats"],
                           env={"GARMINPY_TOKEN_DIR": str(tmp_path / "envtok")})
    assert "envtok" in r.output
