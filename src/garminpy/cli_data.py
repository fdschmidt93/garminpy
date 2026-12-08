"""`garminpy data` commands: inspect the local store."""

from __future__ import annotations

from datetime import date

import click

from garminpy.cli_common import DATE, data_dir_of, emit, json_option
from garminpy.metrics import DAILY_METRICS
from garminpy.store import list_dates, list_metrics, load


def _metric_arg(fn):
    return click.argument("metric")(fn)


def _check_metric(metric: str) -> str:
    if metric not in DAILY_METRICS:
        raise click.BadParameter(
            f"unknown metric {metric!r}. Available: {', '.join(sorted(DAILY_METRICS))}",
            param_hint="METRIC",
        )
    return metric


def register(root: click.Group) -> None:
    @root.group()
    def data() -> None:
        """Inspect locally stored data."""

    @data.command("metrics")
    @json_option
    @click.pass_context
    def data_metrics(ctx, as_json) -> None:
        """List metrics that have stored data, with counts and date ranges."""
        base = data_dir_of(ctx)
        rows = []
        for m in list_metrics(base):
            ds = list_dates(m, base)
            rows.append({"metric": m, "days": len(ds),
                         "first_date": ds[0] if ds else None, "last_date": ds[-1] if ds else None})

        def text():
            for r in rows:
                click.echo(f"{r['metric']}: {r['days']} day(s), {r['first_date']}..{r['last_date']}"
                           if r["days"] else r["metric"])

        emit(rows, as_json, text, command="data metrics", empty_msg="No stored metrics.")

    @data.command("dates")
    @_metric_arg
    @json_option
    @click.pass_context
    def data_dates(ctx, metric, as_json) -> None:
        """List stored dates for a metric."""
        _check_metric(metric)
        ds = list_dates(metric, data_dir_of(ctx))
        emit([d.isoformat() for d in ds], as_json, lambda: [click.echo(d.isoformat()) for d in ds],
             command="data dates", type_=metric, empty_msg=f"No stored dates for {metric}.")

    @data.command("show")
    @_metric_arg
    @click.argument("cdate", type=DATE)
    @click.pass_context
    def data_show(ctx, metric, cdate: date) -> None:
        """Print one day's stored payload (always a JSON envelope; data = raw payload)."""
        _check_metric(metric)
        payload = load(metric, cdate, data_dir_of(ctx))
        if payload is None:
            raise click.ClickException(f"No data for {metric}/{cdate}")
        emit(payload, True, command="data show", from_date=cdate, to_date=cdate, type_=metric, count=1)

    @data.command("dump")
    @_metric_arg
    @click.option("--from", "-f", "from_date", type=DATE, default=None, help="Start date, inclusive.")
    @click.option("--to", "-t", "to_date", type=DATE, default=None, help="End date, inclusive.")
    @click.pass_context
    def data_dump(ctx, metric, from_date, to_date) -> None:
        """Dump stored payloads for a metric (always a JSON envelope; data = [{date, data}])."""
        _check_metric(metric)
        base = data_dir_of(ctx)
        rows = []
        for d in list_dates(metric, base):
            if (from_date and d < from_date) or (to_date and d > to_date):
                continue
            payload = load(metric, d, base)
            if payload is not None:
                rows.append({"date": d, "data": payload})
        emit(rows, True, command="data dump", from_date=from_date, to_date=to_date, type_=metric)
