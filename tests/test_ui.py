import json
import re
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import pytest

from garminpy.ui import build_dashboard, build_dashboard_file

FIX = Path(__file__).parent / "fixtures" / "sample_bundle.json"


@pytest.fixture(scope="module")
def bundle():
    return json.loads(FIX.read_text())


class P(HTMLParser):
    def __init__(self):
        super().__init__()
        self.scripts = []  # (attrs, text)
        self.resources = []
        self._cur = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "script":
            self._cur = [a, ""]
            self.scripts.append(self._cur)
        if tag in ("script", "img", "link", "iframe") and (a.get("src") or a.get("href")):
            self.resources.append((tag, a.get("src") or a.get("href")))

    def handle_endtag(self, tag):
        if tag == "script":
            self._cur = None

    def handle_data(self, data):
        if self._cur is not None:
            self._cur[1] += data


def parse(html):
    p = P()
    p.feed(html)
    return p


def embedded(html):
    p = parse(html)
    blocks = [t for a, t in p.scripts if a.get("type") == "application/json"]
    assert len(blocks) == 1
    return json.loads(blocks[0])


def test_roundtrip(bundle):
    html = build_dashboard(bundle)
    assert html.startswith("<!doctype html>")
    assert embedded(html) == bundle


def test_no_network(bundle):
    html = build_dashboard(bundle)
    assert parse(html).resources == []
    assert "http://" not in html and "https://" not in html


def test_empty_and_none():
    for b in ({}, {"schema_version": 1, "runs": [], "weekly": [], "health": []},
              {"runs": [{"id": "1", "date": "2026-01-01", "name": None, "distance_km": None,
                         "pace_s_per_km": None, "splits": None}], "health": [{"date": "2026-01-01"}]}):
        assert embedded(build_dashboard(b)) == b


def test_script_escape():
    b = {"runs": [{"id": "1", "date": "2026-01-01", "name": "</script><script>alert(1)</script><!--"}]}
    html = build_dashboard(b)
    assert embedded(html) == b
    assert len([1 for a, _ in parse(html).scripts]) == 2
    assert "<script>alert" not in html


def test_file(tmp_path, bundle):
    out = build_dashboard_file(bundle, tmp_path / "sub" / "d.html")
    assert out.exists() and embedded(out.read_text()) == bundle


@pytest.mark.skipif(shutil.which("node") is None, reason="node missing")
def test_js_syntax(tmp_path, bundle):
    js = [t for a, t in parse(build_dashboard(bundle)).scripts if not a.get("type")][0]
    f = tmp_path / "x.js"
    f.write_text(js)
    r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
