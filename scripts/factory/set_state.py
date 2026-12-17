#!/usr/bin/env python3
"""Set and validate the exclusive factory state label on a GitHub issue."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

from state_machine import (
    STATES,
    allowed_next,
    format_allowed,
    label_for,
    state_names,
    state_label_names,
    transition_allowed,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--issue", type=int, required=True)
    parser.add_argument("--state", required=True, choices=STATES)
    args = parser.parse_args()

    repo = os.environ.get("GITHUB_REPOSITORY")
    if not repo:
        print("GITHUB_REPOSITORY is not set", file=sys.stderr)
        return 1

    current = subprocess.run(
        [
            "gh",
            "issue",
            "view",
            str(args.issue),
            "--repo",
            repo,
            "--json",
            "labels",
        ],
        check=True,
        text=True,
        capture_output=True,
    )
    labels = [item["name"] for item in json.loads(current.stdout).get("labels", [])]
    states = state_names(labels)
    target = args.state

    if len(states) > 1:
        # Allow automation to recover a transient manual normalization only when
        # every current state can legally transition to the target.
        if all(transition_allowed(state, target) for state in states):
            pass
        else:
            print(
                f"Issue #{args.issue} has multiple factory state labels: "
                + format_allowed(states)
                + ". Resolve to one valid state before automating.",
                file=sys.stderr,
            )
            return 1
    else:
        current_state = states[0] if states else None
        if not transition_allowed(current_state, target):
            if current_state is None:
                reason = f"no state set; first state must be {format_allowed(allowed_next(None))}"
            else:
                reason = (
                    f"cannot move from `{label_for(current_state)}` to `{label_for(target)}`; "
                    f"allowed next: {format_allowed(allowed_next(current_state))}"
                )
            print(f"Refusing state change on issue #{args.issue}: {reason}.", file=sys.stderr)
            return 1
        if current_state == target:
            print(f"Issue #{args.issue} is already in state {label_for(target)}.")
            return 0

    remove = [
        label for label in state_label_names(labels) if label != label_for(target)
    ]
    cmd = [
        "gh",
        "issue",
        "edit",
        str(args.issue),
        "--repo",
        repo,
        "--add-label",
        label_for(target),
    ]
    for label in remove:
        cmd.extend(["--remove-label", label])

    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
    print(f"Set issue #{args.issue} state to {label_for(target)}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
