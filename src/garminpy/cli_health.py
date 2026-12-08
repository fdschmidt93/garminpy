"""`garminpy health` command group (registered by the integrator)."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta

import click

from garminpy.cli_common import emit

from garminpy.health import daily_health, health_flags

_COLS = [
    ("date", "date", "{}"), ("hrv", "hrv_last_night_ms", "{:.0f}"), ("hrv7", "hrv_weekly_ms", "{:.0f}"),
    ("status", "hrv_status", "{}"), ("rhr", "rhr_bpm", "{:.0f}"), ("sleep_h", "sleep_h", "{:.1f}"),
    ("awake", "awake_min", "{:.0f}"), ("score", "sleep_score", "{:.0f}"), ("resp", "respiration_brpm", "{:.1f}"),
    ("stress", "stress_avg", "{:.0f}"), ("bb", "body_battery_charged", "{:.0f}"), ("spo2", "spo2_pct", "{:.0f}"),
    ("ready", "readiness_score", "{:.0f}"), ("level", "readiness_level", "{}"),
]


def _range(from_d, to_d):
    to_d = to_d.date() if to_d else date.today()
    from_d = from_d.date() if from_d else to_d - timedelta(days=27)
    return from_d, to_d


def _opts(f):
    f = click.option("--json", "as_json", is_flag=True, help="Output JSON only.")(f)
    f = click.option("--to", "to_d", type=click.DateTime(["%Y-%m-%d"]), help="End date (default today).")(f)
    f = click.option("--from", "from_d", type=click.DateTime(["%Y-%m-%d"]), help="Start date (default 27 days before --to).")(f)
    return f


def _table(rows: list[list[str]], headers: list[str]) -> None:
    widths = [max(len(h), *(len(r[i]) for r in rows)) if rows else len(h) for i, h in enumerate(headers)]
    click.echo("  ".join(h.ljust(w) for h, w in zip(headers, widths)).rstrip())
    for r in rows:
        click.echo("  ".join(c.ljust(w) for c, w in zip(r, widths)).rstrip())


def register(cli_root: click.Group) -> None:
    @cli_root.group()
    def health() -> None:
        """Daily overnight-health table and anomaly flags."""

    @health.command("daily")
    @_opts
    @click.pass_context
    def daily(ctx, from_d, to_d, as_json):
        """One row per day: HRV, RHR, sleep, respiration, SpO2, readiness."""
        f, t = _range(from_d, to_d)
        days = daily_health(ctx.obj["data_dir"], f, t)
        if as_json:
            emit([d.to_dict() for d in days], True, command="health daily", from_date=f, to_date=t)
            return
        rows = []
        for d in days:
            dd = d.to_dict()
            rows.append([("-" if dd[k] is None else fmt.format(dd[k])) for _, k, fmt in _COLS])
        _table(rows, [h for h, _, _ in _COLS])

    @health.command("flags")
    @_opts
    @click.option("--baseline", "baseline", type=int, default=28, show_default=True, help="Baseline window in days.")
    @click.pass_context
    def flags(ctx, from_d, to_d, as_json, baseline):
        """Flag RHR/HRV/respiration/sleep anomalies vs a trailing baseline."""
        f, t = _range(from_d, to_d)
        days = daily_health(ctx.obj["data_dir"], f - timedelta(days=baseline), t)
        out = [x for x in health_flags(days, baseline) if x.date >= f.isoformat()]
        if as_json:
            emit([x.to_dict() for x in out], True, command="health flags", from_date=f, to_date=t)
            return
        if not out:
            click.echo("No flags.")
            return
        _table([[x.date, x.kind, x.detail] for x in out], ["date", "kind", "detail"])
