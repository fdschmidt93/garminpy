"""`garminpy ui` command group: build the local, offline HTML dashboard."""

from __future__ import annotations

import webbrowser
from pathlib import Path

import click

from garminpy.cli_common import DATE, confirm_overwrite, data_dir_of
from garminpy.export import export_bundle
from garminpy.ui import build_dashboard_file, is_garminpy_dashboard


def register(cli_root: click.Group) -> None:
    @cli_root.group()
    def ui() -> None:
        """Local HTML dashboard (single self-contained file, no network)."""

    @ui.command("build")
    @click.option("-o", "--out", "out", type=click.Path(path_type=Path),
                  default=Path("garminpy-dashboard.html"), show_default=True,
                  help="Output HTML file. Contains your health data: keep it out of git.")
    @click.option("--from", "-f", "from_date", type=DATE, default=None,
                  help="Start date (default: 180 days before --to).")
    @click.option("--to", "-t", "to_date", type=DATE, default=None, help="End date (default: today).")
    @click.option("--type", "-T", "activity_type", default="all", show_default=True,
                  help="Activity type(s) to include: 'all', a sport name, or comma-separated list.")
    @click.option("--ref-pace", default="5:50", show_default=True,
                  help="Reference pace (m:ss per km) for normalised running HR.")
    @click.option("--open", "open_browser", is_flag=True, help="Open the file in a browser afterwards.")
    @click.option("--force", is_flag=True,
                  help="Overwrite the output HTML file if it already exists without prompting.")
    @click.pass_context
    def build(ctx, out, from_date, to_date, activity_type, ref_pace, open_browser, force):
        """Export activities across sports, weekly volume and overnight health into one HTML file."""
        try:
            m, s = ref_pace.split(":")
            ref = int(m) * 60 + int(s)
        except ValueError:
            raise click.BadParameter("use m:ss, e.g. 5:50", param_hint="--ref-pace")

        allow_overwrite = confirm_overwrite(
            out, force=force, label="dashboard file", overwrite_ok=is_garminpy_dashboard,
        )

        bundle = export_bundle(data_dir_of(ctx), activity_type=activity_type,
                               from_date=from_date, to_date=to_date, ref_pace_s_per_km=ref)
        try:
            path = build_dashboard_file(bundle, out, force=allow_overwrite)
        except FileExistsError as e:
            raise click.ClickException(str(e)) from e
        n_acts = len(bundle.get("activities", []))
        n_sports = len(bundle.get("sports", []))
        click.echo(
            f"Wrote {path} ({n_acts} activities across {n_sports} sport(s), {len(bundle['health'])} health days)",
            err=True,
        )
        click.echo(str(path.resolve()))
        if open_browser:
            webbrowser.open(path.resolve().as_uri())
