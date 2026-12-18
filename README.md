# ai-factory

A reusable **lightweight GitHub-native AI software factory** built from GitHub primitives. Use this repository as a template for new projects, or copy its files into an existing repository.

- **Intake and Q&A:** simple editable GitHub issue templates and issue comments
- **Epics and roadmaps:** break a large outcome into staged child issues with `/factory roadmap` and `/factory materialize`
- **Plan:** a concise template plan posted to the issue comments by the Planner
- **Gates:** Pull requests, required deterministic checks, human approval
- **Roles:** GitHub Actions workflows driving custom OpenCode agents with OpenCode Go
- **Docs:** living requirements stay in `docs/requirements/`; architecture docs stay in `docs/architecture.md`; plans live only in GitHub issue comments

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

4. Configure project hook scripts (`checks.sh`, `e2e.sh`, `post_merge.sh`; see [docs/factory-hooks.md](docs/factory-hooks.md)), project context in `docs/project-context.md`, and living requirements/architecture docs in `docs/requirements/` and `docs/architecture.md`.
5. Open an issue with the **Feature request** or **Bug report** form. Opening an issue triggers nothing. A maintainer reviews the issue and applies the `factory:intake` label; only then does the Clarifier run.
6. For a multi-stage outcome, open an **Epic** issue, apply `factory:epic` (never a `factory:<state>` label), and comment `/factory roadmap`. Review the staged roadmap comment, then comment `/factory materialize` to create one child issue per stage. Child issues start through step 5 (`factory:intake`).

### Adding the factory to an existing repository

The factory is namespaced so it can coexist with an existing project: copy these paths into the target repository, then run `scripts/factory/setup-repo.sh`:

```text
.github/ISSUE_TEMPLATE/      # feature.md, bug.md, question.md, epic.md, config.yml
.github/workflows/factory-*.yml
.opencode/agents/factory-*.md
scripts/factory/
docs/
  project-context.md
  requirements/
  architecture.md
```

Then replace the project-specific placeholders in `docs/project-context.md`, `docs/requirements/`, `docs/architecture.md`, and the project hook scripts under `scripts/factory/`. Review the workflows for assumptions your repo does not meet (base branch `main`, Node.js 24 for the OpenCode CLI, `OPENCODE_API_KEY` secret). No external spec CLI is required.

## Configure project hook scripts

Project-specific behavior lives behind three hooks under `scripts/factory/`. The generic factory calls these hooks so project checks and deployment details stay out of the reusable factory core. Full contracts, examples, and failure behavior are documented in [docs/factory-hooks.md](docs/factory-hooks.md).

| Hook | Purpose | Called by |
|---|---|---|
| `checks.sh` | Deterministic tests, lint, typecheck, build | PR gate, Builder/Reviewer loop, Builder prompt |
| `e2e.sh` | Project E2E checks after checks pass on a conflict-free branch | Builder/Reviewer loop before Reviewer/human review |
| `post_merge.sh` | Project post-merge actions such as dispatching a deploy workflow | `Factory / Auto Merge` after merge |

Hook scripts are trusted maintainer code and are blocked from Builder edits by `check_scope.py`. Keep them non-interactive, idempotent, and safe to rerun; use exit code `0` for pass and non-zero for failure. Only `post_merge.sh` should dispatch follow-up GitHub workflows (for example `gh workflow run deploy.yml --repo "$GITHUB_REPOSITORY" --ref main`); it receives the merged PR number as `$1`.

By default `checks.sh` and `e2e.sh` auto-detect npm `test`/`lint` and `e2e` scripts when present; replace or extend them for your project's stack. The PR check and build workflows install npm dependencies automatically when `package-lock.json` or `package.json` exists at the repository root. Install any E2E browser/runtime dependencies in those workflows too. Adjust the "Install project dependencies" and E2E install steps for other package managers.

## How the factory flows

### Epics and staged roadmaps

Use an epic when a goal needs several reviewed PRs (for example, shipping a whole application slice or game). The epic is a container only; each stage becomes a normal, independently planned child issue.

```text
Epic issue (Epic template; maintainer applies factory:epic; no state labels)
        │
        │  owner/maintainer comments /factory roadmap
        ▼
Roadmap Planner (read-only agent) ──► staged roadmap comment on the epic
        │                              (Summary + 2–10 Stages + Risks/decisions)
        │  review, discuss in comments, re-run /factory roadmap if needed
        ▼
owner/maintainer comments /factory materialize
        │
        ▼
One unlabeled child issue per stage, linked by hidden markers and listed
in a materialization comment (idempotent on rerun)
        │
        ▼
For each child: maintainer applies factory:intake → normal single-issue flow below
```

- Roadmap stages are ordered and dependency-aware (`Depends on: none` or earlier stage numbers). Each stage has an outcome, scope, acceptance criteria, verification, and docs to update; each is sized for one Builder/Reviewer loop and one human-reviewed PR.
- `Factory / Roadmap` accepts `/factory roadmap` and `/factory materialize` only from the repository owner, `FACTORY_APPROVERS`, or allowed collaborators (`OWNER`/`MEMBER`/`COLLABORATOR`).
- `/factory roadmap` replaces the roadmap by posting a new bot-authored roadmap comment; `/factory materialize` materializes the **latest** bot-authored roadmap comment. The planner is read-only; only the wrapper posts.
- Materialization is idempotent: child issues carry `<!-- factory-roadmap-child epic=<n> stage=<i> -->` markers, so rerunning `/factory materialize` reuses existing children. It applies **no labels** and triggers no child builds; the human gate to start a child is applying `factory:intake`.
- Epics never receive normal `factory:<state>` labels. The Clarifier, Planner, and Builder guard steps skip issues labeled `factory:epic`; `/factory roadmap` refuses epics that carry state labels.

### Single-issue flow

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
Human approves clarified scope with /factory ready or factory:ready
        │
        ▼
Planner ──► concise plan comment on the issue
        │   (template: optional requirements, acceptance criteria, test cases,
        │    architectural docs; required implementation plan)
        │   implementation starts automatically after the plan is posted
        ▼
Builder + Reviewer loop (up to 3 attempts)
   Builder implements plan steps on factory/impl/issue-<n>
   Branch syncs latest main; Builder resolves merge conflicts when possible
   Code/behavior acceptance criteria get tests (unit tests where possible);
   documentation-only changes do not need tests
   Requirements docs and architecture docs updated when called for by the plan
   Deterministic checks run outside the agent
   E2E runs automatically after checks pass on a conflict-free branch
   E2E failures ──► automatically re-trigger Builder before human review
   PR gets a proof-of-work comment
   Reviewer checks proof claims + flags high-impact changes
   issues found ──► automatically re-trigger Builder
        │
        ▼
GATE: Implementation PR (the only human PR gate)
   required: factory/gate (and E2E check) success + human approval
        │
        ▼
Auto Merge ──► merge approved PR + delete branch
        ▼
Finalize ──► factory:done + close issue
```

Plans live only in GitHub issue comments; requirements and architecture docs stay in the repository. Human approval and merge of the implementation PR is the only human PR gate. Every blocked issue/PR comment includes a **Needs human action** section with the cause, relevant links, and exact recovery commands. All AI comments are brief and concise.

Implementation branches merge the latest `main` before checks and review. Merge conflicts are left for the Builder to resolve while preserving both changes, then checks and review run again. If `main` advances while an implementation PR is open, `Factory / Sync Conflicts` detects conflicted implementation PRs and automatically starts a Builder retry. If automatic resolution fails after 3 attempts, the issue is labeled `factory:blocked` with clear next steps; commenting `/factory build` on the issue or PR retries the existing branch.

`Factory / Weekly Retrospective` runs every Monday at 07:00 UTC (and on manual dispatch, optionally with `dry_run=true`). It collects issues updated in the last 7 days, feeds a bounded digest to the read-only Retrospective agent, and opens one `factory:retrospective` issue with concise AI-factory improvement suggestions. When no issues were handled in the window, it exits without posting anything.

## Roles

Role behavior lives in `.opencode/agents/factory-*.md`; the plan template lives in `scripts/factory/plan_template.md`.

| Role | Workflow | Responsibility | Can write |
|---|---|---|---|
| **Clarifier** | `Factory / Issue Events` | Ask only blocking issue questions, record assumptions | Issue comments/labels only (agent is read-only) |
| **Planner** | `Factory / Issue Events` | Post a concise template plan in an issue comment | None (agent is read-only; wrapper posts the plan comment) |
| **Roadmap Planner** | `Factory / Roadmap` | Turn a `factory:epic` issue into a staged roadmap comment with 2–10 child-issue stages | None (agent is read-only; wrapper posts the roadmap comment) |
| **Builder** | `Factory / Build and Review`, `Factory / Issue Events` | Implement the plan, add tests for every code/behavior acceptance criterion, update requirements/architecture docs when planned, sync latest `main` and resolve merge conflicts, run project checks, publish proof of work | Application code, tests, `docs/requirements/`, `docs/architecture.md`; factory files are blocked |
| **Reviewer** | `Factory / Build and Review` | Automatic independent review: verify proof-of-work claims, each code/behavior acceptance criterion has a test, high-impact changes flagged for humans, findings re-trigger Builder; documentation-only changes need no tests | None (read-only; PR comments posted by wrapper) |
| **Retrospective** | `Factory / Weekly Retrospective` | Review issues handled in the last 7 days and propose concise AI-factory improvements | None (agent is read-only; wrapper posts a new issue) |
| **Human maintainer** | GitHub UI / `gh` | Answer questions, approve clarified scope with `/factory ready`, review/approve the implementation PR | Everything — the final and only human PR gate |

## Issue commands and labels

| Trigger | Effect |
|---|---|
| Issue template submitted | Nothing runs and no factory label is applied; maintainer review required |
| Maintainer applies `factory:intake` | Approved actor check passes; Clarifier runs |
| `/factory clarify` (approved actor) | Re-run Clarifier while in `intake`, `needs-info`, `ready`, or `blocked` |
| `/factory ready` or `factory:ready` label (approved actor) | Start Planner; plan is posted as an issue comment and implementation starts automatically |
| `/factory build` on an issue or implementation PR (approved actor) | Retry the existing implementation branch when the issue is `factory:blocked`, `factory:review`, or `factory:plan`; syncs `main`, resolves conflicts, and reruns checks, E2E, and review |
| Issue label `factory:blocked` | Automation stops and posts a **Needs human action** comment; use `/factory clarify` or `/factory ready` for planning blockers, or `/factory build` for implementation blockers |
| `/factory roadmap` on an issue labeled `factory:epic` (owner/approved actor) | Run the read-only Roadmap Planner and post (or replace with) a validated staged roadmap comment; no state labels are changed |
| `/factory materialize` on an issue labeled `factory:epic` (owner/approved actor) | Create or reuse one unlabeled child issue per roadmap stage and post a materialization summary on the epic |

Triggering roles also require the event sender to be the repository owner or listed in the optional `FACTORY_APPROVERS` repository Actions variable (comma-separated logins, no spaces). GitHub permits users with triage or higher to apply labels; the workflow actor check narrows triggering to the allowlist.

Exclusive issue state labels: `factory:intake`, `factory:needs-info`, `factory:ready`, `factory:plan`, `factory:build`, `factory:review`, `factory:blocked`, `factory:done`.

States and legal transitions are defined once in `scripts/factory/state_machine.py`. `set_state.py` validates automation transitions and keeps one state label; `Factory / Issue Events` validates Clarifier/Planner label transitions inside their jobs and keeps a fallback guard job for other manual state labels, removing illegal or duplicate state labels and commenting with the allowed next states.

Non-state factory labels: `factory:epic` (epic container; never combine with factory state labels on the same issue) and `factory:retrospective` (weekly retrospective issue; excluded from future digests to avoid feedback loops). Non-state labels are preserved by state changes.

An epic template submission triggers nothing and receives no automatic label. The maintainer applies `factory:epic`, then drives the roadmap with the commands above; the normal one-issue flow starts only when a child issue receives `factory:intake`.

## Plan template

The Planner posts this template as an issue comment. Everything except `Implementation plan` is optional and omitted when not relevant to the change.

```markdown
## Requirements to change
- ...

## Acceptance criteria
- AC1: ...

## Test cases
- ...

## Architectural changes to document
- ...

## Implementation plan
- [ ] 1. ...
```

Every code or behavior acceptance criterion must have at least one test (unit test where possible). Documentation-only changes do not need tests.

### Roadmap template

The Roadmap Planner posts a staged roadmap comment on an epic issue, validated by `scripts/factory/validate_roadmap.py` against `scripts/factory/roadmap_template.md`. Each `### Stage N: <title>` becomes one child issue at `/factory materialize`.

```markdown
## Summary
- ...

## Stages

### Stage 1: <short child issue title>
- **Outcome:** ...
- **Scope:** ...
- **Acceptance criteria:**
  - ...
- **Verification:** ...
- **Depends on:** none
- **Docs:** ...

## Risks and decisions
- ...

## Workflows

| Workflow | Trigger | Purpose |
|---|---|---|
| `.github/workflows/factory-issue.yml` | Issue state labels (`factory:intake`, `factory:ready`, manual `factory:*`) and `/factory clarify`, `/factory ready`, `/factory build` comments | Single issue event router: validates/normalizes state and runs Clarifier, Planner (posts plan and dispatches build), or Builder retry; fallback guard rejects illegal manual state changes; epic issues are skipped |
| `.github/workflows/factory-roadmap.yml` | Issue comments `/factory roadmap` and `/factory materialize` on epic issues (owner/approved actor) | Roadmap Planner posts a validated staged roadmap comment; materializer creates or reuses one unlabeled child issue per stage; no normal state transitions |
| `.github/workflows/factory-build.yml` | `workflow_dispatch` (from Planner or manual approved dispatch) | Builder/Reviewer loop (syncs `main`, resolves conflicts, runs checks then E2E automatically, retries on failure) -> Implementation PR with proof-of-work and review comments |
| `.github/workflows/factory-sync-conflicts.yml` | Push to `main`, manual dispatch | Detect conflicting open implementation PRs and automatically start a Builder retry |
| `.github/workflows/factory-auto-merge.yml` | Maintainer approval (`pull_request_review` submitted) or manual dispatch | Verify approval, required checks, and `factory:review` state, then merge the factory PR, delete its branch, finalize the issue, run project-specific `scripts/factory/post_merge.sh` (for project deploy/after-merge hooks), and dispatch `Factory / Sync Conflicts` because `GITHUB_TOKEN` merge events do not trigger push workflows |
| `.github/workflows/factory-finalize.yml` | Merged `factory/impl/issue-*` PR | Mark issue `factory:done` and close it after the Implementation PR merges |
| `.github/workflows/factory-pr-check.yml` | Human PR updates (`synchronize`/`ready_for_review`), manual dispatch | Deterministic checks + publish `factory/gate` status on PR updates |
| `.github/workflows/factory-retrospective.yml` | Weekly schedule (Monday 07:00 UTC), manual dispatch (`dry_run` supported) | Feed issues handled in the last 7 days to OpenCode and open a `factory:retrospective` issue with concise AI-factory improvements; post nothing when no issues were handled |

All CLIs are pinned: `@opencode/cli@2.5.1` runs the model `opencode-go/deepseek-v4.1-flash` (DeepSeek V4.1 Flash 1214). The `OPENCODE_API_KEY` repository secret is required.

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
- Therefore the Build/Review workflow validates first (deterministic checks, E2E when configured, and automated review) and then publishes the `factory/gate` and E2E commit statuses on the branch head. E2E failures automatically re-trigger Builder before human review. The build loop also removes redundant bot-triggered `pull_request` workflow runs that GitHub parks as `action_required`.
- `factory-pr-check.yml` runs when a human updates a PR (`synchronize` / `ready_for_review`) or on manual `workflow_dispatch`, and republishes `factory/gate` for the new commit. Bot-created PR `opened` events are deliberately not used because GitHub parks those workflow runs for approval (`action_required`). For `factory/impl/*` PRs the check requires the issue to be at `factory:review` and reruns project checks and scope validation; it does not rerun the AI Reviewer after a human push.
- If you later create a GitHub App, its installation token will trigger normal `pull_request` workflows and you can drop the manual status publication if desired.

## Safety and scope guardrails

- **Untrusted input is gated at intake:** issue templates do not auto-label or trigger workflows. A maintainer must review the issue and apply `factory:intake`; all role workflows also require the event sender to be the repository owner or in `FACTORY_APPROVERS`. `/factory ...` commands additionally require `OWNER`/`MEMBER`/`COLLABORATOR`. Epics require an explicit owner-applied `factory:epic` label before `/factory roadmap`; `/factory materialize` creates unlabeled child issues only on that explicit command, so no child work starts without a human applying `factory:intake`.
- **Epic materialization is idempotent:** child issues are found by `<!-- factory-roadmap-child epic=<n> stage=<i> -->` markers; reruns reuse them. The roadmap parser/validator requires sequential 2–10 stages with all fields, earlier-stage-only dependencies, and concrete acceptance/verification; invalid planner output is never posted.
- **Human approves clarified scope before planning:** `/factory ready` or `factory:ready` is required. Planner posts the plan comment only; the Builder reads only the bot-authored plan comment (identified by a marker), not raw issue comments. Plans live only in GitHub; living requirements and architecture docs stay in `docs/requirements/` and `docs/architecture.md`.
- Every agent write is checked by `scripts/factory/check_scope.py` before commit:
  - Builder may not touch `.github/`, `.opencode/`, `.agents/`, or `scripts/factory/`.
  - Planner, Roadmap Planner, Clarifier, and Retrospective are read-only; Reviewer is read-only and may only inspect git read-only commands.
- The GitHub token is only passed to wrapper steps, not to OpenCode; the child agent environment is allowlisted to runtime basics plus `OPENCODE_API_KEY`. The model key is still present in the agent process, so treat approved issues and plans as trusted-but-reviewed input; keep the repository private if arbitrary public input could ever reach a shell-enabled role.
- Branch protection and human approval of the implementation PR are the only human PR gate. Agents can open branches/PRs, comment, and label, but cannot push to `main` or approve. Once an owner or `FACTORY_APPROVERS` maintainer approves, `Factory / Auto Merge` verifies `factory:review`, required checks, and approval, then merges the PR and deletes its branch.
- Deterministic checks (`scripts/factory/checks.sh`) and E2E (`scripts/factory/e2e.sh`, when configured) run outside the agents. E2E runs automatically after checks pass on a conflict-free branch, publishes the configured E2E status only on pass, and failures automatically re-trigger Builder before human review.
- The Reviewer runs in a fresh session automatically after Builder checks and E2E pass. Every code or behavior acceptance criterion must have a real test (documentation-only changes do not need tests); requirements/architecture docs must match the plan; Reviewer verifies proof-of-work claims and lists high-impact changes for human attention. Issues found automatically re-trigger Builder.
- Merge conflicts are resolved automatically when possible: the build loop merges latest `main` before checks/review and hands conflicts to the Builder; `Factory / Sync Conflicts` retries conflicting open implementation PRs from latest `main`. Human approval and merge remain required.
- Implementation PRs use `Refs #n`; issues stay open through implementation and close automatically when the Implementation PR merges (`Factory / Finalize`).
- Builder/Reviewer attempts are capped at 3; failures set `factory:blocked` and post clear next steps for human intervention.

## Repo layout

```text
.github/
  ISSUE_TEMPLATE/          # feature.md, bug.md, question.md, epic.md, config.yml
  workflows/               # factory role workflows + PR gate + conflict sync + roadmap
.opencode/agents/          # factory-clarifier, planner, roadmap, builder, reviewer, retro
scripts/factory/
  build_prompt.py          # role context + instructions from GitHub
  check_scope.py           # builder changed-file allowlist
  checks.sh                # project-specific deterministic checks
  e2e.sh                   # project-specific E2E checks (run after checks.sh passes)
  post_merge.sh            # project-specific hook after auto-merge (e.g. dispatch deploy)
  plan_template.md         # plan comment template
  validate_plan.py         # validates planner output before posting
  roadmap_template.md      # roadmap comment template for epic issues
  roadmap_format.py        # shared roadmap parser + child issue renderer
  validate_roadmap.py      # validates roadmap output before posting
  materialize_roadmap.py   # idempotently creates child issues from a roadmap
  state_machine.py         # state list and legal transition table
  validate_state.py        # manual label-change guard and normalization
  set_state.py             # validated exclusive factory state labels
  post_comment.py          # truncated issue/PR comments
  post_status.py           # factory/gate and E2E commit statuses
  build_loop.py            # Builder/Reviewer loop, main sync/conflict resolution, proof/review comments, PR and gate publishing
  setup-repo.sh            # labels, optional main branch protection, PR permissions
docs/
  project-context.md       # project context and conventions for agents
  factory-hooks.md         # hook script contracts and customization guide
  requirements/            # living requirements docs
  architecture.md          # architecture docs
```
