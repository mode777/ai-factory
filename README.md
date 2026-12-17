# ai-factory

A reusable **lightweight GitHub-native AI software factory** built from GitHub primitives and OpenSpec. Use this repository as a template for new projects, or copy its files into an existing repository.

- **Intake and Q&A:** simple editable GitHub issue templates and issue comments
- **Intent:** [OpenSpec](https://openspec.dev) changes (`openspec/changes/<change-id>/`)
- **Gates:** Pull requests, required checks, branch protection, human approvals
- **Roles:** GitHub Actions workflows driving custom OpenCode agents with OpenCode Go

For a full worked example (the factory applied to a small todo app), see [mode777/ai-sandbox](https://github.com/mode777/ai-sandbox).

## Quickstart (new repository)

1. Click **Use this template → Create a new repository** on GitHub (or create a fork/private copy).
2. Clone your new repository and check that `OPENCODE_API_KEY` is set as an Actions secret:

   ```bash
   gh secret set OPENCODE_API_KEY --repo OWNER/REPO
   ```

3. Run the repository setup script to create the `factory:*` labels and optionally protect `main`:

   ```bash
   scripts/factory/setup-repo.sh --protect
   ```

   Optional: allow additional maintainers to trigger workflows (comma-separated logins, no spaces). The repository owner is always allowed:

   ```bash
   gh variable set FACTORY_APPROVERS --repo OWNER/REPO --body "alice,bob"
   ```

4. Configure project checks in `scripts/factory/checks.sh` (see below) and project context in `openspec/config.yaml`.
5. Open an issue with the **Factory feature request** or **Factory bug report** form. Opening an issue triggers nothing. A maintainer reviews the issue and applies the `factory:intake` label; only then does the Clarifier run.

### Adding the factory to an existing repository

The factory is namespaced so it can coexist with an existing project: copy these paths into the target repository, then run `scripts/factory/setup-repo.sh`:

```text
.github/ISSUE_TEMPLATE/      # feature.md, bug.md, question.md, config.yml
.github/workflows/factory-*.yml
.opencode/agents/factory-*.md
.agents/skills/
openspec/                    # skeleton: config.yaml, specs/, changes/archive/
scripts/factory/
```

Then replace the project-specific placeholders in `openspec/config.yaml` and `scripts/factory/checks.sh`. Review the workflows for assumptions your repo does not meet (base branch `main`, Node.js 24 for the OpenCode/OpenSpec CLIs, `OPENCODE_API_KEY` secret).

## Configure project checks

`scripts/factory/checks.sh` is the single source of truth for deterministic checks (tests, lint, typecheck). It is run by:

- the PR gate (`factory-pr-check.yml`),
- the Builder/Verifier loop (`scripts/factory/build_loop.py`), and
- the Builder and Verifier agents (via their prompts).

Keep it fast, non-interactive, and safe to rerun. Agents are blocked from editing it, so a human must approve changes to the checks. By default it runs `npm test` and `npm run lint` when those scripts exist in `package.json`; add your project's commands for other languages instead.

The PR check and build workflows install npm dependencies automatically when `package-lock.json` or `package.json` exists at the repository root. Adjust the "Install project dependencies" steps for other package managers.

`openspec/config.yaml` holds project context and OpenSpec rules used when planning and implementing changes. Main specs live under `openspec/specs/`.

## How the factory flows

```text
Issue template (no auto label; no workflow runs)
        │
        ▼
Maintainer reviews issue and applies factory:intake
        │  (actor must be repo owner or listed in FACTORY_APPROVERS)
        ▼
Clarifier ── questions ──► issue comment + factory:needs-info
        │                    human replies, then /factory clarify or /factory ready
        │ clear
        ▼
Planner ──► OpenSpec change on factory/spec/issue-<n> branch
        │   opens Spec PR (Refs #n) ──► factory:spec-review
        ▼
GATE 1: Spec PR
   required: factory/gate success + human approval + merge
        ▼
Builder + Verifier loop (up to 3 attempts)
   Builder implements tasks on factory/impl/issue-<n>
   Branch syncs latest main; Builder resolves merge conflicts when possible
   Deterministic checks + independent Verifier run in fresh sessions
   opens Implementation PR (Refs #n) once changes exist
        │
        ├─ verification fails ──► Builder fixes from feedback, verifier reruns
        └─ verification passes ──► issue factory:review + factory/gate success
        ▼
GATE 2: Implementation PR
   required: factory/gate success + human approval + merge
   merge starts archive; issue stays open
        ▼
Archivist ──► openspec archive <change-id> -y on factory/archive/issue-<n>
        │   opens Archive PR (Refs #n) ──► factory:archive
        ▼
GATE 3: Archive PR
   required: factory/gate success + human approval + merge
        ▼
Finalize ──► comment + factory:done + close issue
```

Issue closing happens only after archive succeeds: PRs use `Refs #n` instead of `Closes #n` so implementation merges do not close issues early, blocked issues remain open with recovery guidance, and `Factory / Finalize` closes the issue after the Archive PR merges.

Every blocked issue/PR comment includes a **Needs human action** section with the cause, relevant links, and exact recovery commands. When a Spec, Implementation, or Archive PR is ready, the factory posts an explicit approval-and-merge checklist naming the `factory/gate` requirement. Blocked implementation issues can be retried with `/factory build`; blocked archive issues can be retried with `/factory archive`, which attempts an automatic repair of the active OpenSpec change before rerunning deterministic validation and archiving.

`Factory / Weekly Retrospective` runs every Monday at 07:00 UTC (and on manual dispatch, optionally with `dry_run=true`). It collects issues updated in the last 7 days, feeds a bounded digest to the read-only Retrospective agent, and opens one `factory:retrospective` issue with concrete AI-factory improvement suggestions. When no issues were handled in the window, it exits without posting anything.

Implementation branches merge the latest `main` before verification. Merge conflicts are left for the Builder to resolve while preserving both changes, then checks and verification rerun. If `main` advances while an implementation PR is open, `Factory / Sync Conflicts` detects conflicted implementation PRs and automatically starts a Builder retry; conflicting archive PRs are rebuilt from latest `main` through `Factory / Archive`. If automatic resolution fails after 3 attempts, the issue is labeled `factory:blocked` with clear next steps; commenting `/factory build` on the issue or PR retries the existing branch. Spec branches are rebased onto latest `main` before pushing.

## Roles

Role behavior lives in `.opencode/agents/factory-*.md`; OpenSpec skills live in `.agents/skills/` and are committed to the repo.

| Role | Workflow | Responsibility | Can write |
|---|---|---|---|
| **Clarifier** | `Factory / Clarify` | Ask only blocking issue questions, record assumptions | Issue comments/labels only (agent is read-only) |
| **Planner** | `Factory / Spec` | Create the OpenSpec proposal, delta specs, design, and tasks | Only `openspec/changes/<change-id>/` (validated by wrapper) |
| **Builder** | `Factory / Build and Verify` | Implement OpenSpec tasks, sync latest `main` and resolve merge conflicts, check off tasks, run project checks | Application/tests and task checkboxes; factory files are blocked |
| **Verifier** | `Factory / Build and Verify` | Fresh independent session: run checks/OpenSpec validation and check every scenario | None (wrapper resets any test artifacts) |
| **Reviewer** | `Factory / Reviewer` | Advisory review of a PR, triggered by `/factory review` on the PR | PR comment only |
| **Archivist** | `Factory / Archive` | Workflow runs `openspec archive` deterministically; agent verifies/summarizes | None (agent is read-only; wrapper moves specs/archive via CLI) |
| **Repair** | `Factory / Archive` | When archive validation fails, repair the active OpenSpec change artifacts so deterministic archive can succeed | Only `openspec/changes/<change-id>/` (validated by wrapper) |
| **Retrospective** | `Factory / Weekly Retrospective` | Review issues handled in the last 7 days and propose concrete AI-factory improvements | None (agent is read-only; wrapper posts a new issue) |
| **Human maintainer** | GitHub UI / `gh` | Answer questions, approve intent, review code, approve/merge PRs | Everything — the final gate |

## Issue commands and labels

| Trigger | Effect |
|---|---|
| Issue form submitted | Nothing runs and no factory label is applied; maintainer review required |
| Maintainer applies `factory:intake` | Approved actor check passes; Clarifier runs |
| `/factory clarify` (approved actor) | Re-run Clarifier while in `intake`, `needs-info`, or `blocked` |
| `/factory ready` or `factory:ready` label (approved actor) | Start Planner and open the Spec PR |
| `/factory build` on an issue or implementation PR (approved actor) | Retry the existing implementation branch when the issue is `factory:blocked` or `factory:review`; syncs `main`, resolves conflicts, and reruns checks/Verifier |
| `/factory archive` on an issue (approved actor) | Retry archiving when the issue is `factory:blocked` or `factory:archive`; attempts automatic repair of the active OpenSpec change before rerunning validation/archive |
| `/factory review` on a PR (approved actor) | Run the advisory Reviewer |
| Issue label `factory:blocked` | Automation stops and posts a **Needs human action** comment; use `/factory clarify` or `/factory ready` for planning blockers, or `/factory build` for implementation blockers |

Triggering roles also require the event sender to be the repository owner or listed in the optional `FACTORY_APPROVERS` repository Actions variable (comma-separated logins, no spaces). GitHub permits users with triage or higher to apply labels; the workflow actor check narrows triggering to the allowlist.

Exclusive issue state labels: `factory:intake`, `factory:needs-info`, `factory:ready`, `factory:spec`, `factory:spec-review`, `factory:spec-change`, `factory:build`, `factory:verify`, `factory:review`, `factory:archive`, `factory:blocked`, `factory:done`.

States and legal transitions are defined once in `scripts/factory/state_machine.py`. `set_state.py` validates automation transitions and keeps one state label; `Factory / State Guard` validates manual state-label changes, removes illegal or duplicate state labels, and comments with the allowed next states.

The weekly retrospective labels its generated issue `factory:retrospective` and excludes those issues from future digests to avoid feedback loops. `factory:retrospective` is a non-state label and is preserved by state changes.

## Workflows

| Workflow | Trigger | Purpose |
|---|---|---|
| `.github/workflows/factory-clarify.yml` | Maintainer applies `factory:intake`, `/factory clarify` | Clarifier comment and `needs-info` state |
| `.github/workflows/factory-state-guard.yml` | Manual `factory:*` state label applied | Enforce one state label and legal transitions; reject invalid changes with guidance |
| `.github/workflows/factory-spec.yml` | `factory:ready` label, `/factory ready` | Planner -> OpenSpec change -> Spec PR + `factory/gate` |
| `.github/workflows/factory-build.yml` | Merged `factory/spec/issue-*` PR, `/factory build`, or manual dispatch | Builder/Verifier loop (syncs `main`, resolves conflicts) -> Implementation PR |
| `.github/workflows/factory-sync-conflicts.yml` | Push to `main`, manual dispatch | Detect conflicting open implementation and archive PRs and automatically start a Builder or Archive retry |
| `.github/workflows/factory-archive.yml` | Merged `factory/impl/issue-*` PR (or manual dispatch) | Archivist -> Archive PR; auto-repairs change artifacts if archive validation fails |
| `.github/workflows/factory-archive-command.yml` | `/factory archive` on an issue | Dispatch an archive retry for a blocked/archive-state issue |
| `.github/workflows/factory-finalize.yml` | Merged `factory/archive/issue-*` PR | Mark issue `factory:done` and close it after the Archive PR merges |
| `.github/workflows/factory-pr-check.yml` | Human PR updates (`synchronize`/`ready_for_review`), manual dispatch | Deterministic checks + publish `factory/gate` status on human pushes |
| `.github/workflows/factory-reviewer.yml` | `/factory review` on a PR | Advisory Reviewer comment |
| `.github/workflows/factory-retrospective.yml` | Weekly schedule (Monday 07:00 UTC), manual dispatch (`dry_run` supported) | Feed issues handled in the last 7 days to OpenCode and open a `factory:retrospective` issue with AI-factory improvements; post nothing when no issues were handled |

All CLIs are pinned: `@opencode/cli@2.5.1`, `@fission-ai/openspec@2.4.1`, and `@opencode/cli` runs the model `opencode-go/deepseek-v4.1-flash` (DeepSeek V4.1 Flash 1214). The `OPENCODE_API_KEY` repository secret is required.

## Repository setup details

The setup script creates/updates all `factory:*` labels and, with `--protect`, protects `main` with a required PR review and the `factory/gate` status check:

```bash
scripts/factory/setup-repo.sh --protect
```

It also enables Actions pull request creation (workflows keep explicit minimal permissions; the repo default stays read-only). `main` protection requires a pull request, one approving review, and `factory/gate`. `enforce_admins` is left off by default so an owner can recover from a configuration mistake; enable it for a real team.

> **GitHub Free note:** native classic branch protection and repository rulesets are not available for private repositories on GitHub Free (`setup-repo.sh --protect` prints a warning and leaves labels intact). The gates are still published as `factory/gate` commit statuses and workflows enforce scope, verification, and PR flow, but the owner can technically merge anyway. Use a GitHub Pro/Team private repository (or a public repository where appropriate) for hard branch enforcement.

### How the gate status works without a GitHub App

The factory intentionally works with the built-in `GITHUB_TOKEN`:

- Bot-created branches and PRs do not trigger new `pull_request` workflows when `GITHUB_TOKEN` performs the action.
- Therefore the Spec, Build/Verify, and Archive workflows validate first and then publish the `factory/gate` commit status on the branch head.
- `factory-pr-check.yml` runs when a human updates a PR (`synchronize` / `ready_for_review`) or on manual `workflow_dispatch`, and republishes `factory/gate` for the new commit. Bot-created PR `opened` events are deliberately not used because GitHub parks those workflow runs for approval (`action_required`). For `factory/impl/*` PRs the check requires the issue to be at `factory:review` and reruns project checks and OpenSpec validation; it does not rerun the AI Verifier after a human push.
- If you later create a GitHub App, its installation token will trigger normal `pull_request` workflows and you can drop the manual status publication if desired.

## Safety and scope guardrails

- **Untrusted input is gated at intake:** issue templates do not auto-label or trigger workflows. A maintainer must review the issue and apply `factory:intake`; all role workflows also require the event sender to be the repository owner or in `FACTORY_APPROVERS`. `/factory ...` commands additionally require `OWNER`/`MEMBER`/`COLLABORATOR`.
- **Only the approved spec drives implementation:** Clarifier and Planner read issue text, but Planner can only write an OpenSpec change inside the Spec PR that a human must review and merge. Builder does not receive the raw issue thread; it implements only the human-approved OpenSpec artifacts. Verifier and Archivist also work from change artifacts, not issue comments.
- Every agent write is checked by `scripts/factory/check_scope.py` before commit:
  - Planner may only write inside `openspec/changes/<change-id>/`.
  - Builder may not touch `.github/`, `.opencode/`, `.agents/`, `scripts/factory/`, `openspec/specs/`, `openspec/config.yaml`, or other changes.
  - Archivist may only touch `openspec/specs/` and archived/current change paths.
- The GitHub token is only passed to wrapper steps, not to OpenCode; the child agent environment is allowlisted to runtime basics plus `OPENCODE_API_KEY`. The model key is still present in the agent process, so treat approved issues and merged specs as trusted-but-reviewed input; keep the repository private if arbitrary public input could ever reach a shell-enabled role.
- Branch protection and human approvals are the merge gate. Agents can open branches/PRs, comment, and label, but cannot push to `main` or approve/merge.
- The Verifier is a fresh session and deterministic checks (`scripts/factory/checks.sh`, `openspec validate --strict`, and task-completion checks) are run outside the agent as well.
- Merge conflicts are resolved automatically when possible: the build loop merges latest `main` before verification and hands conflicts to the Builder; `Factory / Sync Conflicts` retries conflicting open implementation PRs and rebuilds conflicting Archive PRs from latest `main`. Human approval and merge remain required at every gate.
- Implementation PRs use `Refs #n` so issues are not closed prematurely; blocked issues remain open with recovery guidance, and `Factory / Finalize` closes the issue after the Archive PR merges.
- Builder/Verifier attempts are capped at 3; failures set `factory:blocked` and post clear next steps for human intervention.

## Repo layout

```text
.github/
  ISSUE_TEMPLATE/          # feature.md, bug.md, question.md, config.yml
  workflows/               # factory role workflows + PR gate + conflict sync
.opencode/agents/          # factory-clarifier, planner, builder, verifier, reviewer, archivist, repair, retro
.agents/skills/            # OpenSpec 2.x skills (project-scoped)
openspec/
  config.yaml              # project context + OpenSpec rules
  specs/                   # baseline capabilities (add your own specs)
  changes/                 # active changes and archive/
scripts/factory/
  build_prompt.py          # role context + instructions from GitHub
  check_scope.py           # per-role changed-file allowlist
  checks.sh                # project-specific deterministic checks
  state_machine.py         # state list and legal transition table
  validate_state.py        # manual label-change guard and normalization
  set_state.py             # validated exclusive factory state labels
  post_comment.py          # truncated issue/PR comments
  post_status.py           # factory/gate commit status
  build_loop.py            # Builder/Verifier loop, main sync/conflict resolution, task checks, PR and gate publishing
  setup-repo.sh            # labels, optional main branch protection, PR permissions
```
