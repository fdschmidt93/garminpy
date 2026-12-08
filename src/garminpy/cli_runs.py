"""`analyse run|compare|trend` commands (registered onto the existing analyse group)."""

from __future__ import annotations

import json
import re
from dataclasses import asdict
from datetime import date as _date

import click

from garminpy.cli_common import emit

from garminpy.activities import format_duration, load_activities
from garminpy.compare import SteadyMetrics, run_report, steady_metrics, trend as compare_trend
from garminpy.timeseries import load_samples

DEFAULT_BAND = (320.0, 385.0)
DEFAULT_KM = (1.5, 8.3)
DEFAULT_REF = 350.0


# ── parsing / formatting ────────────────────────────────────────────────

def parse_pace(text: str) -> float:
    m = re.fullmatch(r"\s*(\d{1,2}):([0-5]\d)\s*", text or "")
    if not m:
        raise click.BadParameter(f"invalid pace {text!r}; expected m:ss (e.g. 5:50)")
    return int(m.group(1)) * 60 + int(m.group(2))


def parse_band(text: str) -> tuple[float, float]:
    parts = (text or "").split("-")
    if len(parts) != 2:
        raise click.BadParameter(f"invalid pace band {text!r}; expected m:ss-m:ss (e.g. 5:20-6:00)")
    lo, hi = parse_pace(parts[0]), parse_pace(parts[1])
    if lo >= hi:
        raise click.BadParameter(f"pace band {text!r}: first pace must be faster (smaller) than second")
    return (lo, hi)


def parse_km(text: str) -> tuple[float, float]:
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)\s*", text or "")
    if not m:
        raise click.BadParameter(f"invalid km window {text!r}; expected a-b (e.g. 1.5-8.3)")
    a, b = float(m.group(1)), float(m.group(2))
    if a >= b:
        raise click.BadParameter(f"km window {text!r}: start must be less than end")
    return (a, b)


def _cb(fn):
    return lambda ctx, param, value: None if value is None else fn(value)


def fp(sec: float | None) -> str:
    """Seconds/km -> m:ss."""
    if sec is None:
        return "-"
    total = int(round(sec))
    return f"{total // 60}:{total % 60:02d}"


def fn(v, nd=1) -> str:
    return "-" if v is None else f"{v:.{nd}f}"


def _table(headers: list[str], rows: list[list[str]]) -> str:
    widths = [max(len(h), *(len(r[i]) for r in rows)) if rows else len(h) for i, h in enumerate(headers)]
    lines = ["  ".join(h.rjust(w) for h, w in zip(headers, widths))]
    lines.append("  ".join("-" * w for w in widths))
    lines += ["  ".join(c.rjust(w) for c, w in zip(r, widths)) for r in rows]
    return "\n".join(lines)


def _d(v):
    return v.date() if v is not None and hasattr(v, "date") else v


def _opts(fns):
    def deco(f):
        for o in reversed(fns):
            f = o(f)
        return f
    return deco


_range_opts = _opts([
    click.option("--from", "-f", "from_date", type=click.DateTime(formats=["%Y-%m-%d"]), default=None),
    click.option("--to", "-t", "to_date", type=click.DateTime(formats=["%Y-%m-%d"]), default=None),
    click.option("--type", "-T", "activity_type", default="running", show_default=True),
])
_match_opts = _opts([
    click.option("--band", callback=_cb(parse_band), default=None,
                 help="GAP pace band, e.g. 5:20-6:25 (default 5:20-6:25)."),
    click.option("--km", "km", callback=_cb(parse_km), default=None,
                 help="Distance window in km, e.g. 1.5-8.3 (default)."),
    click.option("--ref-pace", callback=_cb(parse_pace), default=None,
                 help="Reference pace for HR normalisation, m:ss (default 5:50)."),
])
_json_opt = click.option("--json", "as_json", is_flag=True, help="Output JSON only.")


def _kw(band, km, ref_pace) -> dict:
    return dict(pace_band_s_per_km=band or DEFAULT_BAND, km_window=km or DEFAULT_KM,
                ref_pace_s_per_km=ref_pace or DEFAULT_REF)


def _emit(obj, command: str, *, from_date=None, to_date=None, type_=None) -> None:
    emit(obj, True, command=command, from_date=from_date, to_date=to_date, type_=type_)


def _metrics_row(m: SteadyMetrics, label: str) -> list[str]:
    return [label, m.date, fp(m.pace_s_per_km), fn(m.hr_bpm), fn(m.hr_at_ref_bpm),
            fn(m.m_per_beat, 3), fn(m.w_per_bpm, 2), fn(m.cadence_spm, 0), fn(m.gct_ms, 0),
            fn(m.stride_cm, 1), fn(m.drift_bpm), fn(m.decoupling_pct)]


_M_HEADERS = ["id", "date", "gap", "hr", "hr@ref", "m/beat", "W/bpm", "cad", "gct", "stride",
              "drift", "decpl%"]


def register(analyse: click.Group) -> None:
    @analyse.command("run")
    @click.argument("activity_id", default="latest")
    @click.option("--every", type=click.FloatRange(min=50), default=1000, show_default=True,
                  help="Split length in metres.")
    @click.option("--type", "-T", "activity_type", default="running", show_default=True)
    @_match_opts
    @_json_opt
    @click.pass_context
    def run_cmd(ctx, activity_id, every, activity_type, band, km, ref_pace, as_json):
        """Full report for one run (ACTIVITY_ID or 'latest'): splits, stops, artefacts, steady metrics."""
        base = ctx.obj["data_dir"]
        if activity_id == "latest":
            acts = load_activities(activity_type, base)
            if not acts:
                raise click.ClickException(f"no {activity_type} activities stored")
            activity_id = acts[-1].id
        try:
            rep = run_report(activity_id, activity_type, base, every_m=every, **_kw(band, km, ref_pace))
        except FileNotFoundError as e:
            raise click.ClickException(str(e))
        if as_json:
            _emit(asdict(rep), "analyse run", type_=activity_type)
            return
        click.echo(f"{rep.name or 'Run'}  [{rep.activity_id}]  {rep.date}")
        click.echo(f"{rep.distance_km:.2f} km in {format_duration(rep.duration_s)}"
                   f"  avg HR {fn(rep.avg_hr_bpm, 0)}  max HR {fn(rep.max_hr_bpm, 0)}"
                   f"  load {fn(rep.training_load, 0)}")
        click.echo(f"avg HR time-weighted excl. artefacts: {fn(rep.avg_hr_excluding_artifacts_bpm)}")
        click.echo(f"HR at minute: " + "  ".join(f"{k}:{fn(v, 0)}" for k, v in rep.hr_at_minutes.items()))
        click.echo("")
        rows = [[str(s.index + 1), f"{s.start_m / 1000:.2f}", fp(s.gap_pace_s_per_km), fp(s.pace_s_per_km),
                 fn(s.hr_bpm, 0), fn(s.hr_max_bpm, 0), fn(s.power_w, 0), fn(s.cadence_spm, 0),
                 fn(s.gct_ms, 0), fn(s.stride_cm, 1), fn(s.elevation_delta_m, 0)] for s in rep.splits]
        click.echo(_table(["#", "km", "gap", "pace", "hr", "hrmax", "W", "cad", "gct", "stride", "dElev"], rows))
        click.echo("")
        if rep.stops:
            click.echo("Stops: " + ", ".join(f"{format_duration(s.t_start_s)} ({s.duration_s:.0f}s)" for s in rep.stops))
        if rep.artifacts:
            click.echo("HR artefacts:")
            for a in rep.artifacts:
                click.echo(f"  {a.kind} {format_duration(a.t_start_s)}-{format_duration(a.t_end_s)}: {a.detail}")
        else:
            click.echo("HR artefacts: none")
        if rep.steady:
            st = rep.steady
            click.echo(f"\nSteady (band {fp(_kw(band, km, ref_pace)['pace_band_s_per_km'][0])}-"
                       f"{fp(_kw(band, km, ref_pace)['pace_band_s_per_km'][1])}, km {_kw(band, km, ref_pace)['km_window']}):")
            click.echo(_table(_M_HEADERS, [_metrics_row(st, st.activity_id)]))
        else:
            click.echo("\nSteady: not enough samples in the selection")
        click.echo(f"Decoupling (km 1.5 -> end): {fn(rep.decoupling_pct)}%")

    @analyse.command("compare")
    @click.argument("activity_id")
    @click.option("--against", multiple=True, help="Reference activity id (repeatable).")
    @_range_opts
    @_match_opts
    @_json_opt
    @click.pass_context
    def compare_cmd(ctx, activity_id, against, from_date, to_date, activity_type, band, km, ref_pace, as_json):
        """Compare ACTIVITY_ID against reference runs at matched pace / distance window."""
        base = ctx.obj["data_dir"]
        kw = _kw(band, km, ref_pace)
        acts = load_activities(activity_type, base)
        by_id = {a.id: a for a in acts}
        if activity_id not in by_id:
            raise click.ClickException(f"activity {activity_id} not found in store")
        target = by_id[activity_id]
        if against:
            refs = []
            for r in against:
                if r not in by_id:
                    raise click.ClickException(f"reference activity {r} not found in store")
                refs.append(by_id[r])
        else:
            fd, td = _d(from_date), _d(to_date)
            refs = [a for a in acts if a.id != activity_id
                    and (fd is None or a.date >= fd) and (td is None or a.date <= td)]
            if fd is None and td is None:
                refs = [a for a in refs if a.start_time < target.start_time][-10:]
        pairs = [(target.id, target.date.isoformat())] + [(a.id, a.date.isoformat()) for a in refs]
        res = {m.activity_id: m for m in compare_trend(pairs, activity_type=activity_type, base=base, **kw)}
        tm = res.get(target.id)
        if tm is None:
            raise click.ClickException("target has no steady samples in the given band/km window "
                                       "(or missing details.json)")
        ref_ms = [res[a.id] for a in refs if a.id in res]
        fields = ["pace_s_per_km", "hr_bpm", "hr_at_ref_bpm", "m_per_beat", "w_per_bpm", "cadence_spm",
                  "gct_ms", "stride_cm", "drift_bpm", "decoupling_pct"]
        delta = {}
        for f in fields:
            vals = [getattr(m, f) for m in ref_ms if getattr(m, f) is not None]
            tv = getattr(tm, f)
            delta[f] = (tv - sum(vals) / len(vals)) if vals and tv is not None else None
        if as_json:
            _emit({"band_s_per_km": list(kw["pace_band_s_per_km"]), "km_window": list(kw["km_window"]),
                   "ref_pace_s_per_km": kw["ref_pace_s_per_km"],
                   "target": asdict(tm), "references": [asdict(m) for m in ref_ms],
                   "target_minus_reference_mean": delta},
                  "analyse compare", from_date=_d(from_date), to_date=_d(to_date), type_=activity_type)
            return
        click.echo(f"Band {fp(kw['pace_band_s_per_km'][0])}-{fp(kw['pace_band_s_per_km'][1])}, "
                   f"km {kw['km_window'][0]}-{kw['km_window'][1]}, ref pace {fp(kw['ref_pace_s_per_km'])}")
        rows = [_metrics_row(tm, "TARGET")] + [_metrics_row(m, m.activity_id) for m in ref_ms]
        if ref_ms:
            dr = ["delta", "vs mean", fn(delta["pace_s_per_km"], 0) + "s", fn(delta["hr_bpm"]),
                  fn(delta["hr_at_ref_bpm"]), fn(delta["m_per_beat"], 3), fn(delta["w_per_bpm"], 2),
                  fn(delta["cadence_spm"], 0), fn(delta["gct_ms"], 0), fn(delta["stride_cm"], 1),
                  fn(delta["drift_bpm"]), fn(delta["decoupling_pct"])]
            rows.append(dr)
        click.echo(_table(_M_HEADERS, rows))

    @analyse.command("trend")
    @_range_opts
    @click.option("--since", type=click.DateTime(formats=["%Y-%m-%d"]), default=None,
                  help="Add days_since relative to this date.")
    @click.option("--min-km", type=float, default=5.0, show_default=True, help="Skip runs shorter than this.")
    @_match_opts
    @_json_opt
    @click.pass_context
    def trend_cmd(ctx, from_date, to_date, activity_type, since, min_km, band, km, ref_pace, as_json):
        """Per-run normalised-HR timeline at matched pace."""
        base = ctx.obj["data_dir"]
        kw = _kw(band, km, ref_pace)
        acts = [a for a in load_activities(activity_type, base, _d(from_date), _d(to_date))
                if a.distance_km >= min_km]
        ms = compare_trend([(a.id, a.date.isoformat()) for a in acts],
                           activity_type=activity_type, base=base, **kw)
        since_d = _d(since)
        rows = []
        for m in ms:
            d = asdict(m)
            if since_d is not None:
                d["days_since"] = (_date.fromisoformat(m.date) - since_d).days
            rows.append(d)
        if as_json:
            _emit(rows, "analyse trend", from_date=_d(from_date), to_date=_d(to_date), type_=activity_type)
            return
        headers = (["days"] if since_d else []) + _M_HEADERS
        trs = [([str(r["days_since"])] if since_d else []) + _metrics_row(m, m.activity_id)
               for r, m in zip(rows, ms)]
        click.echo(_table(headers, trs))
