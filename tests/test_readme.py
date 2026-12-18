"""Contract tests for the profile README, uplifted 2026-12-18.

Static assertions only: no network, no cluster. These guard the hire-me
front door, the verified Quill counts, and the honesty rules so a stale
edit fails in CI before merge.
"""
from pathlib import Path

README = Path(__file__).resolve().parent.parent / "README.md"


def _text() -> str:
    return README.read_text(encoding="utf-8")


def test_readme_exists_and_nonempty():
    assert README.is_file()
    assert len(_text()) > 500


def test_required_sections_present():
    text = _text()
    for heading in [
        "# Jeremy Kroeker (Reverb256)",
        "## Now",
        "## Featured",
        "## The real story",
        "## Contributions to open source",
        "## Recently merged",
        "## Connect",
    ]:
        assert heading in text, f"missing section: {heading}"


def test_hire_me_front_door_present():
    text = _text()
    assert "https://reverb256.dev/offer" in text
    assert "hey@reverb256.ca" in text
    assert "Winnipeg, Manitoba" in text
    assert "augments employees instead of replacing them" in text


def test_quill_counts_are_the_verified_ones():
    text = _text()
    assert "207 modules" in text
    assert "186 MCP tools" in text
    assert "13 jurisdictions" in text
    assert "217" not in text
    assert "mcp-canada" not in text


def test_no_stale_or_third_party_badges():
    text = _text()
    for bad in [
        "github-profile-trophy",
        "402 Payment Required",
        "komarev.com",
        "demolab.com",
        "all 50 public repositories",
    ]:
        assert bad not in text, f"stale claim found: {bad}"


def test_no_em_dashes():
    assert "\u2014" not in _text()


def test_auto_generated_markers_present():
    text = _text()
    for marker in [
        "<!--CONTRIB:START-->",
        "<!--CONTRIB:END-->",
        "<!--RECENT:START-->",
        "<!--RECENT:END-->",
    ]:
        assert marker in text, f"missing marker: {marker}"


def test_featured_table_has_rows():
    text = _text()
    in_table = False
    rows = 0
    for line in text.splitlines():
        if line.startswith("| Project | What it is |"):
            in_table = True
            continue
        if in_table:
            if line.startswith("| ---"):
                continue
            if line.startswith("|"):
                rows += 1
            else:
                break
    assert rows >= 5, f"expected >=5 featured rows, got {rows}"


def test_no_raw_todo_or_placeholder():
    text = _text().lower()
    for bad in ["todo", "lorem ipsum", "xxx"]:
        assert bad not in text, f"placeholder text found: {bad}"
