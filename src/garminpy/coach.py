"""Local versioned store and schema validation for AI sports-coaching reports.

Versioned reports live under ``<data-dir>/coach/<sport>/<version_id>.json``
(outside the repo, alongside health/activity data), allowing multiple versions
across different models and generation dates. Legacy flat files at
``<data-dir>/coach/<sport>.json`` are read seamlessly for backwards compatibility.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from importlib import resources
from pathlib import Path
from typing import Any

from garminpy.activities import sport_label
from garminpy.store import DEFAULT_DATA_DIR, atomic_write_json, read_json

COACH_SCHEMA_VERSION = 1
LEVELS: tuple[str, ...] = ("beginner", "intermediate", "expert")
VALID_STATUSES: frozenset[str] = frozenset({"good", "caution", "attention", "info"})

_SPORT_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,48}$")
_VERSION_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,96}$")


def normalize_sport_key(sport: str) -> str:
    key = (sport or "all").strip().lower().replace(" ", "_")
    if not _SPORT_RE.match(key):
        raise ValueError(f"Invalid sport key {sport!r}: use lowercase letters, digits, '_' or '-'.")
    return key


def _slug(text: str | None, fallback: str = "model") -> str:
    raw = re.sub(r"[^a-z0-9]+", "-", (text or "").strip().lower()).strip("-")
    return raw[:36] or fallback


def make_version_id(generated_at: str | None, model: str | None = None) -> str:
    """Build a sortable, filesystem-safe version id from timestamp and model name."""
    ts = re.sub(r"[^0-9]", "", (generated_at or "")[:19])
    if len(ts) >= 14:
        stamp = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}_{ts[8:14]}"
    elif len(ts) >= 8:
        stamp = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}_000000"
    else:
        stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    return f"{stamp}_{_slug(model, 'unknown')}"


def coach_path(sport: str, base: Path = DEFAULT_DATA_DIR, version_id: str | None = None) -> Path:
    """Return path to a coaching report (versioned subdir if ``version_id`` given, else legacy flat file)."""
    key = normalize_sport_key(sport)
    root = Path(base) / "coach"
    if version_id is not None:
        vid = version_id.strip().lower()
        if not _VERSION_RE.match(vid):
            raise ValueError(f"Invalid version_id {version_id!r}.")
        return root / key / f"{vid}.json"
    return root / f"{key}.json"


def _validate_level_block(block: Any, path: str, *, require_priorities: bool = False) -> list[str]:
    errs: list[str] = []
    if not isinstance(block, dict):
        return [f"{path} must be an object"]
    if not isinstance(block.get("headline"), str) or not block["headline"].strip():
        errs.append(f"{path}.headline must be a non-empty string")
    summary_key = "executive_summary" if require_priorities else "summary"
    if not isinstance(block.get(summary_key), str) or not block[summary_key].strip():
        errs.append(f"{path}.{summary_key} must be a non-empty string")
    if require_priorities:
        pri = block.get("top_priorities")
        if not isinstance(pri, list) or not pri or not all(isinstance(x, str) and x.strip() for x in pri):
            errs.append(f"{path}.top_priorities must be a non-empty list of strings")
    else:
        for list_key in ("findings", "recommendations"):
            vals = block.get(list_key)
            if not isinstance(vals, list) or not all(isinstance(x, str) and x.strip() for x in vals):
                errs.append(f"{path}.{list_key} must be a list of non-empty strings")
    return errs


def load_builtin_glossary() -> list[dict]:
    """Load the canonical multi-level sports-science glossary bundled with garminpy."""
    raw = resources.files("garminpy.ui").joinpath("glossary.json").read_text(encoding="utf-8")
    data = json.loads(raw)
    return data if isinstance(data, list) else []


def load_benchmarks() -> dict:
    """Load the canonical offline age-group and sportiness-tier benchmarks dataset."""
    raw = resources.files("garminpy.ui").joinpath("benchmarks.json").read_text(encoding="utf-8")
    data = json.loads(raw)
    return data if isinstance(data, dict) else {}


def _validate_glossary(glossary: Any) -> list[str]:
    errs: list[str] = []
    if not isinstance(glossary, list):
        return ["glossary must be a list of term objects"]
    for idx, entry in enumerate(glossary):
        p = f"glossary[{idx}]"
        if not isinstance(entry, dict):
            errs.append(f"{p} must be an object")
            continue
        term = entry.get("term")
        if not isinstance(term, str) or not term.strip():
            errs.append(f"{p}.term must be a non-empty string")
        for list_key in ("aliases", "case_sensitive_aliases"):
            if list_key in entry and entry[list_key] is not None:
                vals = entry[list_key]
                if not isinstance(vals, list) or not all(isinstance(x, str) and x.strip() for x in vals):
                    errs.append(f"{p}.{list_key} must be a list of non-empty strings")
        if "category" in entry and entry["category"] is not None:
            if not isinstance(entry["category"], str) or not entry["category"].strip():
                errs.append(f"{p}.category must be a non-empty string")
        has_def = any(
            isinstance(entry.get(k), str) and entry[k].strip()
            for k in ("short", "beginner", "intermediate", "expert")
        )
        if not has_def:
            errs.append(f"{p} must define at least one of 'short', 'beginner', 'intermediate', or 'expert'")
    return errs


def validate_report(report: Any) -> list[str]:
    """Validate a coaching report dict; returns a list of human-readable errors (empty = valid)."""
    if not isinstance(report, dict):
        return ["Report root must be a JSON object"]
    errs: list[str] = []

    sport = report.get("sport")
    if not isinstance(sport, str) or not sport.strip():
        errs.append("sport must be a non-empty string (e.g. 'all', 'running', 'cycling')")
    else:
        try:
            normalize_sport_key(sport)
        except ValueError as e:
            errs.append(str(e))

    sv = report.get("schema_version", COACH_SCHEMA_VERSION)
    if isinstance(sv, bool) or sv != COACH_SCHEMA_VERSION:
        errs.append(f"schema_version must be {COACH_SCHEMA_VERSION}, got {sv!r}")

    if "version_id" in report:
        vid = report["version_id"]
        if not isinstance(vid, str) or not _VERSION_RE.match(vid.strip().lower()):
            errs.append(
                f"version_id {vid!r} is invalid: use 1-97 characters from letters, digits, '_', '.', '-' "
                "(starting with a letter or digit; no '/')"
            )

    ov = report.get("overview")
    if not isinstance(ov, dict):
        errs.append("overview must be an object keyed by level (beginner, intermediate, expert)")
    else:
        for lvl in LEVELS:
            if lvl not in ov:
                errs.append(f"overview missing required level {lvl!r}")
            else:
                errs.extend(_validate_level_block(ov[lvl], f"overview.{lvl}", require_priorities=True))

    dims = report.get("dimensions")
    if not isinstance(dims, list) or not dims:
        errs.append("dimensions must be a non-empty list of dimension objects")
    else:
        seen_ids: set[str] = set()
        for idx, dim in enumerate(dims):
            p = f"dimensions[{idx}]"
            if not isinstance(dim, dict):
                errs.append(f"{p} must be an object")
                continue
            did = dim.get("id")
            if not isinstance(did, str) or not did.strip():
                errs.append(f"{p}.id must be a non-empty string")
            elif did in seen_ids:
                errs.append(f"duplicate dimension id {did!r}")
            else:
                seen_ids.add(did)
            if not isinstance(dim.get("title"), str) or not dim["title"].strip():
                errs.append(f"{p}.title must be a non-empty string")
            status = dim.get("status", "info")
            if status not in VALID_STATUSES:
                errs.append(f"{p}.status must be one of {sorted(VALID_STATUSES)}, got {status!r}")
            lvls = dim.get("levels")
            if not isinstance(lvls, dict):
                errs.append(f"{p}.levels must be an object keyed by level")
            else:
                for lvl in LEVELS:
                    if lvl not in lvls:
                        errs.append(f"{p}.levels missing required level {lvl!r}")
                    else:
                        errs.extend(_validate_level_block(lvls[lvl], f"{p}.levels.{lvl}"))

    if "glossary" in report and report["glossary"] is not None:
        errs.extend(_validate_glossary(report["glossary"]))

    return errs


def prepare_report(
    sport: str,
    report: dict,
    *,
    model: str | None = None,
    harness: str | None = None,
) -> dict:
    """Normalize metadata fields and assign a deterministic ``version_id``."""
    key = normalize_sport_key(sport)
    normalized = dict(report)
    normalized.setdefault("schema_version", COACH_SCHEMA_VERSION)
    normalized["sport"] = key
    normalized.setdefault("sport_label", "All Sports" if key == "all" else sport_label(key))
    if model:
        normalized["model"] = model.strip()
    if harness:
        normalized["harness"] = harness.strip()
    if not normalized.get("generated_at"):
        normalized["generated_at"] = datetime.now().isoformat(timespec="seconds")
    if isinstance(normalized.get("version_id"), str) and normalized["version_id"].strip():
        # Store the same normalised id that names the file on disk.
        normalized["version_id"] = normalized["version_id"].strip().lower()
    elif "version_id" not in normalized or normalized["version_id"] in (None, ""):
        normalized["version_id"] = make_version_id(
            str(normalized["generated_at"]),
            normalized.get("model"),
        )
    normalized.setdefault(
        "disclaimer",
        "Educational sports-science coaching interpretation based on wearable data; not medical advice.",
    )
    return normalized


def save_report(
    sport: str,
    report: dict,
    base: Path = DEFAULT_DATA_DIR,
    *,
    model: str | None = None,
    harness: str | None = None,
    force: bool = False,
) -> Path:
    """Validate and atomically save a versioned coaching report to ``<base>/coach/<sport>/<version_id>.json``.

    Different generation timestamps or models are saved as separate versions without overwriting
    history. Re-saving an identical version id raises ``FileExistsError`` unless ``force`` is True.
    """
    normalized = prepare_report(sport, report, model=model, harness=harness)
    errs = validate_report(normalized)
    if errs:
        raise ValueError("Invalid coaching report:\n- " + "\n- ".join(errs))
    key = normalized["sport"]
    path = coach_path(key, base, version_id=normalized["version_id"])
    if path.exists() and not force:
        raise FileExistsError(
            f"Coaching report version '{normalized['version_id']}' for '{key}' already exists at {path}. "
            "Ask the user for confirmation before overwriting, or pass force=True / --force."
        )
    atomic_write_json(path, normalized)
    return path


def _hydrate_loaded(data: dict, key: str, fallback_vid: str) -> dict:
    out = dict(data)
    out["sport"] = key
    out.setdefault("sport_label", "All Sports" if key == "all" else sport_label(key))
    if not out.get("version_id"):
        out["version_id"] = (
            make_version_id(out.get("generated_at"), out.get("model"))
            if out.get("generated_at")
            else fallback_vid
        )
    return out


def load_all_report_versions(base: Path = DEFAULT_DATA_DIR) -> dict[str, list[dict]]:
    """Load all valid coaching report versions per sport, sorted newest-first."""
    coach_dir = Path(base) / "coach"
    if not coach_dir.is_dir():
        return {}

    by_sport: dict[str, dict[str, dict]] = {}

    def _add(path: Path, default_sport: str, *, prefer: bool) -> None:
        data = read_json(path)
        if not isinstance(data, dict) or validate_report(data):
            return
        try:
            key = normalize_sport_key(str(data.get("sport") or default_sport))
        except ValueError:
            return
        rep = _hydrate_loaded(data, key, path.stem)
        vid = str(rep["version_id"])
        bucket = by_sport.setdefault(key, {})
        if prefer or vid not in bucket:
            bucket[vid] = rep

    # Legacy flat files (<base>/coach/<sport>.json)
    for p in sorted(coach_dir.glob("*.json")):
        _add(p, p.stem, prefer=False)

    # Versioned directories (<base>/coach/<sport>/<version_id>.json)
    for sub in sorted(coach_dir.iterdir()):
        if not sub.is_dir():
            continue
        for p in sorted(sub.glob("*.json")):
            _add(p, sub.name, prefer=True)

    return {
        key: sorted(
            versions.values(),
            key=lambda r: (str(r.get("generated_at") or ""), str(r.get("version_id") or "")),
            reverse=True,
        )
        for key, versions in sorted(by_sport.items())
    }


def load_report_versions(sport: str, base: Path = DEFAULT_DATA_DIR) -> list[dict]:
    """Return all valid coaching report versions for ``sport`` (newest first)."""
    key = normalize_sport_key(sport)
    return load_all_report_versions(base).get(key, [])


def load_report(sport: str, base: Path = DEFAULT_DATA_DIR, *, version: str | None = None) -> dict | None:
    """Load the latest coaching report for ``sport`` (or a specific ``version`` id/prefix)."""
    versions = load_report_versions(sport, base)
    if not versions:
        return None
    if not version:
        return versions[0]
    q = version.strip().lower()
    exact = [r for r in versions if str(r.get("version_id", "")).lower() == q]
    if exact:
        return exact[0]
    matches = [r for r in versions if q in str(r.get("version_id", "")).lower()]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        ids = ", ".join(str(r.get("version_id")) for r in matches[:5])
        raise ValueError(f"Ambiguous version {version!r} for '{sport}'; matches: {ids}")
    return None


def load_all_reports(base: Path = DEFAULT_DATA_DIR) -> dict[str, dict]:
    """Load the latest valid coaching report per sport (backwards-compatible dict)."""
    return {key: vers[0] for key, vers in load_all_report_versions(base).items() if vers}


def list_reports(base: Path = DEFAULT_DATA_DIR, *, latest_only: bool = False) -> list[dict]:
    """Return summary metadata for stored coaching reports (all versions or latest per sport)."""
    all_vers = load_all_report_versions(base)
    rows: list[dict] = []
    for key, vers in sorted(all_vers.items()):
        subset = vers[:1] if latest_only else vers
        for idx, rep in enumerate(subset):
            rows.append({
                "sport": key,
                "sport_label": rep.get("sport_label", "All Sports" if key == "all" else sport_label(key)),
                "version_id": rep.get("version_id"),
                "is_latest": idx == 0,
                "versions_count": len(vers),
                "generated_at": rep.get("generated_at"),
                "model": rep.get("model"),
                "harness": rep.get("harness"),
                "period_from": rep.get("period_from"),
                "period_to": rep.get("period_to"),
                "dimensions": len(rep.get("dimensions") or []),
                "levels": [lvl for lvl in LEVELS if lvl in (rep.get("overview") or {})],
            })
    return rows
