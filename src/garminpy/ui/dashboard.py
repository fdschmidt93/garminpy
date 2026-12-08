"""Render a garminpy bundle (schema_version 1) into one self-contained HTML file."""

from __future__ import annotations

import json
from importlib import resources
from pathlib import Path

_DATA_MARK = "/*__GARMINPY_BUNDLE__*/"


def _template() -> str:
    return resources.files("garminpy.ui").joinpath("template.html").read_text(encoding="utf-8")


def _embed_json(bundle: dict) -> str:
    """JSON safe to place inside <script type="application/json">.

    Every '<', '>' and '&' is \\u-escaped (valid JSON, so JSON.parse round-trips),
    which makes '</script>' and '<!--' impossible. ensure_ascii also escapes U+2028/9.
    """
    s = json.dumps(bundle, ensure_ascii=True, separators=(",", ":"), default=str)
    return s.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def build_dashboard(bundle: dict) -> str:
    """Return the dashboard as a single HTML string."""
    tpl = _template()
    if _DATA_MARK not in tpl:
        raise RuntimeError("template.html is missing the data placeholder")
    return tpl.replace(_DATA_MARK, _embed_json(bundle or {}), 1)


def build_dashboard_file(bundle: dict, out_path) -> Path:
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(build_dashboard(bundle), encoding="utf-8")
    return out
