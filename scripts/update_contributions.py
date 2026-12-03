#!/usr/bin/env python3
"""Regenerate the "Contributions to Open Source" block and assets/contributions.json.

Run in CI with GITHUB_TOKEN available. Writes the files in place.

WHY THE MERGED STATE IS VERIFIED PER PR: search reports every merged PR as
`closed`, and the `is:merged` query is not authoritative on its own — the search
index lagged `NousResearch/hermes-agent#159248`, merged 2026-11-30T20:34:08Z, past
a weekly refresh, so a merged PR landed in the "closed without merge" pile. The PR
object's own `merged` flag is the truth, so every closed PR is checked through
GraphQL `pullRequest.merged` in batches.

WHY THE OWNER FILTER IS LOCAL: `-user:` negation is a ranking filter, not a
guarantee. Every result is filtered again on `repository.owner.login` against
OWNED, so a repo can never leak into "external" just because GitHub's search
qualifier behaved loosely.

OWNED defaults to the profile account plus maplespike (the org), and can be
overridden with CONTRIB_OWNED="reverb256,maplespike". A repo in an org where the
account is only a member is external: it was contributed to, not controlled.

USAGE
  scripts/update_contributions.py            write README.md + assets/contributions.json
  scripts/update_contributions.py --check    print the payload, write nothing
"""
from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
OUT = ROOT / "assets" / "contributions.json"

TOKEN = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
USER = os.environ.get("CONTRIB_USER", "reverb256")
OWNED = [
    owner.strip().lower()
    for owner in os.environ.get("CONTRIB_OWNED", f"{USER},maplespike").split(",")
    if owner.strip()
]
MAX_PAGES = int(os.environ.get("CONTRIB_MAX_PAGES", "10"))

MARKERS = re.compile(r"<!--CONTRIB:START-->.*?<!--CONTRIB:END-->", re.DOTALL)


def _request(url: str, *, data: dict | None = None) -> dict:
    req = urllib.request.Request(url, data=json.dumps(data).encode() if data else None)
    req.add_header("Accept", "application/vnd.github+json")
    if data:
        req.add_header("Content-Type", "application/json")
    if TOKEN:
        req.add_header("Authorization", f"Bearer {TOKEN}")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def search(kind: str) -> list[dict]:
    """Search authored PRs or issues, pre-narrowed by owner negation.

    The negation is not the exclusion, but it is load-bearing for coverage:
    `author:reverb256 is:pr` is 3,810 results and GitHub serves at most 1,000
    through paging, almost all of them inside owned repos. Without the
    negation an external PR is past the cap, and a 3,810-result search quietly
    reports one open PR. Every result is still filtered on `_owner` below.
    """
    negation = " ".join(f"-user:{owner}" for owner in OWNED)
    items: list[dict] = []
    total = 0
    for page in range(1, MAX_PAGES + 1):
        query = urllib.parse.urlencode(
            {
                "q": f"author:{USER} is:{kind} {negation}".strip(),
                "per_page": 100,
                "page": page,
            }
        )
        data = _request(f"https://api.github.com/search/issues?{query}")
        total = data.get("total_count", total)
        batch = data.get("items", [])
        items.extend(batch)
        if len(batch) < 100:
            break
    if total > len(items):
        print(
            f"warning: {kind}: {total} results, {len(items)} returned "
            "(GitHub caps search paging at 1000)",
            file=sys.stderr,
        )
    return items


def _repo(item: dict) -> str:
    return item["repository_url"].split("/repos/", 1)[1]


def _owner(item: dict) -> str:
    return _repo(item).split("/", 1)[0].lower()


def _row(item: dict) -> dict:
    return {
        "repo": _repo(item),
        "number": item["number"],
        "title": item["title"],
        "url": item["html_url"],
        "created_at": item.get("created_at"),
    }


def merged_flags(items: list[dict]) -> dict[tuple[str, int], dict]:
    """The PR object's merged flag for every closed PR, batched by GraphQL.

    One query per 10 repositories, up to 20 PRs per repository. A repository
    the token cannot read is left out; its PRs then stay unmerged, which is the
    same answer search would have given.
    """
    by_repo: dict[str, list[dict]] = {}
    for item in items:
        by_repo.setdefault(_repo(item), []).append(item)

    flags: dict[tuple[str, int], dict] = {}
    repos = sorted(by_repo)
    for start in range(0, len(repos), 10):
        chunk = repos[start : start + 10]
        parts: list[str] = []
        lookup: list[tuple[str, str, str, int]] = []
        for repo_index, repo in enumerate(chunk):
            owner, name = repo.split("/", 1)
            pr_parts: list[str] = []
            for pr_index, item in enumerate(by_repo[repo][:20]):
                field = f"p{pr_index}"
                pr_parts.append(
                    f'{field}: pullRequest(number: {item["number"]}) {{ merged mergedAt }}'
                )
                lookup.append((f"r{repo_index}", field, repo, item["number"]))
            parts.append(
                f'r{repo_index}: repository(owner: "{owner}", name: "{name}") '
                f'{{ {" ".join(pr_parts)} }}'
            )
        data = _request(
            "https://api.github.com/graphql",
            data={"query": "query {\n" + "\n".join(parts) + "\n}"},
        )
        payload = data.get("data")
        if payload is None:
            # A partial flag map would silently file merged PRs as "closed without
            # merge"; fail the run instead of writing the wrong answer.
            raise SystemExit(
                "GraphQL returned no data: "
                + json.dumps(data.get("errors", data))[:400]
            )
        if data.get("errors"):
            print(
                "warning: partial GraphQL result: "
                + json.dumps(data["errors"])[:300],
                file=__import__("sys").stderr,
            )
        for repo_alias, pr_alias, repo, number in lookup:
            node = ((payload.get(repo_alias) or {}).get(pr_alias)) or {}
            flags[(repo, number)] = {
                "merged": bool(node.get("merged")),
                "merged_at": node.get("mergedAt"),
            }
    return flags


def classify(prs: list[dict], flags: dict[tuple[str, int], dict]):
    """Split outside PRs into (open, merged, closed-without-merge) rows."""
    open_rows: list[dict] = []
    merged_rows: list[dict] = []
    closed_rows: list[dict] = []
    for item in prs:
        row = _row(item)
        if item["state"] == "open":
            open_rows.append(row)
            continue
        flag = flags.get((row["repo"], row["number"]), {})
        if flag.get("merged"):
            row["merged_at"] = flag.get("merged_at")
            merged_rows.append(row)
        else:
            closed_rows.append(row)
    merged_rows.sort(key=lambda row: row.get("merged_at") or "", reverse=True)
    open_rows.sort(key=lambda row: (row["repo"], -row["number"]))
    closed_rows.sort(key=lambda row: (row["repo"], -row["number"]))
    return open_rows, merged_rows, closed_rows


def build_payload(
    prs: list[dict],
    issues: list[dict],
    flags: dict[tuple[str, int], dict],
    generated_at: str,
) -> dict:
    open_rows, merged_rows, closed_rows = classify(prs, flags)
    upstreams = Counter(row["repo"] for row in merged_rows)
    open_upstreams = Counter(row["repo"] for row in open_rows)
    return {
        "generated_at": generated_at,
        "login": USER,
        "excluded_owners": OWNED,
        "totals": {
            "merged": len(merged_rows),
            "open": len(open_rows),
            "closed_unmerged": len(closed_rows),
            "upstreams": len(upstreams),
            "issues_open": sum(1 for issue in issues if issue["state"] == "open"),
            "issues_closed": sum(1 for issue in issues if issue["state"] != "open"),
        },
        "upstreams": [
            {
                "repo": repo,
                "merged": count,
                "open": open_upstreams.get(repo, 0),
                "url": f"https://github.com/{repo}",
            }
            for repo, count in sorted(
                upstreams.items(), key=lambda pair: (-pair[1], pair[0])
            )
        ],
        "merged": merged_rows,
        "open": open_rows,
        "closed_unmerged": closed_rows,
        "issues": [_row(issue) for issue in issues],
    }


def _notable(payload: dict, repo: str, limit: int = 3) -> str:
    titles = [row["title"] for row in payload["merged"] if row["repo"] == repo]
    return "; ".join(titles[:limit])


def render_block(payload: dict) -> str:
    totals = payload["totals"]
    lines = ["<!--CONTRIB:START-->"]
    lines.append(
        f"**{totals['merged']} merged across {totals['upstreams']} upstreams**"
        f" · **{totals['open']} open**"
        f" · {totals['closed_unmerged']} closed without merge"
    )
    lines.append("")
    if payload["upstreams"]:
        lines.append("| Project | Merged | Recent work |")
        lines.append("| --- | --- | --- |")
        for upstream in payload["upstreams"]:
            notable = _notable(payload, upstream["repo"]) or "—"
            lines.append(
                f"| [{upstream['repo']}]({upstream['url']}) "
                f"| {upstream['merged']} | {notable} |"
            )
    else:
        lines.append("_No merged PRs outside the owned repositories yet._")
    lines.append("")
    if payload["open"]:
        lines.append("In flight:")
        lines.append("")
        lines.append("| Project | Open PRs |")
        lines.append("| --- | --- |")
        by_repo: dict[str, list[str]] = {}
        for row in payload["open"]:
            by_repo.setdefault(row["repo"], []).append(row["title"])
        for repo in sorted(by_repo):
            titles = "; ".join(by_repo[repo][:4])
            lines.append(f"| [{repo}](https://github.com/{repo}) | {titles} |")
    else:
        lines.append("_No open external PRs._")
    lines.append("")
    lines.append(
        "_Auto-generated weekly by GitHub Actions from the GitHub search API, "
        "merged state verified per PR. Excludes "
        + ", ".join(f"`{owner}/*`" for owner in OWNED)
        + "._"
    )
    lines.append("<!--CONTRIB:END-->")
    return "\n".join(lines)


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__.split("USAGE", 1)[0])
    parser.add_argument("--check", action="store_true", help="print, write nothing")
    args = parser.parse_args()

    if not TOKEN:
        raise SystemExit("GITHUB_TOKEN or GH_TOKEN is required")

    prs = [item for item in search("pr") if _owner(item) not in OWNED]
    issues = [item for item in search("issue") if _owner(item) not in OWNED]
    closed = [item for item in prs if item["state"] != "open"]
    flags = merged_flags(closed)
    payload = build_payload(
        prs,
        issues,
        flags,
        datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    )

    if args.check:
        print(json.dumps(payload, indent=2))
        return 0

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    text = README.read_text(encoding="utf-8")
    if not MARKERS.search(text):
        raise SystemExit("CONTRIB markers not found in README.md")
    README.write_text(
        MARKERS.sub(render_block(payload), text, count=1), encoding="utf-8"
    )

    totals = payload["totals"]
    print(
        f"merged={totals['merged']} open={totals['open']} "
        f"closed={totals['closed_unmerged']} upstreams={totals['upstreams']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
