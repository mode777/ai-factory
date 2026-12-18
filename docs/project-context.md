# Project context

This repository uses the lightweight GitHub AI factory (from the `ai-factory`
template). Issues are clarified, planned in an issue comment, implemented,
reviewed automatically, and gated by human PR approval.

Replace this section with project-specific context so Clarifier, Planner, Builder,
and Reviewer understand the codebase, conventions, and test commands.

## Project

Describe what the project does, its users, and its scope boundaries.

## Stack and layout

- Languages, frameworks, build commands, and repository layout.
- Living requirements docs live in `docs/requirements/`.
- Architecture docs live in `docs/architecture.md`.
- Deterministic project checks live in `scripts/factory/checks.sh`.
- E2E checks live in `scripts/factory/e2e.sh` and run automatically after checks pass.
- Project post-merge actions (for example dispatching a deploy workflow) live in
  `scripts/factory/post_merge.sh`.
- Hook contracts are documented in `docs/factory-hooks.md`.

## Conventions and boundaries

- Project-specific coding conventions, compatibility guarantees, and safety rules.
- Validation/error-handling expectations and forbidden changes.
- Never weaken or remove existing tests.

## Factory files

Factory files live in `.github/`, `.opencode/`, and `scripts/factory/`.
Implementation changes must not modify them unless the human-authored issue
explicitly asks to change the factory itself.
