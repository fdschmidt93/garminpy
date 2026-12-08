"""`garminpy fetch` and `garminpy activities`: network commands."""

from __future__ import annotations

from datetime import date, timedelta

import click

from garminpy.cli_common import DATE, data_dir_of, emit, get_authed_client
from garminpy.metrics import fetch_metric, list_available
from garminpy.store import MISSING, atomic_write_json, metric_path, read_json, save


def _fatal_errors() -> tuple[type[BaseException], ...]:
    """Errors that make continuing pointless (auth/rate limit)."""
    from garminconnect import GarminConnectAuthenticationError, GarminConnectTooManyRequestsError

    return (GarminConnectAuthenticationError, GarminConnectTooManyRequestsError)


def _status(msg: str) -> None:
    click.echo(msg, err=True)


def register(root: click.Group) -> None:
    @root.command()
    @click.argument("metric", type=click.Choice(list_available(), case_sensitive=False))
    @click.option("--date", "-d", "cdate", type=DATE, default=None,
                  help="Date to fetch (YYYY-MM-DD). Default: today.")
    @click.option("--days", "-n", type=click.IntRange(min=1), default=1, show_default=True,
                  help="Number of days to fetch (going backwards from --date).")
    @click.option("--save/--no-save", "do_save", default=True, help="Save to local store.")
    @click.option("--print/--no-print", "do_print", default=False,
                  help="Print fetched data to stdout as one JSON document ({meta, data}).")
    @click.option("--force", is_flag=True, help="Re-download days even if already stored.")
    @click.pass_context
    def fetch(ctx, metric: str, cdate: date | None, days: int, do_save: bool, do_print: bool, force: bool) -> None:
        """Fetch a daily metric from Garmin Connect.

        Past days already in the local store are skipped unless --force (today
        is always re-fetched). Status lines go to stderr; with --print stdout
        is a single JSON envelope whose data is a list of {date, data}. Exits 1
        if any day failed.
        """
        data_dir = data_dir_of(ctx)
        client = None
        today = date.today()
        target = cdate or today
        fatal = _fatal_errors()
        fetched = 0
        skipped = 0
        saved = 0
        failed = 0
        results: list[dict] = []

        for i in range(days):
            d = target - timedelta(days=i)
            if do_save and not force and d < today:
                cached = read_json(metric_path(metric, d, base=data_dir), default=MISSING)
                if cached is not MISSING:
                    _status(f"Skipped {metric}/{d} (cached)")
                    skipped += 1
                    if do_print:
                        results.append({"date": d.isoformat(), "data": cached})
                    continue

            if client is None:
                client = get_authed_client(ctx)

            try:
                payload = fetch_metric(client, metric, d)
            except fatal as e:
                raise click.ClickException(
                    f"Aborting: {type(e).__name__} fetching {metric} for {d}: {e}. "
                    "Run `garminpy auth login` or wait before retrying."
                ) from e
            except Exception as e:
                _status(f"Error fetching {metric} for {d}: {e}")
                failed += 1
                continue
            fetched += 1
            if do_save:
                path = save(metric, d, payload, base=data_dir)
                _status(f"Saved {metric}/{d} -> {path}")
                saved += 1
            if do_print:
                results.append({"date": d.isoformat(), "data": payload})

        parts = [f"Fetched {fetched}/{days} day(s) for '{metric}'"]
        if skipped:
            parts.append(f"skipped {skipped} (cached)")
        if do_save:
            parts.append(f"saved {saved}")
        if failed:
            parts.append(f"failed {failed}")
        _status(", ".join(parts) + ".")
        if do_print:
            emit(results, True, command="fetch", from_date=target - timedelta(days=days - 1),
                 to_date=target, type_=metric)
        if failed:
            ctx.exit(1)

    @root.command()
    @click.option("--from", "-f", "from_date", type=DATE, default=None,
                  help="Start date (YYYY-MM-DD). Default: 1 year before --to.")
    @click.option("--to", "-t", "to_date", type=DATE, default=None,
                  help="End date (YYYY-MM-DD). Default: today.")
    @click.option("--type", "-T", "activity_type", default="running", show_default=True,
                  help="Activity type filter (e.g. running, cycling, swimming).")
    @click.option("--details/--no-details", default=True, help="Also fetch time-series details per activity.")
    @click.option("--splits/--no-splits", default=True, help="Also fetch split data per activity.")
    @click.option("--force", is_flag=True, help="Re-download details/splits even if already stored.")
    @click.pass_context
    def activities(ctx, from_date, to_date, activity_type, details, splits, force) -> None:
        """Fetch activities (with details and splits) from Garmin Connect.

        The stored activity index (list.json) is merged by activityId, and
        details/splits already on disk are skipped unless --force.
        """
        data_dir = data_dir_of(ctx)
        client = get_authed_client(ctx)
        end = to_date or date.today()
        start = from_date or end - timedelta(days=365)
        fatal = _fatal_errors()

        _status(f"Fetching {activity_type} activities from {start} to {end}...")
        try:
            fetched = client.get_activities_by_date(start.isoformat(), end.isoformat(), activitytype=activity_type)
        except fatal as e:
            raise click.ClickException(f"Aborting: {type(e).__name__}: {e}") from e
        except Exception as e:
            raise click.ClickException(f"Could not list activities: {e}") from e
        _status(f"Found {len(fetched)} {activity_type} activities.")

        activities_dir = data_dir / "activities" / activity_type
        list_path = activities_dir / "list.json"

        # Merge by activityId (new data wins), keep activities outside this range.
        existing = read_json(list_path)
        merged: dict[str, dict] = {}
        if isinstance(existing, list):
            for item in existing:
                if isinstance(item, dict) and item.get("activityId") is not None:
                    merged[str(item["activityId"])] = item
        valid = []
        for act in fetched:
            if not isinstance(act, dict) or act.get("activityId") is None:
                _status("  Warning: skipping activity without activityId")
                continue
            merged[str(act["activityId"])] = act
            valid.append(act)
        ordered = sorted(merged.values(), key=lambda a: str(a.get("startTimeLocal", "")), reverse=True)
        atomic_write_json(list_path, ordered)
        _status(f"Saved activity list ({len(ordered)} total) -> {list_path}")

        failures = 0

        def download(act_dir, name, fn, aid) -> str:
            nonlocal failures
            target = act_dir / name
            if not force and target.exists() and target.stat().st_size > 0:
                return "cached"
            try:
                atomic_write_json(target, fn(aid))
            except fatal as e:
                raise click.ClickException(f"Aborting: {type(e).__name__} on {aid}: {e}") from e
            except Exception as e:
                _status(f"  Warning: could not fetch {name} for {aid}: {e}")
                failures += 1
                return "failed"
            return "downloaded"

        for i, act in enumerate(valid, 1):
            aid = str(act["activityId"])
            act_dir = activities_dir / aid
            atomic_write_json(act_dir / "summary.json", act)
            did = []
            failed_parts = []
            if details:
                res = download(act_dir, "details.json", client.get_activity_details, aid)
                if res == "downloaded":
                    did.append("details")
                elif res == "failed":
                    failed_parts.append("details")
            if splits:
                res = download(act_dir, "splits.json", client.get_activity_splits, aid)
                if res == "downloaded":
                    did.append("splits")
                elif res == "failed":
                    failed_parts.append("splits")
            label = f"{str(act.get('startTimeLocal', 'unknown'))[:10]} {act.get('activityName', 'unnamed')} ({aid})"
            suffix = ""
            if did:
                suffix += f" +{'+'.join(did)}"
            if failed_parts:
                suffix += f" (failed: {', '.join(failed_parts)})"
            if not suffix:
                suffix = " (cached)"
            _status(f"  [{i}/{len(valid)}] {label}{suffix}")

        _status(f"Done. {len(valid)} activities in {activities_dir}"
                + (f"; {failures} download(s) failed." if failures else "."))
        if failures:
            ctx.exit(1)
