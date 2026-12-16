#!/usr/bin/env python3
"""Post a commit status context for a factory gate."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--state", required=True, choices=["success", "failure", "pending"])
    parser.add_argument("--context", default="factory/gate")
    parser.add_argument("--description", required=True)
    parser.add_argument("--target-url", default="")
    args = parser.parse_args()

    repo = os.environ.get("GITHUB_REPOSITORY")
    if not repo:
        print("GITHUB_REPOSITORY is not set", file=sys.stderr)
        return 1

    cmd = [
        "gh",
        "api",
        "-X",
        "POST",
        f"repos/{repo}/statuses/{args.sha}",
        "-f",
        f"state={args.state}",
        "-f",
        f"context={args.context}",
        "-f",
        f"description={args.description[:140]}",
    ]
    if args.target_url:
        cmd.extend(["-f", f"target_url={args.target_url}"])

    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
    print(f"Posted {args.context}={args.state} on {args.sha}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
