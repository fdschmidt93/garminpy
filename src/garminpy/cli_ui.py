"""`garminpy ui` command group: build the local, offline HTML dashboard."""

from __future__ import annotations

import webbrowser
from pathlib import Path

import click

from garminpy.cli_common import DATE, data_dir_of
from garminpy.export import export_bundle
from garminpy.ui import build_dashboard_file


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
    @click.option("--type", "-T", "activity_type", default="running", show_default=True)
    @click.option("--ref-pace", default="5:50", show_default=True,
                  help="Reference pace (m:ss per km) for normalised HR.")
    @click.option("--open", "open_browser", is_flag=True, help="Open the file in a browser afterwards.")
    @click.pass_context
    def build(ctx, out, from_date, to_date, activity_type, ref_pace, open_browser):
        """Export runs, weekly volume and overnight health into one HTML file."""
        try:
            m, s = ref_pace.split(":")
            ref = int(m) * 60 + int(s)
        except ValueError:
            raise click.BadParameter("use m:ss, e.g. 5:50", param_hint="--ref-pace")
        bundle = export_bundle(data_dir_of(ctx), activity_type=activity_type,
                               from_date=from_date, to_date=to_date, ref_pace_s_per_km=ref)
        path = build_dashboard_file(bundle, out)
        click.echo(f"Wrote {path} ({len(bundle['runs'])} runs, {len(bundle['health'])} days)", err=True)
        click.echo(str(path.resolve()))
        if open_browser:
            webbrowser.open(path.resolve().as_uri())
