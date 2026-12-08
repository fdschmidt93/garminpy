"""`garminpy analyse` core commands: list, summary, weekly, zones, progress, splits, intervals."""

from __future__ import annotations

import click

from garminpy import stats
from garminpy.activities import Lap, format_duration, format_pace
from garminpy.cli_common import (
    analyse_options, data_dir_of, emit, find_activity_dir, json_option, load_acts,
)
from garminpy.intervals import detect_intervals
from garminpy.store import read_json


def _pace(s: float | None) -> str:
    return "-" if s is None else format_pace(s / 60)


def _n(v, fmt="{:.0f}") -> str:
    return "-" if v is None else fmt.format(v)




def register(analyse: click.Group) -> None:
    @analyse.command("list")
    @analyse_options
    @click.pass_context
    def analyse_list(ctx, from_date, to_date, activity_type, as_json) -> None:
        """List activities with key stats."""
        rows = stats.activity_rows(load_acts(ctx, activity_type, from_date, to_date))

        def text():
            multi = activity_type.lower() == "all" or "," in activity_type or len({r.sport for r in rows}) > 1
            if multi:
                click.echo(f"{'Date':<12} {'Sport':<16} {'Dist':>6} {'Time':>8} {'Pace':>6} {'HR':>4} {'Pwr':>4} {'Name'}")
                click.echo("-" * 86)
                for r in rows:
                    click.echo(
                        f"{r.date.isoformat():<12} {r.activity_type[:16]:<16} {r.distance_km:>5.1f}k "
                        f"{format_duration(r.duration_s):>8} {_pace(r.pace_s_per_km):>6} "
                        f"{_n(r.avg_hr_bpm):>4} {_n(r.avg_power_w):>4} {r.name}"
                    )
            else:
                click.echo(f"{'Date':<12} {'Dist':>6} {'Time':>8} {'Pace':>6} {'HR':>4} {'Cad':>4} {'Pwr':>4} {'Name'}")
                click.echo("-" * 75)
                for r in rows:
                    click.echo(
                        f"{r.date.isoformat():<12} {r.distance_km:>5.1f}k {format_duration(r.duration_s):>8} "
                        f"{_pace(r.pace_s_per_km):>6} {_n(r.avg_hr_bpm):>4} {_n(r.avg_cadence_spm):>4} "
                        f"{_n(r.avg_power_w):>4} {r.name}"
                    )
            click.echo(f"\n{len(rows)} activities, {sum(r.distance_km for r in rows):.1f} km total")

        emit(rows, as_json, text, command="analyse list", from_date=from_date, to_date=to_date,
             type_=activity_type, empty_msg="No activities found.")

    @analyse.command("summary")
    @analyse_options
    @click.pass_context
    def analyse_summary(ctx, from_date, to_date, activity_type, as_json) -> None:
        """Aggregate summary statistics over the selected period."""
        acts = load_acts(ctx, activity_type, from_date, to_date)
        s = stats.summarize(acts)

        def text():
            for k, v in vars(s).items():
                if k.endswith("_s_per_km"):
                    v = _pace(v)
                elif k.endswith("_duration_s"):
                    v = format_duration(v)
                elif hasattr(v, "isoformat"):
                    v = v.isoformat()
                label = k
                for suf, rep in (("_s_per_km", "/km"), ("_duration_s", ""), ("_km", " km"), ("_bpm", ""),
                                 ("_spm", ""), ("_w", ""), ("_m", " m")):
                    if label.endswith(suf):
                        label = label[: -len(suf)] + (" (" + rep.strip() + ")" if rep.strip() else "")
                        break
                click.echo(f"  {label.replace('_', ' ').title():<28} {v}")

        emit(s if s else {}, as_json, text, command="analyse summary", from_date=from_date,
             to_date=to_date, type_=activity_type, count=len(acts), empty_msg="No activities found.")

    @analyse.command("weekly")
    @analyse_options
    @click.pass_context
    def analyse_weekly(ctx, from_date, to_date, activity_type, as_json) -> None:
        """Weekly aggregates: volume, intensity, and consistency."""
        rows = stats.weekly(load_acts(ctx, activity_type, from_date, to_date))

        def text():
            click.echo(f"{'Week':<10} {'Runs':>4} {'Dist':>7} {'Time':>8} {'Pace':>6} {'HR':>5} {'Load':>6}")
            click.echo("-" * 55)
            for r in rows:
                click.echo(
                    f"{r.week:<10} {r.runs:>4} {r.distance_km:>6.1f}k {format_duration(r.duration_s):>8} "
                    f"{_pace(r.avg_pace_s_per_km):>6} {_n(r.avg_hr_bpm):>5} {_n(r.training_load):>6}"
                )

        emit(rows, as_json, text, command="analyse weekly", from_date=from_date, to_date=to_date,
             type_=activity_type, empty_msg="No activities found.")

    @analyse.command("zones")
    @analyse_options
    @click.pass_context
    def analyse_zones(ctx, from_date, to_date, activity_type, as_json) -> None:
        """Aggregate HR zone distribution across activities."""
        acts = load_acts(ctx, activity_type, from_date, to_date)
        rows = stats.zones(acts)

        def text():
            total = sum(r.time_s for r in rows)
            click.echo(f"HR Zone Distribution ({len(acts)} activities, {format_duration(total)} total)\n")
            click.echo(f"{'Zone':<4} {'Label':<12} {'Time':>10} {'%':>6}")
            click.echo("-" * 45)
            for r in rows:
                click.echo(f"Z{r.zone:<3} {r.label:<12} {format_duration(r.time_s):>10} "
                           f"{r.percent:>5.1f}%  {'#' * int(r.percent / 2)}")

        emit(rows, as_json, text, command="analyse zones", from_date=from_date, to_date=to_date,
             type_=activity_type, empty_msg="No HR zone data available.")

    @analyse.command("progress")
    @analyse_options
    @click.option("--window", "-w", type=click.IntRange(min=1), default=5, show_default=True,
                  help="Rolling window: number of consecutive activities.")
    @click.pass_context
    def analyse_progress(ctx, from_date, to_date, activity_type, window, as_json) -> None:
        """Show progression trends with rolling averages."""
        rows = stats.progress(load_acts(ctx, activity_type, from_date, to_date), window)

        def text():
            click.echo(f"Rolling window: {window} activities\n")
            click.echo(f"{'Date':<12} {'Dist':>5} {'Pace':>6} {'~Pace':>6} {'HR':>4} {'~HR':>5} "
                       f"{'Pwr':>4} {'~Pwr':>5} {'Cad':>4} {'~Cad':>5}")
            click.echo("-" * 75)
            for r in rows:
                click.echo(
                    f"{r.date.isoformat():<12} {r.distance_km:>4.1f}k {_pace(r.pace_s_per_km):>6} "
                    f"{_pace(r.rolling_pace_s_per_km):>6} {_n(r.avg_hr_bpm):>4} {_n(r.rolling_hr_bpm, '{:.1f}'):>5} "
                    f"{_n(r.avg_power_w):>4} {_n(r.rolling_power_w):>5} {_n(r.avg_cadence_spm):>4} "
                    f"{_n(r.rolling_cadence_spm, '{:.1f}'):>5}"
                )

        emit(rows, as_json, text, command="analyse progress", from_date=from_date, to_date=to_date,
             type_=activity_type, empty_msg="No activities found.")

    @analyse.command("splits")
    @click.argument("activity_id")
    @json_option
    @click.pass_context
    def analyse_splits(ctx, activity_id, as_json) -> None:
        """Show per-lap splits for one activity (any stored activity type)."""
        act_dir = find_activity_dir(data_dir_of(ctx), activity_id, require="summary.json")
        if act_dir is None:
            raise click.ClickException(f"Activity {activity_id} not found.")
        summary = read_json(act_dir / "summary.json") or {}
        splits = read_json(act_dir / "splits.json")
        if not isinstance(splits, dict):
            raise click.ClickException(f"No splits data for activity {activity_id}.")
        laps = [Lap.from_lap_dto(d) for d in splits.get("lapDTOs", [])]
        rows = stats.split_rows(laps)
        info = {"id": activity_id, "name": summary.get("activityName", ""),
                "date": str(summary.get("startTimeLocal", ""))[:10] or None}

        def text():
            click.echo(f"{info['date']} - {info['name']}\n")
            click.echo(f"{'Lap':>4} {'Dist':>6} {'Pace':>6} {'Time':>7} {'HR':>4} {'Cad':>4} {'Pwr':>4} {'Elev':>5}")
            click.echo("-" * 55)
            for r in rows:
                elev = f"+{r.elevation_gain_m:.0f}m" if r.elevation_gain_m else "-"
                click.echo(f"{r.lap:>4} {r.distance_m:>5.0f}m {_pace(r.pace_s_per_km):>6} "
                           f"{format_duration(r.duration_s):>7} {_n(r.avg_hr_bpm):>4} "
                           f"{_n(r.cadence_spm):>4} {_n(r.power_w):>4} {elev:>5}")

        emit({"activity": info, "laps": rows}, as_json, text, command="analyse splits",
             type_=act_dir.parent.name, count=len(rows))

    @analyse.command("intervals")
    @click.argument("activity_id")
    @click.option("--fast-threshold", type=float, default=4.8, show_default=True,
                  help="Pace (min/km) faster than this is a 'fast' segment. Personal default; tune per athlete.")
    @click.option("--slow-threshold", type=float, default=5.8, show_default=True,
                  help="Pace (min/km) slower than this is 'recovery'. Personal default; tune per athlete.")
    @json_option
    @click.pass_context
    def analyse_intervals(ctx, activity_id, fast_threshold, slow_threshold, as_json) -> None:
        """Detect fast/recovery segments from time-series data (details.json)."""
        base = data_dir_of(ctx)
        act_dir = find_activity_dir(base, activity_id, require="details.json")
        if act_dir is None:
            raise click.ClickException(f"No details.json found for activity {activity_id}.")
        summary = read_json(act_dir / "summary.json") or {}
        info = {"id": activity_id, "name": summary.get("activityName", ""),
                "date": str(summary.get("startTimeLocal", ""))[:10] or None}
        try:
            segs = detect_intervals(activity_id, activity_type=act_dir.parent.name, base=base,
                                    fast_pace_threshold=fast_threshold, slow_pace_threshold=slow_threshold)
        except (FileNotFoundError, KeyError, ValueError) as e:
            raise click.ClickException(f"Cannot read time-series for {activity_id}: {e}") from e

        rows = [{
            "kind": s.kind, "start_s": round(s.start_sec), "end_s": round(s.end_sec),
            "duration_s": round(s.duration_sec), "distance_m": round(s.distance_m),
            "avg_pace_s_per_km": None if s.avg_pace_min_km is None else round(s.avg_pace_min_km * 60, 1),
            "peak_pace_s_per_km": None if s.peak_speed_min_km is None else round(s.peak_speed_min_km * 60, 1),
            "avg_hr_bpm": None if s.avg_hr is None else round(s.avg_hr),
            "max_hr_bpm": None if s.max_hr is None else round(s.max_hr),
            "avg_power_w": None if s.avg_power is None else round(s.avg_power),
        } for s in segs]
        data = {"activity": info, "fast_threshold_min_per_km": fast_threshold,
                "slow_threshold_min_per_km": slow_threshold, "segments": rows} if rows else {}

        def text():
            fast = [r for r in rows if r["kind"] == "fast"]
            click.echo(f"{info['date']} - {info['name']}")
            click.echo(f"Detected {len(fast)} fast segments (threshold: <{fast_threshold} min/km)\n")
            click.echo(f"{'#':<4} {'Type':<10} {'Dur':>6} {'Dist':>6} {'Pace':>6} {'Peak':>6} {'HR':>4} {'Max':>4} {'Pwr':>4}")
            click.echo("-" * 62)
            rep = 0
            for r in rows:
                if r["kind"] == "fast":
                    rep += 1
                    label = f"Rep {rep}"
                else:
                    label = r["kind"].capitalize()
                click.echo(
                    f"{rep if r['kind'] == 'fast' else '':>3} {label:<10} {format_duration(r['duration_s']):>6} "
                    f"{r['distance_m']:>5.0f}m {_pace(r['avg_pace_s_per_km']):>6} {_pace(r['peak_pace_s_per_km']):>6} "
                    f"{_n(r['avg_hr_bpm']):>4} {_n(r['max_hr_bpm']):>4} {_n(r['avg_power_w']):>4}"
                )
            if fast:
                hrs = [r["avg_hr_bpm"] for r in fast if r["avg_hr_bpm"] is not None]
                pws = [r["avg_power_w"] for r in fast if r["avg_power_w"] is not None]
                click.echo("\nFast segment totals:")
                click.echo(f"  {len(fast)} reps, {format_duration(sum(r['duration_s'] for r in fast))} total, "
                           f"{sum(r['distance_m'] for r in fast):.0f}m")
                click.echo(f"  Avg HR: {_n(sum(hrs) / len(hrs) if hrs else None)}, "
                           f"Avg Power: {_n(sum(pws) / len(pws) if pws else None)}W")

        emit(data, as_json, text, command="analyse intervals", type_=act_dir.parent.name, count=len(rows),
             empty_msg="No intervals detected. Try adjusting --fast-threshold or --slow-threshold.")
