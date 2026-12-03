"""Contract tests for scripts/update_contributions.py.

Static assertions: no network, no token. They pin the two things that produced
a wrong count before: a merged PR must be classified from the PR object's own
`merged` flag (not from the `is:merged` search index), and an open PR must never
be reclassified by a stale flag.
"""
import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "update_contributions.py"
_spec = importlib.util.spec_from_file_location("update_contributions", SCRIPT)
uc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(uc)


def pr(repo: str, number: int, state: str = "closed", title: str | None = None):
    return {
        "repository_url": f"https://api.github.com/repos/{repo}",
        "number": number,
        "title": title or f"PR {number}",
        "html_url": f"https://github.com/{repo}/pull/{number}",
        "state": state,
        "created_at": "2026-11-01T00:00:00Z",
    }


def test_closed_pr_with_merged_flag_is_merged():
    open_rows, merged_rows, closed_rows = uc.classify(
        [pr("PostHog/code", 1680)],
        {("PostHog/code", 1680): {"merged": True, "merged_at": "2026-11-28T00:00:00Z"}},
    )
    assert open_rows == []
    assert len(merged_rows) == 1
    assert merged_rows[0]["merged_at"].startswith("2026-11-28")
    assert closed_rows == []


def test_closed_pr_without_merged_flag_is_closed_unmerged():
    _, merged_rows, closed_rows = uc.classify(
        [pr("tursodatabase/turso", 6423)],
        {("tursodatabase/turso", 6423): {"merged": False, "merged_at": None}},
    )
    assert merged_rows == []
    assert [row["number"] for row in closed_rows] == [6423]


def test_open_pr_is_never_reclassified_by_a_flag():
    open_rows, merged_rows, _ = uc.classify(
        [pr("omacom/omarchy", 20828, state="open")],
        {("omacom/omarchy", 20828): {"merged": True, "merged_at": "2026-11-01T00:00:00Z"}},
    )
    assert [row["number"] for row in open_rows] == [20828]
    assert merged_rows == []


def test_owner_filter_is_case_insensitive():
    assert uc._owner(pr("ReVerB256/private-thing", 1)) == "reverb256"


def test_render_block_has_markers_totals_and_upstream_row():
    items = [
        pr("PostHog/code", 1680, title="Copy button on agent output"),
        pr("PostHog/code", 1681, title="Search bar in skills view"),
        pr("omacom/omarchy", 20828, state="open", title="Fix AI crash diagnosis"),
        pr("tursodatabase/turso", 6423),
    ]
    flags = {
        ("PostHog/code", 1680): {"merged": True, "merged_at": "2026-11-28T00:00:00Z"},
        ("PostHog/code", 1681): {"merged": True, "merged_at": "2026-11-27T00:00:00Z"},
        ("tursodatabase/turso", 6423): {"merged": False, "merged_at": None},
    }
    payload = uc.build_payload(items, [], flags, "2026-12-03T00:00:00Z")
    block = uc.render_block(payload)

    assert payload["totals"]["merged"] == 2
    assert payload["totals"]["open"] == 1
    assert payload["totals"]["closed_unmerged"] == 1
    assert payload["totals"]["upstreams"] == 1
    assert block.startswith("<!--CONTRIB:START-->")
    assert block.endswith("<!--CONTRIB:END-->")
    assert "**2 merged across 1 upstreams**" in block
    assert "**1 open**" in block
    assert "| [PostHog/code](https://github.com/PostHog/code) | 2 |" in block
    assert "Fix AI crash diagnosis" in block
    assert "`reverb256/*`" in block
