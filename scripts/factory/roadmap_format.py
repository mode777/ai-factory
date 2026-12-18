#!/usr/bin/env python3
"""Parse and validate factory epic roadmap comments.

A roadmap is a Markdown comment with a `## Summary` section and a `## Stages`
section. Each `### Stage N: <title>` heading under Stages defines exactly one
future child issue. The parser is shared by roadmap validation (before posting)
and roadmap materialization (creating child issues).
"""

from __future__ import annotations

import re
import textwrap
from dataclasses import dataclass

ROADMAP_MARKER = "<!-- factory-roadmap -->"
ROADMAP_CHILD_MARKER_TEMPLATE = "<!-- factory-roadmap-child epic={epic} stage={stage} -->"
ROADMAP_CHILD_MARKER_RE = re.compile(
    r"<!--\s*factory-roadmap-child epic=(\d+) stage=(\d+)\s*-->"
)

MIN_STAGES = 2
MAX_STAGES = 10
MAX_TITLE_LENGTH = 160

_H2_RE = re.compile(r"^##\s+(.+?)\s*$")
_STAGE_HEADING_RE = re.compile(r"^###\s+Stage\s+(\d+)\s*:\s*(.+?)\s*$")
_FIELD_RE = re.compile(r"^-\s+\*\*(.+?)\*\*\s*:?\s*(.*)$")
_PLACEHOLDER_VALUES = frozenset({"tbd", "todo", "n/a", "na", "none", "..."})
_FIELD_KEYS = {
    "outcome": "Outcome",
    "scope": "Scope",
    "acceptance criteria": "Acceptance criteria",
    "verification": "Verification",
    "depends on": "Depends on",
    "docs": "Docs",
}
_REQUIRED_FIELDS = (
    "Outcome",
    "Scope",
    "Acceptance criteria",
    "Verification",
    "Depends on",
    "Docs",
)


@dataclass(frozen=True)
class Stage:
    number: int
    title: str
    outcome: str
    scope: str
    acceptance: str
    verification: str
    depends_on: tuple[int, ...]
    docs: str


@dataclass(frozen=True)
class Roadmap:
    summary: str
    stages: tuple[Stage, ...]


def child_marker(epic_number: int, stage_number: int) -> str:
    return ROADMAP_CHILD_MARKER_TEMPLATE.format(
        epic=epic_number, stage=stage_number
    )


def strip_roadmap_marker(text: str) -> str:
    """Normalize newlines and remove the wrapper's leading roadmap marker."""
    lines = (
        text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff").splitlines()
    )
    while lines and (
        not lines[0].strip() or lines[0].strip() == ROADMAP_MARKER
    ):
        lines.pop(0)
    return "\n".join(lines).strip()


def _canonical_field(raw: str) -> str | None:
    key = re.sub(r"\s+", " ", raw.strip().rstrip(":").strip()).lower()
    return _FIELD_KEYS.get(key)


def _is_placeholder_line(line: str) -> bool:
    value = re.sub(r"^\s*(?:[-*]|\d+\.)\s+", "", line).strip()
    if not value:
        return True
    if value.startswith("<") and value.endswith(">"):
        return True
    if value.lower() in _PLACEHOLDER_VALUES:
        return True
    return re.fullmatch(r"[.…]+", value) is not None


def _has_content(text: str, *, allow_none: bool = False) -> bool:
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return False
    if allow_none:
        return True
    return any(not _is_placeholder_line(line) for line in lines)


def _normalize_block(parts: list[str]) -> str:
    """Turn a field's inline value plus nested lines into clean Markdown."""
    inline = parts[0].strip() if parts else ""
    rest = list(parts[1:])
    while rest and not rest[0].strip():
        rest.pop(0)
    while rest and not rest[-1].strip():
        rest.pop()
    block = textwrap.dedent("\n".join(rest)).strip() if rest else ""
    if inline and block:
        return f"{inline}\n{block}"
    return inline or block


def _normalize_scalar(parts: list[str]) -> str:
    chunks = [part.strip() for part in parts if part.strip()]
    return " ".join(" ".join(chunks).split())


def _parse_dependencies(text: str, stage_number: int, errors: list[str]) -> tuple[int, ...]:
    raw = text.strip().strip("`").strip()
    if not raw:
        errors.append(f"Stage {stage_number}: Depends on is empty; use 'none' or Stage numbers.")
        return ()
    if raw.lower() in {"none", "n/a", "na"}:
        return ()
    deps: list[int] = []
    for part in [item.strip() for item in raw.split(",") if item.strip()]:
        match = re.fullmatch(r"stage\s+(\d+)", part, re.IGNORECASE)
        if not match:
            errors.append(
                f"Stage {stage_number}: Depends on must be 'none' or a comma-separated list like 'Stage 1, Stage 2' (got {part!r})."
            )
            continue
        dep = int(match.group(1))
        if dep < 1 or dep >= stage_number:
            errors.append(
                f"Stage {stage_number}: dependency Stage {dep} must be an earlier stage."
            )
            continue
        if dep in deps:
            errors.append(f"Stage {stage_number}: duplicate dependency Stage {dep}.")
            continue
        deps.append(dep)
    return tuple(deps)


def parse_roadmap(text: str) -> tuple[Roadmap | None, list[str]]:
    """Parse a roadmap document. Returns (roadmap, errors); roadmap is None on errors."""
    body = strip_roadmap_marker(text)
    errors: list[str] = []
    if not body:
        return None, ["Roadmap is empty."]

    sections: list[tuple[str, list[str]]] = []
    current_name: str | None = None
    current_lines: list[str] = []
    for raw_line in body.splitlines():
        line = raw_line.rstrip()
        match = _H2_RE.match(line)
        if match:
            if current_name is not None:
                sections.append((current_name, current_lines))
            current_name = match.group(1).strip().lower()
            current_lines = []
        elif current_name is not None:
            current_lines.append(line)
    if current_name is not None:
        sections.append((current_name, current_lines))

    summary_sections = [lines for name, lines in sections if name == "summary"]
    stages_sections = [lines for name, lines in sections if name == "stages"]

    summary = ""
    if not summary_sections:
        errors.append("Missing required '## Summary' section.")
    elif len(summary_sections) > 1:
        errors.append("Duplicate '## Summary' sections found.")
    else:
        summary = "\n".join(line.strip() for line in summary_sections[0] if line.strip())
        if not _has_content(summary):
            errors.append("The '## Summary' section is empty or still a placeholder.")

    if not stages_sections:
        errors.append("Missing required '## Stages' section.")
        return None, errors
    if len(stages_sections) > 1:
        errors.append("Duplicate '## Stages' sections found.")
        return None, errors

    raw_stages: list[dict] = []
    current: dict | None = None
    current_field: str | None = None
    for raw_line in stages_sections[0]:
        line = raw_line.rstrip()
        if not line.strip():
            continue
        heading = _STAGE_HEADING_RE.match(line.strip())
        if heading:
            current = {
                "number": int(heading.group(1)),
                "title": heading.group(2).strip(),
                "fields": {},
            }
            raw_stages.append(current)
            current_field = None
            continue
        if current is None:
            errors.append(
                "The '## Stages' section has text before the first '### Stage N: <title>' heading."
            )
            continue
        field_match = _FIELD_RE.match(line)
        if field_match:
            key = _canonical_field(field_match.group(1))
            if key is None:
                errors.append(
                    f"Stage {current['number']}: unknown field '{field_match.group(1).strip()}'."
                )
                current_field = None
                continue
            if key in current["fields"]:
                errors.append(f"Stage {current['number']}: duplicate field '{key}'.")
                current_field = key
                continue
            value = field_match.group(2).rstrip()
            current["fields"][key] = [value] if value.strip() else [""]
            current_field = key
        elif current_field is None:
            errors.append(
                f"Stage {current['number']}: text outside a field: {line.strip()[:80]!r}."
            )
        else:
            current["fields"][current_field].append(line)

    if not raw_stages:
        errors.append("The '## Stages' section defines no stages.")
        return None, errors

    if not (MIN_STAGES <= len(raw_stages) <= MAX_STAGES):
        errors.append(
            f"Roadmap must define {MIN_STAGES}–{MAX_STAGES} stages; found {len(raw_stages)}."
        )

    stages: list[Stage] = []
    for index, item in enumerate(raw_stages, start=1):
        number = item["number"]
        title = item["title"]
        fields = item["fields"]

        if number != index:
            errors.append(
                f"Stage headings must be numbered sequentially from 1; expected Stage {index}, found Stage {number}."
            )
        if not title or _is_placeholder_line(title):
            errors.append(f"Stage {number}: title is empty or still a placeholder.")
        elif len(title) > MAX_TITLE_LENGTH:
            errors.append(
                f"Stage {number}: title is too long ({len(title)} chars; max {MAX_TITLE_LENGTH})."
            )

        values: dict[str, str] = {}
        for field in _REQUIRED_FIELDS:
            parts = fields.get(field)
            if parts is None:
                errors.append(f"Stage {number}: missing required field '{field}'.")
                values[field] = ""
                continue
            if field in {"Outcome", "Scope", "Depends on"}:
                values[field] = _normalize_scalar(parts)
            else:
                values[field] = _normalize_block(parts)
            if field == "Docs":
                if not values[field].strip():
                    errors.append(f"Stage {number}: Docs is empty; use 'none' if no docs change.")
            elif field == "Depends on":
                if not values[field].strip():
                    errors.append(
                        f"Stage {number}: Depends on is empty; use 'none' if it has no dependencies."
                    )
            elif not _has_content(values[field]):
                errors.append(
                    f"Stage {number}: '{field}' is empty or still a placeholder."
                )

        depends_on = _parse_dependencies(values.get("Depends on", ""), number, errors)

        stages.append(
            Stage(
                number=number,
                title=title,
                outcome=values.get("Outcome", ""),
                scope=values.get("Scope", ""),
                acceptance=values.get("Acceptance criteria", ""),
                verification=values.get("Verification", ""),
                depends_on=depends_on,
                docs=values.get("Docs", ""),
            )
        )

    if errors:
        return None, errors
    return Roadmap(summary=summary, stages=tuple(stages)), []


def render_dependencies(stage: Stage, resolved: dict[int, int]) -> str:
    if not stage.depends_on:
        return "None."
    lines = []
    for dependency in stage.depends_on:
        issue_number = resolved.get(dependency)
        suffix = f": #{issue_number}" if issue_number else ""
        lines.append(f"- Stage {dependency}{suffix}")
    return "\n".join(lines)


def render_child_body(
    epic_number: int,
    epic_title: str,
    stage: Stage,
    total_stages: int,
    resolved_dependencies: dict[int, int] | None = None,
) -> str:
    """Render the GitHub issue body for a materialized roadmap stage."""
    resolved = resolved_dependencies or {}
    docs = stage.docs.strip()
    if docs.lower() in {"none", "n/a", "na"}:
        docs = "None."
    lines = [
        child_marker(epic_number, stage.number),
        "",
        "## Parent epic",
        "",
        f"#{epic_number} — {epic_title} (stage {stage.number} of {total_stages})",
        "",
        "## Outcome",
        "",
        stage.outcome,
        "",
        "## Scope",
        "",
        stage.scope,
        "",
        "## Acceptance criteria",
        "",
        stage.acceptance,
        "",
        "## Verification",
        "",
        stage.verification,
        "",
        "## Dependencies",
        "",
        render_dependencies(stage, resolved),
        "",
        "## Docs",
        "",
        docs,
        "",
    ]
    return "\n".join(lines)
