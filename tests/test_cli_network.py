"""fetch / activities / auth with a fake client; the network is never touched."""
import json
import threading
from datetime import date

import pytest
from click.testing import CliRunner

import garminpy.cli_common as common
import garminpy.cli_fetch as cli_fetch
from garminpy.cli import cli
from garminpy.client import clone_client


class FakeClient:
    full_name = "Tester"

    def __init__(self, acts=None, fail_dates=(), auth_fail=False, fail_details=(), null_dates=(),
                 rate_limit_counts=None, conn_error_counts=None):
        self.acts = acts or []
        self.fail_dates = set(fail_dates)
        self.auth_fail = auth_fail
        self.fail_details = set(fail_details)
        self.null_dates = set(null_dates)
        self.rate_limit_counts = dict(rate_limit_counts or {})
        self.conn_error_counts = dict(conn_error_counts or {})
        self.calls = []
        self._lock = threading.Lock()

    def get_stats(self, d):
        with self._lock:
            self.calls.append(("stats", d))
            rl_left = self.rate_limit_counts.get(d, 0)
            if rl_left > 0:
                self.rate_limit_counts[d] = rl_left - 1
                from garminconnect import GarminConnectTooManyRequestsError
                raise GarminConnectTooManyRequestsError("429 too many requests")
            ce = self.conn_error_counts.get(d)
            if ce is not None:
                count, msg = ce if isinstance(ce, tuple) else (ce, "HTTP error: 503")
                if count > 0:
                    self.conn_error_counts[d] = (count - 1, msg)
                    from garminconnect import GarminConnectConnectionError
                    raise GarminConnectConnectionError(msg)
        if self.auth_fail:
            from garminconnect import GarminConnectAuthenticationError
            raise GarminConnectAuthenticationError("expired")
        if d in self.fail_dates:
            raise RuntimeError("boom")
        if d in self.null_dates:
            return None
        return {"day": d}

    def get_activities_by_date(self, a, b, activitytype=None):
        return self.acts

    def get_activity_details(self, aid):
        with self._lock:
            self.calls.append(("details", aid))
        if aid in self.fail_details:
            raise RuntimeError("details boom")
        return {"d": aid}

    def get_activity_splits(self, aid):
        with self._lock:
            self.calls.append(("splits", aid))
        return {"lapDTOs": []}


@pytest.fixture
def patch_client(monkeypatch):
    monkeypatch.setattr(cli_fetch, "_sleep", lambda s: None)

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


def test_fetch_skips_cached_past_days_and_force_redownloads(tmp_path, patch_client):
    c = patch_client(FakeClient())
    r1 = run(tmp_path, "fetch", "stats", "-d", "2026-01-03", "-n", "3")
    assert r1.exit_code == 0, r1.output
    assert set(c.calls) == {("stats", "2026-01-03"), ("stats", "2026-01-02"), ("stats", "2026-01-01")}

    # Second run over overlapping range skips cached days and only fetches missing day
    c.calls.clear()
    r2 = run(tmp_path, "fetch", "stats", "-d", "2026-01-04", "-n", "3", "--print")
    assert r2.exit_code == 0, r2.output
    assert c.calls == [("stats", "2026-01-04")]
    assert "skipped 2 (cached)" in r2.stderr
    d = json.loads(r2.stdout)
    assert [x["date"] for x in d["data"]] == ["2026-01-04", "2026-01-03", "2026-01-02"]

    # --force re-downloads already-stored days
    c.calls.clear()
    r3 = run(tmp_path, "fetch", "stats", "-d", "2026-01-03", "-n", "2", "--force")
    assert r3.exit_code == 0, r3.output
    assert set(c.calls) == {("stats", "2026-01-03"), ("stats", "2026-01-02")}


def test_fetch_always_refetches_today(tmp_path, patch_client):
    today = date.today().isoformat()
    c = patch_client(FakeClient())
    assert run(tmp_path, "fetch", "stats").exit_code == 0
    assert run(tmp_path, "fetch", "stats").exit_code == 0
    assert c.calls == [("stats", today), ("stats", today)]


def test_fetch_all_cached_skips_auth(tmp_path):
    # Pre-populate without tokens; fetch should succeed without calling get_client
    stats_dir = tmp_path / "stats"
    stats_dir.mkdir(parents=True)
    (stats_dir / "2026-01-01.json").write_text(json.dumps({"day": "2026-01-01"}))
    r = run(tmp_path, "fetch", "stats", "-d", "2026-01-01", "-n", "1")
    assert r.exit_code == 0, r.output
    assert "skipped 1 (cached)" in r.output


def test_fetch_redownloads_corrupt_or_empty_payloads(tmp_path, patch_client):
    stats_dir = tmp_path / "stats"
    stats_dir.mkdir(parents=True)
    (stats_dir / "2026-01-04.json").write_text("{corrupt")
    (stats_dir / "2026-01-03.json").write_text("")
    (stats_dir / "2026-01-02.json").write_text("null")
    (stats_dir / "2026-01-01.json").write_text(json.dumps({"a": None, "b": []}))

    c = patch_client(FakeClient())
    r = run(tmp_path, "fetch", "stats", "-d", "2026-01-04", "-n", "4", "--print")
    assert r.exit_code == 0, r.output
    assert set(c.calls) == {("stats", f"2026-01-0{i}") for i in (1, 2, 3, 4)}
    assert json.loads(r.stdout)["meta"]["failed"] == []


def test_fetch_refresh_window_refetches_recent_stored_days(tmp_path, patch_client):
    from datetime import timedelta
    today = date.today()
    stats_dir = tmp_path / "stats"
    stats_dir.mkdir(parents=True)
    ds = [today - timedelta(days=i) for i in range(4)]
    for d in ds:
        (stats_dir / f"{d}.json").write_text(json.dumps({"day": "stored"}))
    c = patch_client(FakeClient())
    r = run(tmp_path, "fetch", "stats", "-n", "4")
    assert r.exit_code == 0, r.output
    # today, -1, -2 re-fetched (default --refresh-days 2); -3 skipped
    assert {x[1] for x in c.calls} == {d.isoformat() for d in ds[:3]}
    c.calls.clear()
    assert run(tmp_path, "fetch", "stats", "-n", "4", "--refresh-days", "0").exit_code == 0
    assert {x[1] for x in c.calls} == {ds[0].isoformat()}


def test_fetch_old_nonempty_skipped_old_empty_refetched(tmp_path, patch_client):
    stats_dir = tmp_path / "stats"
    stats_dir.mkdir(parents=True)
    (stats_dir / "2026-01-02.json").write_text(json.dumps({"day": "stored"}))
    (stats_dir / "2026-01-01.json").write_text("{}")
    c = patch_client(FakeClient())
    r = run(tmp_path, "fetch", "stats", "-d", "2026-01-02", "-n", "2")
    assert r.exit_code == 0, r.output
    assert c.calls == [("stats", "2026-01-01")]


def test_fetch_print_reports_failed_dates_in_meta(tmp_path, patch_client):
    patch_client(FakeClient(fail_dates={"2026-01-01"}))
    r = run(tmp_path, "fetch", "stats", "-d", "2026-01-02", "-n", "2", "--print", "--workers", "1")
    assert r.exit_code == 1
    assert json.loads(r.stdout)["meta"]["failed"] == ["2026-01-01"]


def test_workers_capped_and_defaults():
    r = CliRunner().invoke(cli, ["fetch", "stats", "--workers", "5"])
    assert r.exit_code != 0
    assert cli_fetch.DEFAULT_WORKERS == 2 and cli_fetch.DEFAULT_DELAY == 0.75


def test_http_status_detection_prefers_attribute():
    class Resp:
        status_code = 404
    class Http(Exception):
        response = Resp()
    try:
        try:
            raise Http("x")
        except Http as inner:
            raise RuntimeError("opaque") from inner
    except RuntimeError as e:
        assert cli_fetch._is_permanent_client_error(e)
    assert not cli_fetch._is_permanent_client_error(RuntimeError("HTTP error: 503"))
    assert cli_fetch._is_permanent_client_error(RuntimeError("API client error (404): x"))


def test_activities_null_details_count_as_missing(tmp_path, patch_client):
    c = patch_client(FakeClient(acts=[_act(2, "2026-01-05")]))
    assert run(tmp_path, "activities", "-f", "2026-01-01", "-t", "2026-01-31").exit_code == 0
    adir = next((tmp_path / "activities").glob("*/2"))
    (adir / "details.json").write_text("null")
    (adir / "splits.json").write_text("{}")
    c.calls.clear()
    assert run(tmp_path, "activities", "-f", "2026-01-01", "-t", "2026-01-31").exit_code == 0
    assert set(c.calls) == {("details", "2"), ("splits", "2")}


def test_fetch_no_save_does_not_use_cache(tmp_path, patch_client):
    stats_dir = tmp_path / "stats"
    stats_dir.mkdir(parents=True)
    (stats_dir / "2026-01-01.json").write_text(json.dumps({"day": "stale"}))

    c = patch_client(FakeClient())
    r = run(tmp_path, "fetch", "stats", "-d", "2026-01-01", "--no-save", "--print")
    assert r.exit_code == 0, r.output
    assert c.calls == [("stats", "2026-01-01")]
    assert json.loads(r.stdout)["data"] == [{"date": "2026-01-01", "data": {"day": "2026-01-01"}}]
    assert json.loads((stats_dir / "2026-01-01.json").read_text()) == {"day": "stale"}


def test_activities_failed_download_not_marked_downloaded(tmp_path, patch_client):
    patch_client(FakeClient(acts=[_act(2, "2026-01-05")], fail_details={"2"}))
    r = run(tmp_path, "activities", "-f", "2026-01-01", "-t", "2026-01-31")
    assert r.exit_code == 1
    assert "+splits" in r.output
    assert "+details" not in r.output
    assert "failed: details" in r.output


def test_fetch_retries_rate_limit_and_records_backoff_and_jitter(tmp_path, monkeypatch, patch_client):
    sleeps = []
    monkeypatch.setattr(cli_fetch, "_sleep", lambda s: sleeps.append(s))
    c = patch_client(FakeClient(rate_limit_counts={"2026-01-01": 2}))
    r = run(tmp_path, "fetch", "stats", "-d", "2026-01-01", "-n", "1", "--workers", "1", "--delay", "0.2", "--retries", "3")
    assert r.exit_code == 0, r.output
    assert len(c.calls) == 3
    assert (tmp_path / "stats" / "2026-01-01.json").exists()
    assert "Rate limited" in r.output
    # Should have jitter sleeps (~0.1-0.3s) and two 429 cooldown sleeps (>= 10s)
    assert sum(1 for s in sleeps if s >= 10.0) == 2
    assert sum(1 for s in sleeps if 0.05 <= s <= 0.4) >= 3


def test_fetch_aborts_after_exhausting_rate_limit_retries(tmp_path, patch_client):
    patch_client(FakeClient(rate_limit_counts={"2026-01-01": 5}))
    r = run(tmp_path, "fetch", "stats", "-d", "2026-01-01", "-n", "1", "--retries", "2")
    assert r.exit_code == 1
    assert "Aborting" in r.output
    assert not (tmp_path / "stats" / "2026-01-01.json").exists()


def test_fetch_retries_transient_connection_error_but_not_4xx(tmp_path, patch_client):
    c = patch_client(FakeClient(conn_error_counts={
        "2026-01-02": (2, "HTTP error: 503 Service Unavailable"),
        "2026-01-01": (5, "API client error (404): Not Found"),
    }))
    r = run(tmp_path, "fetch", "stats", "-d", "2026-01-02", "-n", "2", "--workers", "1", "--retries", "3")
    assert r.exit_code == 1
    assert (tmp_path / "stats" / "2026-01-02.json").exists()
    assert not (tmp_path / "stats" / "2026-01-01.json").exists()
    # 2026-01-02 retried twice (3 calls), 2026-01-01 was 4xx so only 1 call
    assert c.calls.count(("stats", "2026-01-02")) == 3
    assert c.calls.count(("stats", "2026-01-01")) == 1


def test_fetch_parallel_preserves_print_order(tmp_path, patch_client):
    patch_client(FakeClient())
    r = run(tmp_path, "fetch", "stats", "-d", "2026-01-10", "-n", "10", "--workers", "4", "--print")
    assert r.exit_code == 0, r.output
    d = json.loads(r.stdout)
    assert [x["date"] for x in d["data"]] == [f"2026-01-{day:02d}" for day in range(10, 0, -1)]


def test_clone_client_isolates_garth_session():
    from garminconnect import Garmin

    parent = Garmin()
    parent.display_name = "tester"
    parent.full_name = "Test User"
    parent.garth.domain = "garmin.com"
    lock = threading.Lock()

    c1 = clone_client(parent, lock)
    c2 = clone_client(parent, lock)
    assert c1 is not parent and c2 is not parent and c1 is not c2
    assert c1.garth is not parent.garth and c1.garth.sess is not c2.garth.sess
    assert c1.display_name == "tester" and c1.garth.retries == 0


def test_activities_type_all_routes_into_sport_buckets(tmp_path, patch_client):
    acts = [
        {"activityId": 10, "activityName": "Trail Run", "startTimeLocal": "2026-01-05 08:00:00",
         "activityType": {"typeKey": "trail_running", "parentTypeId": 1}},
        {"activityId": 20, "activityName": "Gravel Ride", "startTimeLocal": "2026-01-06 08:00:00",
         "activityType": {"typeKey": "gravel_cycling", "parentTypeId": 2}},
    ]
    c = patch_client(FakeClient(acts=acts))
    r = run(tmp_path, "activities", "--type", "all", "-f", "2026-01-01", "-t", "2026-01-31")
    assert r.exit_code == 0, r.output
    assert (tmp_path / "activities" / "running" / "10" / "details.json").exists()
    assert (tmp_path / "activities" / "cycling" / "20" / "details.json").exists()
    assert len(c.calls) == 4
    # Re-running skips all cached files across both buckets
    r2 = run(tmp_path, "activities", "--type", "all", "-f", "2026-01-01", "-t", "2026-01-31")
    assert r2.exit_code == 0 and len(c.calls) == 4
