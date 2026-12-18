#!/usr/bin/env python3
"""Create child issues from the latest roadmap comment on a factory epic issue.

Idempotent: each child issue carries a hidden
`<!-- factory-roadmap-child epic=<n> stage=<i> -->` marker. Rerunning the
materializer reuses existing children instead of creating duplicates.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from roadmap_format import (
    ROADMAP_CHILD_MARKER_RE,
    ROADMAP_MARKER,
    Stage,
    parse_roadmap,
    render_child_body,
)
from state_machine import STATE_LABELS

FACTORY_BOT_LOGINS = frozenset(
    {"github-actions", "github-actions[bot]", "app/github-actions"}
)
MAX_ISSUE_SCAN = 500


class MaterializeError(RuntimeError):
    """User-actionable roadmap materialization failure."""


def gh(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        ["gh", *args],
        check=False,
        text=True,
        capture_output=True,
    )
    if check and result.returncode != 0:
        detail = (result.stderr or result.stdout).strip() or f"exit {result.returncode}"
        raise MaterializeError(f"`gh` command failed: {detail}")
    return result


def gh_json(*args: str):
    result = gh(*args)
    try:
        return json.loads(result.stdout.strip() or "{}")
    except ValueError as exc:
        raise MaterializeError(f"Could not parse `gh` JSON output: {exc}") from exc


def post_issue_comment(repo: str, issue: int, body: str) -> None:
    path = ""
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", suffix=".md", delete=False
        ) as handle:
            handle.write(body)
            path = handle.name
        gh("issue", "comment", str(issue), "--repo", repo, "--body-file", path)
    finally:
        if path:
            try:
                os.unlink(path)
            except OSError:
                pass


def latest_roadmap(comments: list[dict]) -> str | None:
    roadmap: str | None = None
    for comment in comments or []:
        login = (((comment.get("author") or {}).get("login")) or "").lower()
        body = comment.get("body") or ""
        if login in FACTORY_BOT_LOGINS and ROADMAP_MARKER in body:
            roadmap = body
    return roadmap


def existing_children(repo: str, epic_number: int) -> dict[int, dict]:
    raw = gh_json(
        "issue",
        "list",
        "--repo",
        repo,
        "--state",
        "all",
        "--limit",
        str(MAX_ISSUE_SCAN),
        "--json",
        "number,title,state,body,url",
    )
    if not isinstance(raw, list):
        raise MaterializeError("Unexpected response while scanning existing issues.")
    children: dict[int, dict] = {}
    for item in raw:
        body = item.get("body") or ""
        for match in ROADMAP_CHILD_MARKER_RE.finditer(body):
            if int(match.group(1)) != epic_number:
                continue
            stage = int(match.group(2))
            current = children.get(stage)
            if current is None or int(item["number"]) < int(current["number"]):
                children[stage] = item
    return children


def create_child_issue(
    repo: str,
    epic_number: int,
    epic_title: str,
    stage: Stage,
    total_stages: int,
    resolved: dict[int, int],
) -> dict:
    title = f"[Epic #{epic_number} · Stage {stage.number}] {stage.title}"
    body = render_child_body(
        epic_number, epic_title, stage, total_stages, resolved
    )
    body_path = ""
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", suffix=".md", delete=False
        ) as handle:
            handle.write(body)
            body_path = handle.name
        result = gh(
            "api",
            "--method",
            "POST",
            f"repos/{repo}/issues",
            "-f",
            f"title={title}",
            "-F",
            f"body=@{body_path}",
        )
    finally:
        if body_path:
            try:
                os.unlink(body_path)
            except OSError:
                pass
    try:
        data = json.loads(result.stdout)
    except ValueError as exc:
        raise MaterializeError(f"Could not parse created issue response: {exc}") from exc
    return {
        "number": int(data["number"]),
        "url": data.get("html_url") or f"https://github.com/{repo}/issues/{data['number']}",
        "state": data.get("state", "open"),
        "created": True,
    }


def materialize(repo: str, epic_number: int) -> tuple[dict, list[tuple[Stage, dict]]]:
    issue = gh_json(
        "issue",
        "view",
        str(epic_number),
        "--repo",
        repo,
        "--json",
        "number,title,state,labels,comments,url",
    )
    if str(issue.get("state", "")).upper() != "OPEN":
        raise MaterializeError(f"Issue #{epic_number} is not open.")

    labels = [str(item.get("name", "")) for item in issue.get("labels", [])]
    if "factory:epic" not in labels:
        raise MaterializeError(
            f"Issue #{epic_number} is not labeled `factory:epic`. `/factory materialize` only works on epic issues."
        )
    state_labels = sorted(label for label in labels if label in STATE_LABELS)
    if state_labels:
        listed = ", ".join(f"`{label}`" for label in state_labels)
        raise MaterializeError(
            f"Epic #{epic_number} has factory state labels ({listed}); epics are containers, not implementation issues. Remove state labels from the epic and apply them to child issues instead."
        )

    raw_roadmap = latest_roadmap(issue.get("comments") or [])
    if not raw_roadmap:
        raise MaterializeError(
            f"No bot-authored roadmap comment with `{ROADMAP_MARKER}` was found on epic #{epic_number}. Comment `/factory roadmap`, review the posted roadmap, then comment `/factory materialize`."
        )

    roadmap, errors = parse_roadmap(raw_roadmap)
    if errors or roadmap is None:
        details = "\n".join(f"- {error}" for error in errors)
        raise MaterializeError(
            "The latest roadmap comment on the epic failed validation:\n\n"
            f"{details}\n\nComment `/factory roadmap` to regenerate it."
        )

    existing = existing_children(repo, epic_number)
    resolved: dict[int, int] = {
        stage_number: int(item["number"]) for stage_number, item in existing.items()
    }

    results: list[tuple[Stage, dict]] = []
    for stage in roadmap.stages:
        if stage.number in existing:
            item = existing[stage.number]
            entry = {
                "number": int(item["number"]),
                "url": item.get("url") or f"https://github.com/{repo}/issues/{item['number']}",
                "state": item.get("state", "OPEN"),
                "created": False,
            }
        else:
            entry = create_child_issue(
                repo,
                epic_number,
                str(issue.get("title", "")),
                stage,
                len(roadmap.stages),
                resolved,
            )
            resolved[stage.number] = entry["number"]
            print(f"Created issue #{entry['number']} for stage {stage.number}: {entry['url']}")
        results.append((stage, entry))
    return issue, results


def summary_comment(epic_number: int, results: list[tuple[Stage, dict]]) -> str:
    lines = [
        f"<!-- factory-materialized epic={epic_number} -->",
        "### Roadmap materialized",
        "",
    ]
    for stage, entry in results:
        closed = str(entry.get("state", "")).lower() == "closed"
        box = "x" if closed else " "
        status = "created" if entry["created"] else "existing"
        state = "closed" if closed else "open"
        lines.append(
            f"- [{box}] #{entry['number']} — Stage {stage.number}: {stage.title} ({status}, {state})"
        )
    lines.extend(
        [
            "",
            "No labels were applied to these child issues. Start a stage by applying `factory:intake` to its child issue; the usual Clarifier → Planner → Builder/Reviewer → human PR gate flow runs per child. Re-running `/factory materialize` is safe and reuses existing children.",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--epic", type=int, required=True)
    args = parser.parse_args()

    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if not repo:
        print("GITHUB_REPOSITORY is not set", file=sys.stderr)
        return 1

    try:
        issue, results = materialize(repo, args.epic)
    except Exception as exc:  # noqa: BLE001 - report actionable failures to the issue
        detail = str(exc).strip()[:4000]
        print(f"Roadmap materialization failed: {detail}", file=sys.stderr)
        body = "\n".join(
            [
                "### Roadmap materialization failed",
                "",
                detail,
                "",
                "### Needs human action",
                "",
                "1. Fix the problem above.",
                "2. Comment `/factory roadmap` to regenerate the roadmap, or `/factory materialize` to retry.",
                "   Retrying is idempotent: existing roadmap child issues for this epic are reused.",
                "",
            ]
        )
        try:
            post_issue_comment(repo, args.epic, body)
        except Exception as comment_exc:  # noqa: BLE001 - best effort
            print(f"Could not post failure comment: {comment_exc}", file=sys.stderr)
        return 1

    print(summary_comment(args.epic, results))
    post_issue_comment(repo, args.epic, summary_comment(args.epic, results))
    print(f"Materialized {len(results)} stage(s) for epic #{args.epic}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
