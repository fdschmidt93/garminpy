"""`garminpy coach` commands: save, list, and inspect versioned AI sports-coaching reports."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import click

from garminpy.cli_common import confirm_overwrite, data_dir_of, emit, json_option
from garminpy.coach import (
    LEVELS,
    coach_path,
    list_reports,
    load_report,
    normalize_sport_key,
    prepare_report,
    save_report,
    validate_report,
)


def register(root: click.Group) -> None:
    @root.group()
    def coach() -> None:
        """Manage versioned multi-level sports-coaching reports shown in the dashboard UI."""

    @coach.command("save")
    @click.argument("sport", default="all")
    @click.option("--in", "-i", "in_path", type=str, required=True,
                  help="Path to coaching report JSON file, or '-' to read from stdin.")
    @click.option("--model", "-m", default=None,
                  help="Human-readable model name that generated the report (overrides JSON 'model').")
    @click.option("--harness", default=None,
                  help="Agent harness that generated the report, e.g. Antigravity, Claude Code, Cursor.")
    @click.option("--force", "-f", is_flag=True,
                  help="Overwrite an identical existing coaching report version without prompting.")
    @click.pass_context
    def coach_save(ctx, sport: str, in_path: str, model: str | None, harness: str | None, force: bool) -> None:
        """Validate and save a versioned coaching report JSON for SPORT ('all', 'running', 'cycling', ...)."""
        try:
            key = normalize_sport_key(sport)
        except ValueError as e:
            raise click.ClickException(str(e)) from e

        try:
            raw = sys.stdin.read() if in_path == "-" else Path(in_path).read_text(encoding="utf-8")
            payload = json.loads(raw)
        except OSError as e:
            raise click.ClickException(f"Could not read {in_path}: {e}") from e
        except json.JSONDecodeError as e:
            raise click.ClickException(f"Invalid JSON in {in_path}: {e}") from e

        if not isinstance(payload, dict):
            raise click.ClickException("Report root must be a JSON object.")

        prepared = prepare_report(key, payload, model=model, harness=harness)
        errs = validate_report(prepared)
        if errs:
            raise click.ClickException("Invalid coaching report:\n- " + "\n- ".join(errs))
        base = data_dir_of(ctx)
        try:
            target = coach_path(key, base, version_id=prepared["version_id"])
        except ValueError as e:
            raise click.ClickException(str(e)) from e
        allow_overwrite = confirm_overwrite(
            target,
            force=force,
            label=f"coaching report version '{prepared['version_id']}' for '{key}'",
            allow_prompt=(in_path != "-"),
        )

        try:
            out = save_report(key, prepared, base=base, model=model, harness=harness, force=allow_overwrite)
        except (ValueError, FileExistsError) as e:
            raise click.ClickException(str(e)) from e

        click.echo(f"Saved coaching report for '{key}' ({prepared['version_id']}) -> {out}", err=True)
        click.echo(str(out))

    @coach.command("list")
    @click.option("--latest-only", is_flag=True, help="Show only the latest version per sport.")
    @json_option
    @click.pass_context
    def coach_list(ctx, latest_only: bool, as_json: bool) -> None:
        """List stored coaching report versions."""
        rows = list_reports(data_dir_of(ctx), latest_only=latest_only)

        def text():
            for r in rows:
                mark = "*" if r.get("is_latest") else " "
                span = ""
                if r.get("period_from") or r.get("period_to"):
                    span = f" ({r.get('period_from') or '?'}..{r.get('period_to') or '?'})"
                who = ""
                if r.get("model"):
                    who = f"  by {r['model']}" + (f" ({r['harness']})" if r.get("harness") else "")
                vid = r.get("version_id") or "-"
                click.echo(
                    f"{mark} {r['sport']:<14} {vid:<30} {r['dimensions']} dims{span}{who}"
                )

        emit(rows, as_json, text, command="coach list", empty_msg="No stored coaching reports.")

    @coach.command("show")
    @click.argument("sport", default="all")
    @click.option("--version", "-v", default=None,
                  help="Specific version id (or unique substring); defaults to latest.")
    @click.option("--level", "-l", type=click.Choice(LEVELS, case_sensitive=False),
                  default="intermediate", show_default=True,
                  help="Audience level for text output.")
    @json_option
    @click.pass_context
    def coach_show(ctx, sport: str, version: str | None, level: str, as_json: bool) -> None:
        """Display a stored coaching report (latest or specific version)."""
        try:
            rep = load_report(sport, base=data_dir_of(ctx), version=version)
        except ValueError as e:
            raise click.ClickException(str(e)) from e
        if rep is None:
            hint = f" version '{version}'" if version else ""
            raise click.ClickException(f"No coaching report stored for '{sport}'{hint}.")

        def text():
            ov = (rep.get("overview") or {}).get(level, {})
            click.echo(f"=== {rep.get('sport_label', sport)} Coaching Report ({level.title()}) ===")
            if rep.get("version_id"):
                click.echo(f"Version: {rep['version_id']}")
            if rep.get("period_from") or rep.get("period_to"):
                click.echo(f"Period: {rep.get('period_from') or '?'} .. {rep.get('period_to') or '?'}")
            if rep.get("model"):
                click.echo(
                    f"Model: {rep['model']}" + (f" ({rep['harness']})" if rep.get("harness") else "")
                )
            click.echo(f"\n{ov.get('headline', '')}\n{ov.get('executive_summary', '')}\n")
            if ov.get("top_priorities"):
                click.echo("Top priorities:")
                for i, p in enumerate(ov["top_priorities"], 1):
                    click.echo(f"  {i}. {p}")
            if ov.get("next_week_focus"):
                click.echo(f"\nNext-week focus: {ov['next_week_focus']}")
            for dim in rep.get("dimensions") or []:
                dl = (dim.get("levels") or {}).get(level, {})
                click.echo(f"\n--- {dim.get('title')} [{dim.get('status', 'info').upper()}] ---")
                click.echo(f"{dl.get('headline', '')}\n{dl.get('summary', '')}")
                for f in dl.get("findings") or []:
                    click.echo(f"  • {f}")
                for rec in dl.get("recommendations") or []:
                    click.echo(f"  → {rec}")

        emit(rep, as_json, text, command="coach show", type_=sport, count=1)
