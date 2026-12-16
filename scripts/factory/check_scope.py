#!/usr/bin/env python3
"""Enforce per-role file scope before a factory wrapper commits changes."""

from __future__ import annotations

import argparse
import subprocess
import sys


def run_git(*args: str) -> list[str]:
    result = subprocess.run(
        ["git", *args],
        text=True,
        capture_output=True,
    )
    if result.returncode != 0:
        raise SystemExit(result.stderr.strip() or f"git {' '.join(args)} failed")
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def changed_files(against: str | None) -> set[str]:
    if against:
        return set(run_git("diff", "--name-only", f"{against}...HEAD"))
    files: set[str] = set()
    for args in (
        ("diff", "--name-only"),
        ("diff", "--cached", "--name-only"),
        ("ls-files", "--others", "--exclude-standard"),
    ):
        files.update(run_git(*args))
    return files


def allowed(role: str, change_id: str, path: str) -> bool:
    if role == "planner":
        return path.startswith(f"openspec/changes/{change_id}/")

    if role == "archivist":
        return (
            path.startswith("openspec/specs/")
            or path.startswith("openspec/changes/archive/")
            or path.startswith(f"openspec/changes/{change_id}/")
        )

    if role == "builder":
        if path.startswith(
            (
                ".github/",
                ".opencode/",
                ".agents/",
                "scripts/factory/",
                "openspec/specs/",
            )
        ):
            return False
        if path == "openspec/config.yaml":
            return False
        if path.startswith("openspec/changes/") and not path.startswith(
            f"openspec/changes/{change_id}/"
        ):
            return False
        return True

    raise SystemExit(f"Unknown role: {role}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--role", required=True, choices=["planner", "builder", "archivist"])
    parser.add_argument("--change-id", required=True)
    parser.add_argument("--against", help="Optional base ref, e.g. origin/main, to check committed PR changes")
    args = parser.parse_args()

    files = sorted(changed_files(args.against))
    if not files:
        print("No changed files.")
        return 0

    print("Changed files:")
    for path in files:
        print(f"  {path}")

    violations = [path for path in files if not allowed(args.role, args.change_id, path)]
    if violations:
        print(f"\nOut-of-scope changes for role {args.role}:", file=sys.stderr)
        for path in violations:
            print(f"  {path}", file=sys.stderr)
        return 1

    print(f"Scope check passed for role {args.role}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
