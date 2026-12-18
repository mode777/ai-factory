#!/usr/bin/env python3
"""Validate a factory plan comment before it is posted."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

IMPLEMENTATION_HEADING = "## Implementation plan"
OPTIONAL_HEADINGS = (
    "## Requirements to change",
    "## Acceptance criteria",
    "## Test cases",
    "## Architectural changes to document",
)


def section_body(lines: list[str], heading: str) -> str | None:
    """Return the text under a heading, or None if the heading is absent."""
    start = None
    for index, line in enumerate(lines):
        if line.strip() == heading:
            start = index + 1
            break
    if start is None:
        return None
    body: list[str] = []
    for line in lines[start:]:
        if re.match(r"^#{1,2}\s+", line.strip()):
            break
        body.append(line)
    return "\n".join(body).strip()


def is_placeholder(text: str) -> bool:
    value = re.sub(r"^[-*]\s+(?:\[[ xX]\]\s+)?|\d+\.\s+", "", text).strip()
    return not value or re.fullmatch(r"[.…]+", value) is not None


def has_list_item(body: str) -> bool:
    return any(
        re.match(r"^\s*(?:[-*]|\d+\.)\s+\S", line) and not is_placeholder(line.strip())
        for line in body.splitlines()
    )


def has_content(body: str) -> bool:
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    return any(not is_placeholder(line) for line in lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", help="Markdown file containing the planner output")
    args = parser.parse_args()

    text = Path(args.path).read_text(encoding="utf-8", errors="replace").strip()
    if not text:
        print("Plan is empty.", file=sys.stderr)
        return 1

    lines = text.splitlines()
    mistakes: list[str] = []

    implementation = section_body(lines, IMPLEMENTATION_HEADING)
    if implementation is None:
        mistakes.append(f"missing required heading: {IMPLEMENTATION_HEADING}")
    elif not has_list_item(implementation):
        mistakes.append(f"{IMPLEMENTATION_HEADING} must contain at least one plan step")

    for heading in OPTIONAL_HEADINGS:
        body = section_body(lines, heading)
        if body is not None and not has_content(body):
            mistakes.append(f"{heading} is present but empty; omit it or add concise content")

    if mistakes:
        for mistake in mistakes:
            print(f"Plan validation failed: {mistake}", file=sys.stderr)
        return 1

    print("Plan validation passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
