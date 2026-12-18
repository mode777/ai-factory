# Factory hook scripts

Project-specific behavior lives in three hook scripts under `scripts/factory/`.
The generic factory workflows call these scripts so project tests, E2E checks,
and post-merge deployment actions do not leak into the reusable factory core.

Hooks are trusted maintainer code. Builder agents cannot modify anything under
`scripts/factory/` (`check_scope.py` rejects it); changing a hook is a human or
factory-maintainer change.

## Hooks at a glance

| Hook | Called by | When it runs | On failure |
|---|---|---|---|
| `scripts/factory/checks.sh` | `Factory / PR Check`, `build_loop.py`, Builder prompt | Every implementation attempt and human PR update | Fails the gate; Builder is retried with the check output |
| `scripts/factory/e2e.sh` | `build_loop.py` | Automatically after `checks.sh` passes on a conflict-free branch, before Reviewer and human review | Builder is retried with the E2E output; E2E status is marked failed; review is not requested |
| `scripts/factory/post_merge.sh` | `Factory / Auto Merge` | After an approved factory PR is merged, its branch deleted, and the issue finalized | Logged as a warning; merge and finalization are not rolled back |

## General rules for all hooks

- Run from the repository root with the wrapper's environment.
- Be non-interactive and safe to rerun.
- Exit `0` on success and non-zero on failure.
- Write diagnostics to stdout/stderr; output is captured and included in Builder
  retry feedback or workflow logs. Keep output concise and never print secrets.
- Do not create or commit tracked artifacts. Generated files must be ignored or
  cleaned up by the script/workflow.
- Keep them fast enough for repeated CI runs. Install required tools/browsers in
  the project's factory workflows rather than downloading them on every run.
- `checks.sh` and `e2e.sh` run in wrapper steps that have repository credentials
  in the environment, but they should only validate and exit; they must not
  mutate GitHub state. Only `post_merge.sh` is intended to dispatch follow-up
  workflows.
- Treat checked-out code, dependency output, and test fixtures as untrusted;
  hooks are maintained by humans, not generated from issue text.

## `scripts/factory/checks.sh`

The single source of truth for deterministic project checks such as tests,
lint, typecheck, and build.

- Run by the PR gate (`factory-pr-check.yml`), the Builder/Reviewer loop
  (`build_loop.py`), and the Builder agent prompt.
- Called with no arguments.
- Example commands: `npm test`, `npm run lint`, `npm run typecheck`,
  `npm run build`. The `ai-factory` template auto-detects `npm test` and
  `npm run lint` when present; replace or extend for the project's stack.
- Keep it deterministic and fast; do not run E2E here—use `e2e.sh`.
- E2E checks are intentionally excluded from `scripts/factory/checks.sh` so
  E2E only runs after fast checks pass.

## `scripts/factory/e2e.sh`

Project-specific end-to-end checks, run automatically by `build_loop.py` after
`checks.sh` passes on a conflict-free branch.

- Called with no arguments, between deterministic checks and automated Reviewer.
- Example: `npm run e2e` (Playwright). The `ai-factory` template auto-detects
  an npm `e2e` script and skips cleanly when none is configured.
- Required browser/runtime dependencies must be installed by the factory
  workflows before `build_loop.py` runs. For Playwright projects, install
  Chromium in the factory build and issue-event build jobs.
- On success, `build_loop.py` publishes the E2E commit status
  (`Playwright E2E` by default, override with `FACTORY_E2E_CONTEXT`). On failure
  it publishes a failed E2E status and retries Builder automatically; human
  review is only requested after E2E passes.
- Do not modify GitHub state from this hook.

## `scripts/factory/post_merge.sh`

Project-specific post-merge follow-up for PRs merged by `Factory / Auto Merge`.

- Called with the merged PR number as `$1`, after merge, branch deletion, and
  issue finalization.
- Runs on a checkout of the default branch with `GITHUB_REPOSITORY` and
  `GH_TOKEN` available and workflow `actions: write` permission.
- `GITHUB_TOKEN`-created merge commits do not trigger new `push` workflows, so
  this hook is where a project dispatches project-specific deployment or
  post-merge workflows, for example:
  `gh workflow run deploy.yml --repo "$GITHUB_REPOSITORY" --ref main`.
- The generic `Factory / Auto Merge` workflow dispatches the generic
  `Factory / Sync Conflicts` workflow itself; project-specific deploy
  pipelines belong in `post_merge.sh`, not in the generic factory workflow.
- The hook must be safe if a referenced workflow is absent or already running;
  use `gh workflow run` and let errors be logged. A hook failure is reported as
  a warning and does not undo the merge.
- The `ai-factory` template ships a no-op `post_merge.sh`; replacing it with a
  project-specific hook keeps the factory itself reusable.

## Adding or changing hooks

When adding the factory to a project or customizing a project:

1. Implement or update `checks.sh`, `e2e.sh`, and `post_merge.sh` under
   `scripts/factory/`.
2. Install project-specific dependencies (for example browsers for Playwright)
   in `factory-build.yml`, `factory-issue.yml`, and `factory-pr-check.yml` as
   needed.
3. Ensure `check_scope.py` continues to block Builder changes to
   `scripts/factory/`; hooks are human-maintained.
4. Update `docs/project-context.md` and project requirements/architecture docs
   so agents know the project commands and hook behavior.
5. Run the hook manually and through a factory test issue/PR before relying on
   automation.

See the root `README.md` for the overall factory flow and `docs/project-context.md`
for project-specific commands and conventions.
