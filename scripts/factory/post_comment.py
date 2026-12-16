#!/usr/bin/env python3
"""Post a truncated Markdown comment to a GitHub issue or pull request."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

MAX_COMMENT = 60000


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--issue", type=int)
    target.add_argument("--pr", type=int)
    parser.add_argument("--body-file", required=True)
    args = parser.parse_args()

    repo = os.environ.get("GITHUB_REPOSITORY")
    if not repo:
        print("GITHUB_REPOSITORY is not set", file=sys.stderr)
        return 1

    source = Path(args.body_file)
    body = source.read_text(encoding="utf-8", errors="replace").strip()
    if not body:
        body = "_No output was produced._"
    if len(body) > MAX_COMMENT:
        body = body[:MAX_COMMENT] + "\n\n_Comment truncated; see the workflow run for full output._"

    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".md", delete=False) as handle:
        handle.write(body)
        temp_path = handle.name

    try:
        if args.issue is not None:
            cmd = [
                "gh",
                "issue",
                "comment",
                str(args.issue),
                "--repo",
                repo,
                "--body-file",
                temp_path,
            ]
        else:
            cmd = [
                "gh",
                "pr",
                "comment",
                str(args.pr),
                "--repo",
                repo,
                "--body-file",
                temp_path,
            ]
        subprocess.run(cmd, check=True)
    finally:
        try:
            os.unlink(temp_path)
        except OSError:
            pass

    print(f"Posted comment to {'issue' if args.issue else 'PR'} #{args.issue or args.pr}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
