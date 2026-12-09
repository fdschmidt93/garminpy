"""Shared CLI plumbing: date param, common options, JSON envelope, loaders."""

from __future__ import annotations

import dataclasses
import json
import math
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable

import click

from garminpy.activities import Activity, load_activities

SCHEMA_VERSION = 1


# ── date parameter ──────────────────────────────────────────────────────────

class DateParamType(click.ParamType):
    """YYYY-MM-DD -> ``datetime.date``."""

    name = "date"

    def convert(self, value, param, ctx):
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        try:
            return datetime.strptime(str(value), "%Y-%m-%d").date()
        except ValueError:
            self.fail(f"{value!r} is not a valid date (expected YYYY-MM-DD).", param, ctx)


DATE = DateParamType()


# ── shared options ──────────────────────────────────────────────────────────

def from_to_options(fn):
    fn = click.option("--to", "-t", "to_date", type=DATE, default=None,
                      help="End date, inclusive (YYYY-MM-DD).")(fn)
    fn = click.option("--from", "-f", "from_date", type=DATE, default=None,
                      help="Start date, inclusive (YYYY-MM-DD).")(fn)
    return fn


def type_option(fn):
    return click.option("--type", "-T", "activity_type", default="running", show_default=True,
                        help="Activity type (store directory name).")(fn)


def json_option(fn):
    return click.option("--json", "as_json", is_flag=True,
                        help="Emit exactly one JSON document ({meta, data}) on stdout.")(fn)


def analyse_options(fn):
    """--from/--to/--type/--json."""
    return from_to_options(type_option(json_option(fn)))


# ── JSON envelope ───────────────────────────────────────────────────────────

def to_jsonable(obj: Any) -> Any:
    """Recursively convert dataclasses, dates, paths and non-finite floats."""
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return to_jsonable({f.name: getattr(obj, f.name) for f in dataclasses.fields(obj)})
    if isinstance(obj, dict):
        return {(k if isinstance(k, (str, int, float, bool)) or k is None else str(k)): to_jsonable(v)
                for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [to_jsonable(v) for v in obj]
    if isinstance(obj, datetime):
        return obj.isoformat()
    if isinstance(obj, date):
        return obj.isoformat()
    if isinstance(obj, Path):
        return str(obj)
    if isinstance(obj, float) and not math.isfinite(obj):
        return None
    return obj


def _default(o):
    return str(o)


def envelope(payload: Any, *, command: str, from_date: date | None = None, to_date: date | None = None,
             type_: str | None = None, count: int | None = None) -> dict:
    if count is None and isinstance(payload, (list, tuple)):
        count = len(payload)
    return {
        "meta": {
            "command": command,
            "from": from_date.isoformat() if from_date else None,
            "to": to_date.isoformat() if to_date else None,
            "type": type_,
            "count": count,
            "schema_version": SCHEMA_VERSION,
        },
        "data": to_jsonable(payload),
    }


def emit(payload: Any, as_json: bool, text_fn: Callable[[], None] | None = None, *, command: str,
         from_date: date | None = None, to_date: date | None = None, type_: str | None = None,
         count: int | None = None, empty_msg: str | None = None) -> None:
    """Print ``payload`` as the JSON envelope, or call ``text_fn`` for humans.

    Empty payloads exit 0: JSON mode prints the envelope with empty data;
    text mode prints ``empty_msg`` to stderr.
    """
    if as_json:
        doc = envelope(payload, command=command, from_date=from_date, to_date=to_date,
                       type_=type_, count=count)
        click.echo(json.dumps(doc, indent=2, default=_default, allow_nan=False))
        return
    if (payload is None or payload == [] or payload == {}) and empty_msg:
        click.echo(empty_msg, err=True)
        return
    if text_fn:
        text_fn()


# ── context helpers ─────────────────────────────────────────────────────────

def data_dir_of(ctx: click.Context) -> Path:
    return Path(ctx.obj["data_dir"])


def token_dir_of(ctx: click.Context) -> Path:
    return Path(ctx.obj["token_dir"])


def load_acts(ctx: click.Context, activity_type: str, from_date: date | None = None,
              to_date: date | None = None) -> list[Activity]:
    return load_activities(activity_type, data_dir_of(ctx), from_date, to_date)


def find_activity_dir(data_dir: Path, activity_id: str, require: str | None = None) -> Path | None:
    """Locate ``activities/<type>/<id>`` across activity types (None if absent).

    ``require`` optionally names a file that must exist in the directory.
    """
    if not activity_id or Path(activity_id).name != activity_id:
        return None
    root = Path(data_dir) / "activities"
    if not root.is_dir():
        return None
    for type_dir in sorted(root.iterdir()):
        cand = type_dir / activity_id
        if cand.is_dir() and (require is None or (cand / require).exists()):
            return cand
    return None


def get_authed_client(ctx: click.Context):
    """Authenticated client or a ClickException pointing at `auth login`."""
    from garminpy.client import get_client

    try:
        return get_client(token_dir_of(ctx))
    except RuntimeError as e:
        raise click.ClickException(f"{e} (run `garminpy auth login`)") from e
    except Exception as e:  # expired/invalid tokens, network, ...
        raise click.ClickException(f"Could not authenticate: {e}. Run `garminpy auth login`.") from e


def confirm_overwrite(
    path: Path,
    *,
    force: bool = False,
    label: str = "file",
    detail: str = "",
    allow_prompt: bool = True,
    overwrite_ok: Callable[[Path], bool] | None = None,
) -> bool:
    """Guard against silent overwrites. Returns True when writing is allowed.

    If ``path`` exists and ``force`` is False:
    - On an interactive TTY (when ``allow_prompt`` is True), asks the user to confirm.
    - Otherwise raises ``click.ClickException`` instructing to confirm and pass ``--force``.

    ``overwrite_ok`` optionally names files that are always safe to replace (for example a
    previously generated dashboard); for those no prompt or refusal happens.
    """
    if not path.exists() or force:
        return True
    if overwrite_ok is not None and path.is_file() and overwrite_ok(path):
        return True
    suffix = f" ({detail})" if detail else ""
    if allow_prompt and sys.stdin.isatty() and sys.stdout.isatty():
        click.echo(f"Existing {label} found at {path}{suffix}.", err=True)
        if click.confirm(f"Overwrite existing {label}?", default=False):
            return True
        raise click.ClickException(f"Aborted: existing {label} was not overwritten.")
    raise click.ClickException(
        f"{label.capitalize()} already exists at {path}{suffix}. "
        "Ask the user for confirmation first, then re-run with --force."
    )


