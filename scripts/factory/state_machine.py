#!/usr/bin/env python3
"""Single source of truth for the factory issue state machine."""

from __future__ import annotations

from typing import Iterable

STATES = (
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
)

STATE_LABELS = {f"factory:{state}": state for state in STATES}
NON_STATE_LABELS = frozenset({"factory:retrospective"})

# Legal forwards and recovery transitions. Repeating an active state is allowed
# so idempotent automation can reassert it; done is terminal.
ALLOWED_TRANSITIONS: dict[str | None, frozenset[str]] = {
    None: frozenset({"intake"}),
    "intake": frozenset({"intake", "needs-info", "ready", "spec", "blocked"}),
    "needs-info": frozenset({"intake", "needs-info", "ready", "spec", "blocked"}),
    "ready": frozenset({"ready", "spec", "blocked"}),
    "spec": frozenset({"spec", "spec-review", "spec-change", "blocked"}),
    "spec-review": frozenset({"spec-review", "build", "spec-change", "blocked"}),
    "spec-change": frozenset({"spec", "spec-change", "blocked"}),
    "build": frozenset({"build", "review", "spec-change", "blocked"}),
    "verify": frozenset({"verify", "build", "review", "spec-change", "blocked"}),
    "review": frozenset({"review", "archive", "build", "spec-change", "blocked"}),
    "archive": frozenset({"archive", "done", "blocked"}),
    "blocked": frozenset(
        {"blocked", "intake", "needs-info", "ready", "spec", "build", "archive"}
    ),
    "done": frozenset(),
}


def label_for(state: str) -> str:
    return f"factory:{state}"


def state_names(labels: Iterable[str]) -> list[str]:
    return [STATE_LABELS[label] for label in labels if label in STATE_LABELS]


def state_label_names(labels: Iterable[str]) -> list[str]:
    return [label for label in labels if label in STATE_LABELS]


def transition_allowed(current: str | None, target: str) -> bool:
    return target in ALLOWED_TRANSITIONS.get(current, frozenset())


def allowed_next(current: str | None) -> list[str]:
    return sorted(ALLOWED_TRANSITIONS.get(current, frozenset()))


def format_allowed(states: Iterable[str]) -> str:
    names = [label_for(state) for state in states]
    return ", ".join(f"`{name}`" for name in names) if names else "none"
