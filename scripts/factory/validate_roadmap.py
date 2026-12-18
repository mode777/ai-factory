#!/usr/bin/env python3
"""Validate a roadmap draft before the workflow posts it on an epic issue."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from roadmap_format import parse_roadmap


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", help="Markdown file containing the roadmap planner output")
    args = parser.parse_args()

    text = Path(args.path).read_text(encoding="utf-8", errors="replace")
    roadmap, errors = parse_roadmap(text)
    if errors or roadmap is None:
        print("Roadmap validation failed:", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 1
    print(f"Roadmap validation passed: {len(roadmap.stages)} stages.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
