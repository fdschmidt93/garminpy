"""`garminpy plan` commands."""

from __future__ import annotations

from datetime import date

import click

from garminpy.cli_common import DATE, data_dir_of, emit, json_option, load_acts
from garminpy.planner import ACWR_CEILING, RESEARCH, derive_state, generate_plan


def register(root: click.Group) -> None:
    @root.group()
    def plan() -> None:
        """Design and inspect research-grounded, ACWR-constrained training plans."""

    @plan.command("generate")
    @click.option("--race-date", "-r", type=DATE, required=True, help="Goal race date (YYYY-MM-DD, must be in the future).")
    @click.option("--goal-time", "-g", required=True, help="Target finish time H:MM[:SS], e.g. 3:30.")
    @click.option("--peak-long-run", "-l", type=float, default=None,
                  help="Cap the single long run at this distance (km). Default: planner-derived.")
    @click.option("--peak-km", "-k", type=float, default=None,
                  help="Override the weekly-volume ceiling (km). Default: derived from ramp.")
    @click.option("--mode", type=click.Choice(["plan", "guardrails"]), default="plan", show_default=True,
                  help="plan = week-by-week targets; guardrails = per-week upper bounds only.")
    @click.option("--type", "-T", "activity_type", default="running", show_default=True)
    @json_option
    @click.pass_context
    def plan_generate(ctx, race_date: date, goal_time, peak_long_run, peak_km, mode, activity_type, as_json) -> None:
        """Generate a periodized plan that holds both ACWRs in the safe band."""
        today = date.today()
        if race_date <= today:
            raise click.UsageError(f"--race-date {race_date} is not in the future (today is {today}).")
        acts = load_acts(ctx, activity_type)
        if not acts:
            emit({}, as_json, command="plan generate", to_date=race_date, type_=activity_type,
                 empty_msg="No activities found; fetch some first.")
            return
        state = derive_state(acts, data_dir_of(ctx), today=today)
        try:
            result = generate_plan(state, race_date, today, goal_time,
                                   peak_long_run=peak_long_run, peak_km=peak_km, mode=mode)
        except ValueError as e:
            raise click.UsageError(str(e)) from e
        weeks = result.get("plan") or []
        bounds = result.get("guardrails") or []

        def text():
            c = result["current"]
            click.echo(f"Plan to {result['race_date']}  ({result['weeks']} weeks, start {result['plan_start']}, mode {result['mode']})")
            click.echo(f"Goal {result['goal_time']}  -  MP {result['marathon_pace_fmt']}/km  -  easy {result['easy_pace_fmt']}/km")
            click.echo(f"Now: {c['weekly_km']}km/wk, longest {c['longest_km']}km (30d {c.get('longest_30d_km')}), "
                       f"chronic {c.get('chronic_km')}km, ACWR {c['latest_acwr']} ({c.get('acwr_source')})")
            click.echo(f"Peak: {result['peak_week_km']}km/wk, long run {result['peak_long_run_km']}km  -  "
                       f"max projected ACWR {result['max_projected_acwr']} (ceiling {ACWR_CEILING})\n")
            if weeks:
                click.echo(f"{'Wk':>3} {'Start':<11} {'Phase':<6} {'Km':>5} {'Long':>5} {'%':>3} {'ACWR':>5}  Quality / notes")
                click.echo("-" * 100)
                for w in weeks:
                    flag = "!" if w.clamped else ("d" if w.deload else " ")
                    note = f"  [{w.notes}]" if w.notes else ""
                    click.echo(f"{w.index:>3} {w.start.isoformat():<11} {w.phase:<6} {w.target_km:>5.1f} "
                               f"{w.long_run_km:>5.1f} {w.long_run_pct:>3.0f} {w.acwr:>4.2f}{flag} {w.quality}{note}")
            if bounds:
                click.echo(f"{'Wk':>3} {'Start':<11} {'Phase':<6} {'MaxKm':>6} {'MaxLong':>7} {'ACWR band':>10} {'Q':>2}  Focus")
                click.echo("-" * 100)
                for b in bounds:
                    click.echo(f"{b.index:>3} {b.start.isoformat():<11} {b.phase:<6} {b.max_weekly_km:>6.1f} "
                               f"{b.max_long_run_km:>7.1f} {b.acwr_min:>4.2f}-{b.acwr_max:<4.2f} "
                               f"{b.quality_sessions_max:>2}  {b.phase_focus}")
            click.echo("\nStrength/tendon (per phase):") if weeks else None
            seen = set()
            for w in weeks:
                if w.strength not in seen:
                    click.echo(f"  {w.phase:<6} {w.strength}")
                    seen.add(w.strength)
            feas = result["feasibility"]
            click.echo(f"\nFeasibility: {'marathon-adequate' if feas['marathon_adequate'] else 'NOT marathon-adequate from this base'}")
            click.echo(f"  Verdict: {feas['verdict']}")
            for w in feas["warnings"]:
                click.echo(f"  - {w}")
            click.echo("\nEvidence base: `garminpy plan evidence`")

        emit(result, as_json, text, command="plan generate", to_date=race_date, type_=activity_type,
             count=len(weeks) or len(result.get("guardrails") or []))

    @plan.command("evidence")
    @json_option
    def plan_evidence(as_json) -> None:
        """Show the research evidence base behind the plan's parameters."""
        def text():
            for r in RESEARCH:
                cit = r["citation"]
                click.echo(f"* {r['topic']}  [{r['type']}, confidence: {r['confidence']}]")
                click.echo(f"    finding:   {r['finding']}")
                click.echo(f"    parameter: {r['parameter']}")
                click.echo(f"    source:    {cit['authors']} ({cit['year']}). {cit['title']}. {cit['journal']}.")
                click.echo(f"    caveat:    {r['caveat']}\n")

        emit(RESEARCH, as_json, text, command="plan evidence")
