#!/usr/bin/env python3
"""Validate a manual factory state-label change and enforce one state label."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

from state_machine import (
    ALLOWED_TRANSITIONS,
    STATE_LABELS,
    allowed_next,
    format_allowed,
    label_for,
    state_label_names,
    state_names,
    transition_allowed,
)


def gh_json(*args: str) -> dict:
    result = subprocess.run(
        ["gh", *args],
        check=True,
        text=True,
        capture_output=True,
    )
    return json.loads(result.stdout)


def issue_edit(repo: str, issue: int, add: list[str], remove: list[str]) -> None:
    cmd = ["gh", "issue", "edit", str(issue), "--repo", repo]
    for label in add:
        cmd.extend(["--add-label", label])
    for label in remove:
        cmd.extend(["--remove-label", label])
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)


def comment(repo: str, issue: int, body: str) -> None:
    subprocess.run(
        ["gh", "issue", "comment", str(issue), "--repo", repo, "--body", body],
        check=True,
        stdout=subprocess.DEVNULL,
    )


def reject(repo: str, issue: int, applied_label: str, reason: str) -> None:
    issue_edit(repo, issue, add=[], remove=[applied_label])
    comment(
        repo,
        issue,
        "\n".join(
            [
                "### Factory state change rejected",
                "",
                reason,
                "",
                "No state change was applied. Keep only one `factory:<state>` label and use the allowed next transition or the matching `/factory ...` command.",
            ]
        ),
    )
    print(f"Rejected {applied_label} on issue #{issue}: {reason}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--issue", type=int, required=True)
    parser.add_argument("--label", required=True)
    args = parser.parse_args()

    repo = os.environ.get("GITHUB_REPOSITORY")
    if not repo:
        print("GITHUB_REPOSITORY is not set", file=sys.stderr)
        return 1

    target = STATE_LABELS.get(args.label)
    if target is None:
        print(f"Ignoring non-state label {args.label}.")
        return 0

    issue = gh_json(
        "issue",
        "view",
        str(args.issue),
        "--repo",
        repo,
        "--json",
        "state,labels",
    )
    if issue.get("state") != "OPEN":
        print(f"Issue #{args.issue} is {issue.get('state')}; skipping state guard.")
        return 0

    labels = [item["name"] for item in issue.get("labels", [])]
    if args.label not in labels:
        print(f"Label {args.label} is no longer present; nothing to validate.")
        return 0

    states = state_names(labels)
    if target not in states:
        print(f"Label {args.label} disappeared during validation; skipping.")
        return 0

    others = [state for state in states if state != target]
    if not others:
        if transition_allowed(None, target):
            print(f"Accepted initial state {label_for(target)}.")
            return 0
        reject(
            repo,
            args.issue,
            args.label,
            f"The first factory state must be {format_allowed(ALLOWED_TRANSITIONS[None])}; `{args.label}` cannot be applied without an existing state.",
        )
        return 0

    if len(others) > 1:
        reject(
            repo,
            args.issue,
            args.label,
            "This issue already has multiple factory state labels: "
            + format_allowed(others)
            + ". Leave exactly one existing state label before applying a transition.",
        )
        return 0

    current = others[0]
    if not transition_allowed(current, target):
        reject(
            repo,
            args.issue,
            args.label,
            f"Cannot move from `{label_for(current)}` to `{args.label}`. Allowed next state(s) from `{label_for(current)}`: {format_allowed(allowed_next(current))}.",
        )
        return 0

    # Keep the valid new state and remove the previous state label so exactly one
    # state label remains.
    other_labels = [label for label in state_label_names(labels) if label != args.label]
    issue_edit(repo, args.issue, add=[], remove=other_labels)
    print(
        f"Normalized issue #{args.issue} state: {label_for(current)} -> {args.label}."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
