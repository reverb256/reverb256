"""Contract tests for scripts/update_stats.py.

Static: no network. The card has to render both with and without the optional
contributions JSON, and the footer is the only place those totals appear.
"""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "update_stats.py"
_spec = importlib.util.spec_from_file_location("update_stats", SCRIPT)
us = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(us)

BASE = {
    "public_repos": 51,
    "followers": 7,
    "stars": 7,
    "forks": 1,
    "top": [("Python", 9)],
}


def test_card_renders_contribution_totals():
    svg = us.render(BASE, {"merged": 30, "upstreams": 10, "open": 11})

    assert 'height="266"' in svg
    assert "EXTERNAL OPEN SOURCE" in svg
    assert ">30<" in svg
    assert ">10<" in svg
    assert ">11<" in svg
    for label in ["Merged PRs", "Upstream repos", "Open PRs"]:
        assert label in svg


def test_card_without_snapshot_keeps_compact_height():
    svg = us.render(BASE)

    assert 'height="195"' in svg
    assert "EXTERNAL OPEN SOURCE" not in svg


def test_reader_returns_none_for_missing_file(tmp_path):
    assert us.read_contributions(tmp_path / "contributions.json") is None


def test_reader_returns_none_for_malformed_totals(tmp_path):
    bad = tmp_path / "contributions.json"
    bad.write_text(json.dumps({"totals": {"merged": "many"}}), encoding="utf-8")
    assert us.read_contributions(bad) is None


def test_committed_snapshot_is_readable():
    totals = us.read_contributions(ROOT / "assets" / "contributions.json")

    assert totals is not None
    assert totals["merged"] >= 1
    assert totals["upstreams"] >= 1
