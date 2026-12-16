#!/usr/bin/env python3
"""Set the exclusive factory state label on a GitHub issue."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

STATES = [
    "intake",
    "needs-info",
    "ready",
    "spec",
    "spec-review",
    "spec-change",
    "build",
    "verify",
    "review",
    "archive",
    "blocked",
    "done",
]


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
    target = f"factory:{args.state}"
    remove = [label for label in labels if label.startswith("factory:") and label != target]

    cmd = [
        "gh",
        "issue",
        "edit",
        str(args.issue),
        "--repo",
        repo,
        "--add-label",
        target,
    ]
    for label in remove:
        cmd.extend(["--remove-label", label])

    subprocess.run(cmd, check=True)
    print(f"Set issue #{args.issue} state to {target}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
