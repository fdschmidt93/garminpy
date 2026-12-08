"""`garminpy analyse` model commands: tendon, load, efficiency, durability, critical-speed, recovery.

Rolling-window models (tendon, load) receive the FULL unfiltered activity
history plus ``from_date``/``to_date`` kwargs; the library filters its output.
"""

from __future__ import annotations

import click

from garminpy.activities import format_duration, format_pace
from garminpy.cli_common import (
    analyse_options, data_dir_of, emit, from_to_options, json_option, load_acts,
)
from garminpy.criticalspeed import critical_speed, cs_trend
from garminpy.durability import DECOUPLE_GOOD, durability_runs
from garminpy.efficiency import RUN_TYPES, by_period, efficiency_runs, efficiency_summary
from garminpy.load import (
    computed_load_series, detect_load_spikes, garmin_load_series, weekly_load,
)
from garminpy.recovery import recovery_series
from garminpy.windows import ACWR_DANGER, ACWR_HIGH
from garminpy.tendon import (
    detect_spikes, run_tendon_load, tendon_series, weekly_rollup,
)


def _pace(s):
    return "-" if s is None else format_pace(s / 60)


def _f(v, fmt="{:.2f}"):
    return "-" if v is None else fmt.format(v)


def register(analyse: click.Group) -> None:
    @analyse.command("tendon")
    @analyse_options
    @click.option("--runs", "show_runs", is_flag=True, help="Include per-run mechanical-load breakdown.")
    @click.option("--daily", "show_daily", is_flag=True, help="Include the full daily acute/chronic series (JSON only).")
    @click.pass_context
    def analyse_tendon(ctx, from_date, to_date, activity_type, show_runs, show_daily, as_json) -> None:
        """Estimate tendon mechanical load and flag acute:chronic ramp spikes.

        Per-run load = distance x intensity x descent x cadence; tracked as a
        7-day acute vs 28-day chronic ratio. Rolling windows use the full history
        even when --from is given; only output is filtered.
        """
        full = load_acts(ctx, activity_type)
        in_range = [a for a in full if (not from_date or a.date >= from_date) and (not to_date or a.date <= to_date)]
        series = tendon_series(full, from_date=from_date, to_date=to_date)
        events = detect_spikes(full, series, from_date=from_date, to_date=to_date)
        weekly = weekly_rollup(series, from_date=from_date, to_date=to_date)
        per_run = []
        for a in in_range:
            r = dict(run_tendon_load(a))
            pace = r.pop("pace", None)
            r["pace_s_per_km"] = None if pace is None else round(pace * 60, 1)
            per_run.append(r)
        peak = max(series, key=lambda d: d.acute, default=None)

        data = {}
        if series or per_run:
            data = {
                "model": "mech_load = distance_km * intensity * descent * cadence; acute=7d, chronic=28d/wk",
                "peak_acute_load": None if not peak else {"date": peak.date, "value": round(peak.acute, 1)},
                "weekly": weekly,
                "events": events,
            }
            if show_runs:
                data["runs"] = per_run
            if show_daily:
                data["daily"] = series

        def text():
            if show_runs:
                click.echo(f"{'Date':<12} {'Dist':>6} {'Pace':>6} {'Desc/km':>7} {'xint':>5} {'xdesc':>6} {'xcad':>5} {'Load':>6}")
                click.echo("-" * 64)
                for r in per_run:
                    click.echo(f"{r['date'].isoformat():<12} {r['distance_km']:>5.1f}k {_pace(r['pace_s_per_km']):>6} "
                               f"{r['descent_per_km']:>6.1f}m {r['intensity_mult']:>5.2f} {r['descent_mult']:>6.2f} "
                               f"{r['cadence_mult']:>5.2f} {r['mech_load']:>6.1f}")
                click.echo()
            click.echo("Tendon load: distance x intensity x descent x cadence;  acute=7d sum, chronic=28d avg/wk\n")
            click.echo(f"{'Week':<10} {'Runs':>4} {'Load':>7} {'Acute7d':>8} {'Chronic':>8} {'ACWR':>6}  Flag")
            click.echo("-" * 60)
            for r in weekly:
                acwr = r.acwr
                if acwr is None:
                    flag = "(base)" if r.low_base else "(warmup)"
                elif not r.ratio_reliable:
                    flag = "(unreliable)"
                elif r.low_base:
                    flag = "low base"
                elif acwr >= ACWR_DANGER:
                    flag = "DANGER"
                elif acwr >= ACWR_HIGH:
                    flag = "high"
                else:
                    flag = ""
                click.echo(f"{r.week:<10} {r.runs:>4} {r.mech_load:>7.1f} {r.acute:>8.1f} "
                           f"{_f(r.chronic, '{:.1f}'):>8} {_f(acwr):>6}  {flag}")
            if peak:
                click.echo(f"\nPeak acute (7d) load: {peak.acute:.1f} on {peak.date.isoformat()}")
            if events:
                click.echo(f"\nSpike events ({len(events)}):")
                for e in events:
                    tag = "LONG-RUN JUMP" if e.kind == "long_run_jump" else "ACWR DANGER"
                    click.echo(f"  {e.date.isoformat()}  [{tag}]  {e.detail}")
            else:
                click.echo("\nNo spike events detected.")

        emit(data, as_json, text, command="analyse tendon", from_date=from_date, to_date=to_date,
             type_=activity_type, count=len(in_range), empty_msg="No activities found.")

    @analyse.command("load")
    @analyse_options
    @click.pass_context
    def analyse_load(ctx, from_date, to_date, activity_type, as_json) -> None:
        """Cardiovascular acute:chronic workload ratio (ACWR).

        Garmin's daily ACWR (training_status) plus a local 7d:28d cross-check
        from per-activity training load (full history used for the windows).
        """
        full = load_acts(ctx, activity_type)
        garmin = garmin_load_series(data_dir_of(ctx), from_date, to_date)
        computed = computed_load_series(full, from_date=from_date, to_date=to_date)
        weekly = weekly_load(garmin, computed, from_date=from_date, to_date=to_date)
        events = detect_load_spikes(garmin, from_date=from_date, to_date=to_date)
        latest = garmin[-1] if garmin else None
        peak = max((g for g in garmin if g.acwr is not None), key=lambda g: g.acwr, default=None)

        data = {}
        if garmin or weekly:
            data = {
                "source": "Garmin training_status (authoritative ACWR) + local activityTrainingLoad 7d:28d cross-check",
                "garmin_days": len(garmin),
                "latest": None if not latest else {
                    "date": latest.date, "acute": latest.acute, "chronic": latest.chronic, "acwr": latest.acwr,
                    "status": latest.status, "optimal_chronic_min": latest.chronic_min,
                    "optimal_chronic_max": latest.chronic_max,
                    **{k: getattr(latest, k) for k in ("age_days", "stale", "ratio_reliable") if hasattr(latest, k)},
                },
                "peak_acwr": None if not peak else {"date": peak.date, "acwr": peak.acwr, "status": peak.status},
                "weekly": weekly,
                "events": events,
            }

        def text():
            if not garmin:
                click.echo("No Garmin training_status data in range; computed ACWR only.\n", err=True)
            click.echo("acwr = Garmin daily acute:chronic (authoritative);  my = local 7d:28d from training load\n")
            click.echo(f"{'Week':<10} {'Runs':>4} {'WkLoad':>7} {'Acute':>6} {'Chron':>6} {'ACWR':>6} {'Status':<10} {'my':>5}")
            click.echo("-" * 64)
            for r in weekly:
                click.echo(f"{r.week:<10} {r.sessions:>4} {r.wk_load:>7.0f} "
                           f"{_f(r.acute, '{:.0f}'):>6} {_f(r.chronic, '{:.0f}'):>6} {_f(r.acwr):>6} "
                           f"{(r.status or '-'):<10} {_f(r.my_acwr):>5}")
            if latest and latest.acwr is not None:
                band = (f"{latest.chronic_min:.0f}-{latest.chronic_max:.0f}"
                        if latest.chronic_min is not None and latest.chronic_max is not None else "-")
                click.echo(f"\nLatest ({latest.date.isoformat()}): ACWR {latest.acwr:.2f} [{latest.status}], "
                           f"chronic {_f(latest.chronic, '{:.0f}')} vs productive band {band}")
            if peak:
                click.echo(f"Peak ACWR: {peak.acwr:.2f} on {peak.date.isoformat()} [{peak.status}]")
            if events:
                click.echo(f"\nLoad events ({len(events)}):")
                for e in events:
                    tag = "ACWR HIGH" if e.kind == "acwr_high" else "DETRAINING"
                    click.echo(f"  {e.date.isoformat()}  [{tag}]  {e.detail}")
            else:
                click.echo("\nNo load events detected.")

        emit(data, as_json, text, command="analyse load", from_date=from_date, to_date=to_date,
             type_=activity_type, empty_msg="No load data found.")

    @analyse.command("efficiency")
    @analyse_options
    @click.option("--by", type=click.Choice(["month", "week"]), default="month", show_default=True,
                  help="Aggregation period.")
    @click.option("--runs", "show_runs", is_flag=True, help="Include per-run EF table.")
    @click.pass_context
    def analyse_efficiency(ctx, from_date, to_date, activity_type, by, show_runs, as_json) -> None:
        """Efficiency Factor (speed per heartbeat) by run-type and the easy-vs-long durability gap."""
        runs = efficiency_runs(load_acts(ctx, activity_type, from_date, to_date))
        periods = by_period(runs, by) if runs else []
        summ = efficiency_summary(runs, by) if runs else {}
        run_rows = [{"date": r.date, "type": r.type, "distance_km": r.distance_km, "avg_hr_bpm": r.avg_hr,
                     "pace_s_per_km": None if r.pace_min_km is None else round(r.pace_min_km * 60, 1),
                     "ef": r.ef, "power_ef": r.power_ef, "ef_source": r.ef_source} for r in runs]
        data = {}
        if runs:
            data = {"scale": "grade-adjusted m/s per bpm x1000", "summary": summ, "periods": periods}
            if show_runs:
                data["runs"] = run_rows

        def text():
            if show_runs:
                click.echo(f"{'Date':<12} {'Type':<10} {'Dist':>6} {'Pace':>6} {'HR':>4} {'EF':>6} {'pwr:HR':>6}")
                click.echo("-" * 58)
                for r in run_rows:
                    click.echo(f"{r['date'].isoformat():<12} {r['type']:<10} {r['distance_km']:>5.1f}k "
                               f"{_pace(r['pace_s_per_km']):>6} {_f(r['avg_hr_bpm'], '{:.0f}'):>4} {r['ef']:>6.2f} "
                               f"{_f(r['power_ef'], '{}'):>6}")
                click.echo()
            click.echo(f"Efficiency Factor by {by} (grade-adj m/s per bpm x1000; cell = EF(n))\n")
            header = f"{'Period':<9}" + "".join(f"{t:>13}" for t in RUN_TYPES) + f"{'all':>7}{'dur-gap':>8}"
            click.echo(header)
            click.echo("-" * len(header))
            for p in periods:
                cells = [f"{p[t]['ef']:.2f}({p[t]['n']})" if p.get(t) else "." for t in RUN_TYPES]
                gap = f"{p['durability_gap']:+.2f}" if p.get("durability_gap") is not None else "."
                click.echo(f"{p['period']:<9}" + "".join(f"{c:>13}" for c in cells) + f"{p['all_ef']:>7.2f}{gap:>8}")
            if summ.get("peak_easy_ef") and summ.get("latest_easy_ef"):
                click.echo(f"\nEasy-run EF:  peak {summ['peak_easy_ef']['ef']} ({summ['peak_easy_ef']['period']})  "
                           f"-  latest {summ['latest_easy_ef']['ef']} ({summ['latest_easy_ef']['period']})  "
                           f"-  off-peak {summ['off_peak']:+}")
            if summ.get("durability_gap") is not None:
                click.echo(f"Durability gap (easy EF - long EF): {summ['durability_gap']:+.2f}  "
                           f"[easy {summ['easy_ef']} vs long {summ['long_ef']}]; smaller = endurance has caught up")

        emit(data, as_json, text, command="analyse efficiency", from_date=from_date, to_date=to_date,
             type_=activity_type, count=len(runs), empty_msg="No runs with usable HR + speed data.")

    @analyse.command("durability")
    @analyse_options
    @click.option("--all-types", is_flag=True,
                  help="Include non-steady runs (decoupling is only interpretable for steady efforts).")
    @click.pass_context
    def analyse_durability(ctx, from_date, to_date, activity_type, all_types, as_json) -> None:
        """Aerobic decoupling / cardiac drift per run (needs details.json; steady runs >= 25 min by default)."""
        acts = load_acts(ctx, activity_type, from_date, to_date)
        runs = durability_runs(acts, base=data_dir_of(ctx), steady_only=not all_types, include_invalid=all_types)
        rows = [{"date": r.date, "id": r.id, "type": r.type, "distance_km": r.distance_km,
                 "duration_s": round(r.duration_min * 60), "decouple_pace_pct": r.decouple_pace,
                 "decouple_power_pct": r.decouple_power, "ef_early": r.ef_early, "ef_late": r.ef_late,
                 "ef_decline_pct": r.ef_decline_pct, "decouple_valid": r.decouple_valid,
                 "reason": r.reason, "used_s": r.used_s, "gap_cv": r.gap_cv} for r in runs]
        data = {"good_threshold_pct": DECOUPLE_GOOD, "runs": rows} if rows else {}

        def text():
            click.echo("Aerobic decoupling (HR drift vs pace/power; <5% = well-coupled)\n")
            click.echo(f"{'Date':<12} {'Type':<6} {'Dist':>6} {'Dur':>5} {'pace-dec':>9} {'pwr-dec':>8} {'EF e->l':>13} {'decline':>8}")
            click.echo("-" * 72)
            for r in rows:
                dp = r["decouple_pace_pct"]
                mark = " " if dp is None or dp < DECOUPLE_GOOD else "!"
                efel = f"{r['ef_early']}->{r['ef_late']}" if r["ef_early"] and r["ef_late"] else "-"
                click.echo(f"{r['date'].isoformat():<12} {r['type']:<6} {r['distance_km']:>5.1f}k "
                           f"{r['duration_s'] / 60:>4.0f}m {_f(dp, '{:+.1f}%'):>8}{mark} "
                           f"{_f(r['decouple_power_pct'], '{:+.1f}%'):>8} {efel:>13} "
                           f"{_f(r['ef_decline_pct'], '{:+.1f}%'):>8}")
            paced = [r["decouple_pace_pct"] for r in rows if r["decouple_pace_pct"] is not None]
            if paced:
                click.echo(f"\nMean pace-decoupling: {sum(paced) / len(paced):+.1f}%  "
                           f"(latest {paced[-1]:+.1f}%); lower over time at a given intensity = improving durability")

        emit(data, as_json, text, command="analyse durability", from_date=from_date, to_date=to_date,
             type_=activity_type, count=len(rows), empty_msg="No steady runs with time-series (details.json) in range.")

    @analyse.command("critical-speed")
    @analyse_options
    @click.option("--by", type=click.Choice(["month", "week"]), default="month", show_default=True,
                  help="Trend aggregation period.")
    @click.pass_context
    def analyse_critical_speed(ctx, from_date, to_date, activity_type, by, as_json) -> None:
        """Critical Speed (CS) + D' from field best-efforts: a lab-free threshold anchor."""
        acts = load_acts(ctx, activity_type, from_date, to_date)
        overall = critical_speed(acts) if acts else None
        trend = cs_trend(acts, by) if overall else []

        def row(r):
            return {"period": r.label, "valid": r.valid, "reasons": r.reasons,
                    "cs_m_s": r.cs_m_s, "cs_pace_s_per_km": r.cs_pace_s_per_km, "d_prime_m": r.d_prime,
                    "n_points": r.n_points, "r2": r.r2, "max_residual_m": r.max_residual_m,
                    "efforts_s": r.efforts, "dropped_efforts_s": r.dropped_efforts,
                    "window_from": r.window_from, "window_to": r.window_to,
                    "heuristic_marathon_time_s": r.heuristic_marathon_time_s,
                    "heuristic_marathon_pace_s_per_km": r.heuristic_marathon_pace_s_per_km}

        data = {"overall": row(overall), "trend": [row(r) for r in trend]} if overall else {}

        def text():
            eff = "/".join(f"{d}m:{t}s" for d, t in overall.efforts.items()) or "-"
            status = "valid" if overall.valid else "NOT valid: " + "; ".join(overall.reasons)
            click.echo(f"Critical Speed (best efforts over range): {_pace(overall.cs_pace_s_per_km)}/km "
                       f"({_f(overall.cs_m_s, '{:.2f}')} m/s)  -  D' {_f(overall.d_prime, '{:.0f}')} m  -  "
                       f"{overall.n_points} points  -  r2 {_f(overall.r2, '{:.3f}')}  [{status}]")
            click.echo(f"  efforts used: {eff}")
            if overall.dropped_efforts:
                click.echo("  dropped (outside 2-30 min): "
                           + "/".join(f"{d}m:{t}s" for d, t in overall.dropped_efforts.items()))
            if overall.valid and overall.heuristic_marathon_pace_s_per_km:
                lo, hi = overall.heuristic_marathon_pace_s_per_km
                click.echo(f"  heuristic marathon pace ~ {_pace(lo)}-{_pace(hi)}/km (CS + ~24-30 s); "
                           f"model marathon time {format_duration(overall.heuristic_marathon_time_s)} (optimistic)")
            click.echo(f"\n{'Period':<10} {'CS pace':>8} {'CS m/s':>7} {'D′ m':>6} {'pts':>4} {'r2':>6}")
            click.echo("-" * 46)
            for r in trend:
                click.echo(f"{r.label:<10} {_pace(r.cs_pace_s_per_km):>8} {_f(r.cs_m_s, '{:.2f}'):>7} "
                           f"{_f(r.d_prime, '{:.0f}'):>6} {r.n_points:>4} {_f(r.r2, '{:.3f}'):>6}")
            click.echo("\nCaveat: CS reads LOW if the window's efforts weren't near-maximal "
                       "(best splits inside training runs usually aren't).")

        emit(data, as_json, text, command="analyse critical-speed", from_date=from_date, to_date=to_date,
             type_=activity_type, count=len(trend),
             empty_msg="Not enough fastest-split efforts to fit CS (need >=2 distinct distances).")

    @analyse.command("recovery")
    @from_to_options
    @click.option("--days", "-n", type=click.IntRange(min=0), default=30, show_default=True,
                  help="Show only the last N days of the selected range (0 = all).")
    @json_option
    @click.pass_context
    def analyse_recovery(ctx, from_date, to_date, days, as_json) -> None:
        """HRV baseline/trend + resting-HR trend (autonomic readiness). Not activity-type specific."""
        series = recovery_series(data_dir_of(ctx), from_date, to_date)
        shown = series[-days:] if days else series

        def text():
            click.echo(f"Recovery: HRV (overnight rMSSD) + resting HR  (last {len(shown)} days)\n")
            click.echo(f"{'Date':<12} {'HRV':>4} {'base7':>6} {'CV%':>5} {'status':<10} {'RHR':>4} {'base7':>6}  Flag")
            click.echo("-" * 64)
            for d in shown:
                click.echo(f"{d.date.isoformat():<12} {_f(d.hrv_night, '{:.0f}'):>4} {_f(d.hrv_baseline7, '{:.1f}'):>6} "
                           f"{_f(d.hrv_cv, '{:.1f}'):>5} {(d.hrv_status or '-'):<10} {_f(d.rhr, '{:.0f}'):>4} "
                           f"{_f(d.rhr_baseline7, '{:.1f}'):>6}  {d.flag}")
            latest = shown[-1]
            click.echo(f"\nLatest: HRV {latest.hrv_night} (7d base {_f(latest.hrv_baseline7, '{:.1f}')}, {latest.hrv_status}), "
                       f"RHR {latest.rhr} (7d base {_f(latest.rhr_baseline7, '{:.1f}')})")
            flagged = [d for d in shown if d.flag]
            if flagged:
                click.echo(f"{len(flagged)} flagged day(s) in window; a confirmatory fatigue signal, not a verdict.")

        emit(shown, as_json, text, command="analyse recovery", from_date=from_date, to_date=to_date,
             empty_msg="No HRV/RHR data found.")
