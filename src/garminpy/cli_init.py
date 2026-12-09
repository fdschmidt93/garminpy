"""`garminpy init`: guided setup that fetches data, prepares coach storage, and builds the dashboard."""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

import click

from garminpy.cli_common import DATE, confirm_overwrite, data_dir_of, token_dir_of
from garminpy.cli_fetch import (
    DEFAULT_DELAY,
    DEFAULT_REFRESH_DAYS,
    DEFAULT_RETRIES,
    DEFAULT_WORKERS,
    MAX_WORKERS,
)
from garminpy.coach import list_reports
from garminpy.metrics import list_available


DEFAULT_WINDOW_DAYS = 90


def _is_interactive(yes: bool) -> bool:
    return (not yes) and sys.stdin.isatty() and sys.stdout.isatty()


def _parse_metrics(raw: str) -> list[str]:
    avail = list_available()
    if raw.strip().lower() == "all":
        return avail
    chosen = [m.strip() for m in raw.split(",") if m.strip()]
    unknown = [m for m in chosen if m not in avail]
    if unknown:
        raise click.ClickException(
            f"Unknown metric(s): {', '.join(unknown)}. Valid: all or {', '.join(avail)}"
        )
    return chosen


def register(root: click.Group) -> None:
    @root.command("init")
    @click.option("--from", "-f", "from_date", type=DATE, default=None,
                  help="Start date for backfill (default: 90 days ago).")
    @click.option("--to", "-t", "to_date", type=DATE, default=None,
                  help="End date for backfill (default: today).")
    @click.option("--metrics", default="all", show_default=True,
                  help="Daily metrics to fetch: 'all' or comma-separated list.")
    @click.option("--type", "-T", "activity_type", default="all", show_default=True,
                  help="Activity type(s) to fetch: 'all' or sport name.")
    @click.option("--workers", "-w", type=click.IntRange(1, MAX_WORKERS), default=DEFAULT_WORKERS, show_default=True,
                  help="Parallel download workers (max 4; use 1 for large back-fills).")
    @click.option("--retries", type=click.IntRange(0, 10), default=DEFAULT_RETRIES, show_default=True,
                  help="Max retries on rate-limit/transient errors.")
    @click.option("--delay", type=click.FloatRange(0.0, 30.0), default=DEFAULT_DELAY, show_default=True,
                  help="Mean jitter delay (seconds) between requests.")
    @click.option("--out", "-o", type=click.Path(path_type=Path),
                  default=Path("garminpy-dashboard.html"), show_default=True,
                  help="Output path for the offline HTML dashboard.")
    @click.option("--force", is_flag=True,
                  help="Re-download cached data and overwrite existing dashboard without prompting.")
    @click.option("--yes", "-y", is_flag=True,
                  help="Skip interactive prompts and proceed with flag/default values.")
    @click.option("--ref-pace", default="5:50", show_default=True,
                  help="Reference pace (m:ss per km) for the dashboard's normalised-HR trend.")
    @click.option("--skip-fetch", is_flag=True, help="Skip fetching daily health metrics.")
    @click.option("--skip-activities", is_flag=True, help="Skip fetching activities.")
    @click.option("--skip-ui", is_flag=True, help="Skip building the HTML dashboard.")
    @click.option("--open", "open_browser", is_flag=True, help="Open the dashboard in a browser when done.")
    @click.pass_context
    def init_cmd(
        ctx: click.Context,
        from_date: date | None,
        to_date: date | None,
        metrics: str,
        activity_type: str,
        workers: int,
        retries: int,
        delay: float,
        out: Path,
        ref_pace: str,
        force: bool,
        yes: bool,
        skip_fetch: bool,
        skip_activities: bool,
        skip_ui: bool,
        open_browser: bool,
    ) -> None:
        """Download Garmin history, prepare coaching storage, and build the local dashboard.

        Interactive by default: prompts for date range, scope, and confirmation before
        overwriting files. Pass --yes (and optionally --force) for non-interactive runs.
        """
        interactive = _is_interactive(yes)
        today = date.today()
        end_d = to_date or today
        start_d = from_date or (end_d - timedelta(days=DEFAULT_WINDOW_DAYS))

        if interactive:
            click.echo("garminpy setup — press Enter to accept defaults:", err=True)
            start_d = click.prompt("  Start date (YYYY-MM-DD)", default=start_d, type=DATE, err=True)
            end_d = click.prompt("  End date (YYYY-MM-DD)", default=end_d, type=DATE, err=True)
            if not skip_fetch:
                metrics = click.prompt("  Daily metrics ('all' or comma-separated)", default=metrics, err=True)
            if not skip_activities:
                activity_type = click.prompt("  Activity sports ('all' or sport name)", default=activity_type, err=True)
            if not force:
                force = click.confirm("  Force re-download cached data / overwrite existing dashboard?", default=False, err=True)

        if start_d > end_d:
            raise click.ClickException(f"Start date ({start_d}) cannot be after end date ({end_d}).")

        metric_list = [] if skip_fetch else _parse_metrics(metrics)
        days = (end_d - start_d).days + 1
        data_dir = data_dir_of(ctx)
        token_dir = token_dir_of(ctx)

        # Dashboard overwrite check happens up-front so a decline never wastes a download.
        build_ui = not skip_ui
        allow_overwrite = True
        if build_ui:
            try:
                allow_overwrite = confirm_overwrite(
                    out, force=force, label="dashboard file", allow_prompt=interactive,
                )
            except click.ClickException as e:
                if interactive:  # user declined: keep fetching, skip only the dashboard
                    click.echo(f"{e.message} Skipping the dashboard step; data will still be fetched.", err=True)
                    build_ui = False
                else:
                    raise

        # Request estimate before any network work.
        if not (skip_fetch and skip_activities):
            n_metric_reqs = days * len(metric_list)
            click.echo("Estimated Garmin requests:", err=True)
            if not skip_fetch:
                click.echo(f"  daily metrics: {days} days x {len(metric_list)} metrics = up to {n_metric_reqs} requests "
                           f"(stored days older than {DEFAULT_REFRESH_DAYS} days are skipped unless --force)", err=True)
            if not skip_activities:
                click.echo("  activities: 1 listing + up to 2 requests (details, splits) per new activity", err=True)
            click.echo(f"  workers={workers}, delay~{delay}s per request", err=True)
            if interactive and not click.confirm("Proceed?", default=True, err=True):
                raise click.ClickException("Aborted before any download.")

        # 1. Verify authentication when any network download is requested
        if not (skip_fetch and skip_activities):
            from garminpy.client import get_client

            try:
                get_client(token_dir)
                click.echo(f"[1/4] Garmin auth OK ({token_dir})", err=True)
            except Exception as e:
                if interactive and click.confirm(f"Garmin auth unavailable ({e}). Run login now?", default=True, err=True):
                    auth_grp = root.commands.get("auth")
                    login_cmd = auth_grp.commands.get("login") if isinstance(auth_grp, click.Group) else None
                    if login_cmd is None:
                        raise click.ClickException("auth login command unavailable.") from e
                    ctx.invoke(login_cmd)
                else:
                    raise click.ClickException(f"Garmin authentication required ({e}). Run `garminpy auth login`.") from e
        else:
            click.echo("[1/4] Skipping auth check (offline mode)", err=True)

        # 2. Fetch daily health metrics
        if not skip_fetch:
            fetch_cmd = root.commands["fetch"]
            click.echo(f"[2/4] Fetching {len(metric_list)} daily metric(s) for {start_d}..{end_d} ({days} days)...", err=True)
            for m in metric_list:
                ctx.invoke(
                    fetch_cmd,
                    metric=m,
                    cdate=end_d,
                    days=days,
                    do_save=True,
                    do_print=False,
                    force=force,
                    refresh_days=DEFAULT_REFRESH_DAYS,
                    workers=workers,
                    retries=retries,
                    delay=delay,
                )
        else:
            click.echo("[2/4] Skipping daily metric fetch", err=True)

        # 3. Fetch activities + details + splits
        if not skip_activities:
            acts_cmd = root.commands["activities"]
            click.echo(f"[3/4] Fetching '{activity_type}' activities from {start_d}..{end_d}...", err=True)
            ctx.invoke(
                acts_cmd,
                from_date=start_d,
                to_date=end_d,
                activity_type=activity_type,
                details=True,
                splits=True,
                force=force,
                workers=workers,
                retries=retries,
                delay=delay,
            )
        else:
            click.echo("[3/4] Skipping activities fetch", err=True)

        # 4. Prepare coach directory & build offline dashboard
        coach_dir = data_dir / "coach"
        coach_dir.mkdir(parents=True, exist_ok=True)
        existing_reports = list_reports(data_dir)
        if existing_reports:
            sports_cnt = len({r["sport"] for r in existing_reports})
            click.echo(
                f"[4/4] Coach store ready ({coach_dir}): {len(existing_reports)} version(s) across {sports_cnt} sport(s).",
                err=True,
            )
        else:
            click.echo(
                f"[4/4] Coach store prepared at {coach_dir}. "
                "To add AI coaching reports, invoke the `sports-coach` skill in your coding agent.",
                err=True,
            )

        if build_ui:
            ui_grp = root.commands["ui"]
            build_cmd = ui_grp.commands["build"]
            ctx.invoke(
                build_cmd,
                out=out,
                from_date=start_d,
                to_date=end_d,
                activity_type=activity_type,
                ref_pace=ref_pace,
                open_browser=open_browser,
                force=allow_overwrite,
            )
