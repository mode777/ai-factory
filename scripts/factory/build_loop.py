#!/usr/bin/env python3
"""Orchestrate the Builder -> Reviewer loop for a GitHub plan.

Runs with the workflow's GH_TOKEN and OPENCODE_API_KEY. The opencode child process
is deliberately started without GitHub tokens so the agent cannot push, label, or
comment through the wrapper's credentials.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

MAX_ATTEMPTS = 3
MODEL = os.environ.get("FACTORY_MODEL", "opencode-go/deepseek-v4.1-flash")
E2E_CONTEXT = os.environ.get("FACTORY_E2E_CONTEXT", "Playwright E2E")
REPO = os.environ.get("GITHUB_REPOSITORY", "")
ISSUE_NUMBER = os.environ.get("ISSUE_NUMBER", "")
BRANCH = os.environ.get("BRANCH", "")
TEMP = Path(tempfile.gettempdir()) / "factory-build"
TEMP.mkdir(parents=True, exist_ok=True)

PROOF_HEADING = "## Proof of work"
PROOF_SECTIONS = (
    "### Requirements",
    "### Acceptance criteria and tests",
    "### Architecture docs",
    "### Implementation steps",
    "### Verification",
)


def log(message: str) -> None:
    print(message, flush=True)


def run(
    args: list[str],
    *,
    check: bool = True,
    capture: bool = True,
    env: dict[str, str] | None = None,
    cwd: str | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        check=check,
        text=True,
        capture_output=capture,
        env=env,
        cwd=cwd,
    )


def gh(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return run(["gh", *args], check=check)


def issue_comment(body: str, path: Path | None = None) -> None:
    target = path or (TEMP / "issue-comment.md")
    target.write_text(body, encoding="utf-8")
    run(
        [
            "python3",
            "scripts/factory/post_comment.py",
            "--issue",
            ISSUE_NUMBER,
            "--body-file",
            str(target),
        ]
    )


def pr_comment(pr_number: str, body: str, path: Path | None = None) -> None:
    target = path or (TEMP / f"pr-{pr_number}-comment.md")
    target.write_text(body, encoding="utf-8")
    run(
        [
            "python3",
            "scripts/factory/post_comment.py",
            "--pr",
            str(pr_number),
            "--body-file",
            str(target),
        ]
    )


def set_state(state: str) -> None:
    run(
        [
            "python3",
            "scripts/factory/set_state.py",
            "--issue",
            ISSUE_NUMBER,
            "--state",
            state,
        ]
    )


def set_status(
    sha: str,
    state: str,
    description: str,
    pr_number: str = "",
    context: str = "factory/gate",
) -> None:
    args = [
        "python3",
        "scripts/factory/post_status.py",
        "--sha",
        sha,
        "--state",
        state,
        "--description",
        description,
        "--context",
        context,
    ]
    if pr_number:
        args.extend(
            [
                "--target-url",
                f"https://github.com/{REPO}/pull/{pr_number}",
            ]
        )
    run(args, check=False)


def build_prompt(
    role: str,
    attempt: int,
    output: Path,
    feedback: Path | None = None,
    conflict_files: list[str] | None = None,
    proof: Path | None = None,
) -> None:
    cmd = [
        sys.executable,
        "scripts/factory/build_prompt.py",
        "--role",
        role,
        "--issue",
        ISSUE_NUMBER,
        "--attempt",
        str(attempt),
        "--output",
        str(output),
    ]
    if feedback and feedback.exists():
        cmd.extend(["--feedback-file", str(feedback)])
    for path in conflict_files or []:
        cmd.extend(["--conflict-file", path])
    if proof and proof.exists():
        cmd.extend(["--proof-file", str(proof)])
    result = run(cmd, check=False)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        message = f"Could not build {role} prompt"
        raise RuntimeError(f"{message}: {detail}" if detail else message)


def agent_env() -> dict[str, str]:
    # Allowlist runtime basics and the model key only. Never expose GitHub tokens
    # or other runner credentials to the agent shell.
    allowed = {
        "PATH",
        "HOME",
        "USER",
        "LOGNAME",
        "SHELL",
        "LANG",
        "LC_ALL",
        "TERM",
        "TMPDIR",
        "TMP",
        "TEMP",
        "RUNNER_TEMP",
        "RUNNER_TOOL_CACHE",
        "RUNNER_OS",
        "RUNNER_ARCH",
        "CI",
        "OPENCODE_API_KEY",
        "OPENCODE_CONFIG",
        "OPENCODE_CONFIG_CONTENT",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "XDG_CACHE_HOME",
        "XDG_STATE_HOME",
        "NODE_OPTIONS",
        "NPM_CONFIG_CACHE",
        "SSL_CERT_FILE",
        "NODE_EXTRA_CA_CERTS",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "NO_PROXY",
        "http_proxy",
        "https_proxy",
        "no_proxy",
    }
    return {key: value for key, value in os.environ.items() if key in allowed}


def run_agent(agent: str, prompt_file: Path, output_file: Path, error_file: Path) -> tuple[int, str, str]:
    prompt = prompt_file.read_text(encoding="utf-8")
    result = subprocess.run(
        [
            "opencode",
            "run",
            "--standalone",
            "--auto",
            "--agent",
            agent,
            "--model",
            MODEL,
            prompt,
        ],
        text=True,
        capture_output=True,
        env=agent_env(),
    )
    output_file.write_text(result.stdout, encoding="utf-8")
    error_file.write_text(result.stderr, encoding="utf-8")
    return result.returncode, result.stdout, result.stderr


def git_has_changes() -> bool:
    result = run(["git", "status", "--porcelain"])
    return bool(result.stdout.strip())


def unmerged_files() -> list[str]:
    result = run(["git", "diff", "--name-only", "--diff-filter=U"], check=False)
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def conflict_markers(paths: list[str]) -> list[str]:
    marked: list[str] = []
    for path in paths:
        candidate = Path(path)
        if not candidate.is_file():
            continue
        try:
            text = candidate.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if any(line.startswith(("<<<<<<< ", ">>>>>>> ")) for line in text.splitlines()):
            marked.append(path)
    return marked


def stage_resolved_conflicts() -> list[str]:
    """Stage Builder-resolved conflicts, returning any files still unresolved."""
    pending = unmerged_files()
    if not pending:
        return []
    marked = conflict_markers(pending)
    if marked:
        return marked
    run(["git", "add", "-A"])
    return unmerged_files()


def merge_in_progress() -> bool:
    result = run(["git", "rev-parse", "-q", "--verify", "MERGE_HEAD"], check=False)
    return result.returncode == 0


def merge_latest_main() -> tuple[str, list[str], str]:
    """Merge origin/main into the current branch.

    Returns (status, conflict_files, output) where status is "merged", "conflict",
    or "error". A conflict leaves the merge in progress so the Builder can resolve it.
    """
    fetch = run(["git", "fetch", "origin", "main"], check=False)
    if fetch.returncode != 0:
        return "error", [], (fetch.stdout + fetch.stderr).strip()
    result = run(["git", "merge", "--no-edit", "origin/main"], check=False)
    output = (result.stdout + result.stderr).strip()
    if result.returncode == 0:
        return "merged", [], output
    conflicts = unmerged_files()
    if conflicts:
        return "conflict", conflicts, output
    return "error", [], output


def prepare_branch() -> None:
    """Use the existing implementation branch when present, otherwise create it."""
    remote = run(
        ["git", "ls-remote", "--exit-code", "--heads", "origin", BRANCH],
        check=False,
    )
    if remote.returncode == 0:
        log(f"Using existing implementation branch {BRANCH}")
        run(["git", "fetch", "origin", BRANCH])
        run(["git", "checkout", "-B", BRANCH, f"origin/{BRANCH}"])
    elif remote.returncode == 2:
        log(f"Creating new implementation branch {BRANCH}")
        run(["git", "switch", "-C", BRANCH])
    else:
        raise RuntimeError(
            f"Could not inspect remote branch {BRANCH}: {(remote.stdout + remote.stderr).strip()}"
        )


def workflow_run_url() -> str:
    server = os.environ.get("GITHUB_SERVER_URL", "")
    repo = os.environ.get("GITHUB_REPOSITORY", REPO)
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    if server and run_id:
        return f"{server}/{repo}/actions/runs/{run_id}"
    return ""


def cleanup_parked_runs() -> None:
    """Remove bot-triggered PR workflow runs parked for approval.

    GitHub parks pull_request workflow runs triggered by GITHUB_TOKEN in
    action_required before job conditions are evaluated. The build loop publishes
    the required check statuses directly, so those runs are redundant.
    """
    if not REPO or not BRANCH:
        return
    result = gh(
        "run",
        "list",
        "--repo",
        REPO,
        "--branch",
        BRANCH,
        "--event",
        "pull_request",
        "--limit",
        "50",
        "--json",
        "databaseId,conclusion,workflowName",
        check=False,
    )
    if result.returncode != 0:
        return
    try:
        runs = json.loads(result.stdout or "[]")
    except (TypeError, ValueError):
        return
    if not isinstance(runs, list):
        return
    for workflow_run in runs:
        if not isinstance(workflow_run, dict):
            continue
        if workflow_run.get("conclusion") != "action_required":
            continue
        run_id = workflow_run.get("databaseId")
        if not run_id:
            continue
        log(f"Removing parked workflow run {run_id} ({workflow_run.get('workflowName', 'unknown')})")
        gh(
            "api",
            "-X",
            "DELETE",
            f"repos/{REPO}/actions/runs/{run_id}",
            check=False,
        )


def deterministic_checks() -> tuple[bool, str]:
    result = run(["bash", "scripts/factory/checks.sh"], check=False)
    lines = ["$ bash scripts/factory/checks.sh"]
    if result.stdout.strip():
        lines.append(result.stdout.strip())
    if result.stderr.strip():
        lines.append(result.stderr.strip())
    lines.append(f"exit={result.returncode}")
    return result.returncode == 0, "\n".join(lines).strip()


def e2e_checks() -> tuple[bool, str]:
    script = Path("scripts/factory/e2e.sh")
    if not script.exists():
        return True, "No scripts/factory/e2e.sh configured; E2E skipped."
    result = run(["bash", str(script)], check=False)
    lines = [f"$ bash {script}"]
    if result.stdout.strip():
        lines.append(result.stdout.strip())
    if result.stderr.strip():
        lines.append(result.stderr.strip())
    lines.append(f"exit={result.returncode}")
    return result.returncode == 0, "\n".join(lines).strip()


def extract_proof(response: str) -> tuple[str | None, str]:
    lines = response.splitlines()
    start = next(
        (index for index, line in enumerate(lines) if line.strip() == PROOF_HEADING),
        None,
    )
    if start is None:
        return None, f"missing `{PROOF_HEADING}` heading"
    proof = "\n".join(lines[start:]).strip()
    proof_lines = proof.splitlines()

    for heading in PROOF_SECTIONS:
        heading_index = next(
            (index for index, line in enumerate(proof_lines) if line.strip() == heading),
            None,
        )
        if heading_index is None:
            return None, f"missing `{heading}` section"
        body: list[str] = []
        for line in proof_lines[heading_index + 1 :]:
            stripped = line.strip()
            if re.match(r"^#{1,3}\s+", stripped):
                break
            body.append(stripped)
        if not any(line for line in body):
            return None, f"`{heading}` section is empty"
    return proof, ""


def parse_review_verdict(response: str) -> str:
    matches = re.findall(r"^FACTORY_REVIEW:\s*(PASS|FAIL)\s*$", response, flags=re.MULTILINE)
    return matches[-1] if matches else "MISSING"


def ensure_pull_request() -> tuple[str, str]:
    existing = gh(
        "pr",
        "list",
        "--head",
        BRANCH,
        "--state",
        "open",
        "--json",
        "number,url",
        "--jq",
        ".[0]",
        check=False,
    )
    if existing.returncode == 0 and existing.stdout.strip() not in ("", "null"):
        try:
            data = json.loads(existing.stdout)
            return str(data["number"]), data["url"]
        except (ValueError, KeyError):
            pass

    issue_title = gh(
        "issue", "view", ISSUE_NUMBER, "--json", "title", "--jq", ".title"
    ).stdout.strip()
    body_path = TEMP / "impl-pr-body.md"
    body_path.write_text(
        "\n".join(
            [
                "## Summary",
                "",
                f"Implementation for #{ISSUE_NUMBER}: {issue_title}",
                "",
                "## Plan",
                "",
                f"The approved plan is in the issue comment on #{ISSUE_NUMBER}.",
                "",
                "## Factory gates",
                "",
                "- Deterministic checks and automated review must pass and publish `factory/gate`.",
                "- Human review and approval are the only PR gate.",
                "",
                f"Refs #{ISSUE_NUMBER}",
                "",
                "The issue closes automatically when this PR merges.",
                "",
            ]
        ),
        encoding="utf-8",
    )
    created = gh(
        "pr",
        "create",
        "--repo",
        REPO,
        "--base",
        "main",
        "--head",
        BRANCH,
        "--title",
        f"impl: #{ISSUE_NUMBER} {issue_title}",
        "--body-file",
        str(body_path),
    )
    url = created.stdout.strip().splitlines()[-1]
    number = gh(
        "pr", "view", BRANCH, "--repo", REPO, "--json", "number", "--jq", ".number"
    ).stdout.strip()
    return number, url


def main() -> int:
    if not all([REPO, ISSUE_NUMBER, BRANCH]):
        raise SystemExit("Missing required factory environment variables")

    log(f"Building issue #{ISSUE_NUMBER} on branch {BRANCH}")
    run(["git", "config", "user.name", "github-actions[bot]"])
    run(
        [
            "git",
            "config",
            "user.email",
            "41898282+github-actions[bot]@users.noreply.github.com",
        ]
    )
    run(["gh", "auth", "setup-git"])
    prepare_branch()

    set_state("build")
    pr_number = ""
    pr_url = ""
    feedback: Path | None = None
    has_commit = False
    head_sha = ""

    try:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            log(f"=== Builder attempt {attempt}/{MAX_ATTEMPTS} ===")
            attempt_start_head = run(["git", "rev-parse", "HEAD"]).stdout.strip()
            merge_status, conflicts, merge_output = merge_latest_main()
            if merge_output:
                log(merge_output)
            if merge_status == "error":
                raise RuntimeError(f"Could not merge latest origin/main: {merge_output}")
            merge_conflicts = conflicts if merge_status == "conflict" else []
            if merge_conflicts:
                log("Merge conflict with origin/main: " + ", ".join(merge_conflicts))

            builder_prompt = TEMP / f"builder-{attempt}.md"
            builder_out = TEMP / f"builder-{attempt}-response.md"
            builder_err = TEMP / f"builder-{attempt}-error.log"
            build_prompt(
                "builder",
                attempt,
                builder_prompt,
                feedback,
                merge_conflicts,
            )
            code, stdout, stderr = run_agent(
                "factory-builder", builder_prompt, builder_out, builder_err
            )
            log(stdout[-6000:])
            if stderr.strip():
                log("[builder stderr]\n" + stderr[-2000:])
            if code != 0:
                raise RuntimeError(f"Builder agent exited with code {code}")

            unresolved = stage_resolved_conflicts()
            if unresolved:
                raise RuntimeError(
                    "Builder left unresolved merge conflicts: " + ", ".join(unresolved)
                )

            head_after_builder = run(["git", "rev-parse", "HEAD"]).stdout.strip()
            if not git_has_changes() and not merge_in_progress():
                if head_after_builder == attempt_start_head:
                    if not has_commit:
                        feedback = TEMP / f"feedback-{attempt}.md"
                        feedback.write_text(
                            "Builder produced no working-tree changes on this attempt. "
                            "Implement the plan; do not stop without changes.",
                            encoding="utf-8",
                        )
                        if attempt == MAX_ATTEMPTS:
                            raise RuntimeError("Builder produced no changes on the final attempt")
                        run(["git", "reset", "--hard", "HEAD"])
                        run(["git", "clean", "-fd"])
                        continue
                    log("No new Builder edits; reusing existing branch state.")
                else:
                    log("No Builder edits, but the branch advanced from latest main; continuing.")

            if git_has_changes() or merge_in_progress():
                run(["git", "add", "-A"])
                message = (
                    f"impl: issue #{ISSUE_NUMBER}"
                    if attempt == 1
                    else f"fix: issue #{ISSUE_NUMBER} review attempt {attempt}"
                )
                run(["git", "commit", "-m", message])

            merge_status, conflicts, merge_output = merge_latest_main()
            if merge_output:
                log(merge_output)
            if merge_status == "error":
                raise RuntimeError(f"Could not merge latest origin/main: {merge_output}")
            if merge_status == "conflict":
                log(
                    "Merge conflict with origin/main after Builder changes: "
                    + ", ".join(conflicts)
                )
                run(["git", "merge", "--abort"], check=False)
                if attempt == MAX_ATTEMPTS:
                    raise RuntimeError(
                        "Merge conflict with latest origin/main in: " + ", ".join(conflicts)
                    )
                feedback = TEMP / f"feedback-{attempt}.md"
                feedback.write_text(
                    "\n".join(
                        [
                            "Latest `origin/main` conflicts with this implementation.",
                            "",
                            "Conflicted files:",
                            *[f"- `{path}`" for path in conflicts],
                            "",
                            "On the next attempt the wrapper will merge `origin/main` again and leave the conflict for you to resolve while preserving both changes.",
                        ]
                    ),
                    encoding="utf-8",
                )
                set_state("build")
                continue

            scope = run(
                [
                    sys.executable,
                    "scripts/factory/check_scope.py",
                    "--role",
                    "builder",
                    "--against",
                    "origin/main",
                ],
                check=False,
            )
            log(scope.stdout or "")
            if scope.returncode != 0:
                raise RuntimeError("Builder changed files outside the allowed scope")

            has_commit = True
            head_sha = run(["git", "rev-parse", "HEAD"]).stdout.strip()
            run(["git", "push", "--force", "origin", f"HEAD:{BRANCH}"])

            if not pr_number:
                pr_number, pr_url = ensure_pull_request()
                log(f"Implementation PR: {pr_url}")

            log(f"=== Deterministic checks after attempt {attempt} ===")
            checks_ok, checks_log = deterministic_checks()
            log(checks_log)

            # Remove any test artifacts before E2E checks and the next attempt.
            run(["git", "reset", "--hard", "HEAD"], check=False)
            run(["git", "clean", "-fd"], check=False)

            e2e_ok = False
            e2e_log = "E2E not run; deterministic checks failed."
            if checks_ok:
                log(f"=== E2E checks after attempt {attempt} ===")
                e2e_ok, e2e_log = e2e_checks()
                log(e2e_log)
                run(["git", "reset", "--hard", "HEAD"], check=False)
                run(["git", "clean", "-fd"], check=False)
                if e2e_ok:
                    set_status(
                        head_sha,
                        "success",
                        "Playwright E2E passed",
                        pr_number,
                        context=E2E_CONTEXT,
                    )
                else:
                    set_status(
                        head_sha,
                        "failure",
                        "Playwright E2E failed",
                        pr_number,
                        context=E2E_CONTEXT,
                    )

            proof_text, proof_error = extract_proof(
                builder_out.read_text(encoding="utf-8", errors="replace")
            )
            review_verdict = "SKIPPED"
            review_stdout = ""
            review_stderr = ""

            if checks_ok and e2e_ok and proof_text:
                pr_comment(pr_number, f"<!-- factory-proof -->\n{proof_text}")
                proof_path = TEMP / f"proof-{attempt}.md"
                proof_path.write_text(proof_text + "\n", encoding="utf-8")
                reviewer_prompt = TEMP / f"reviewer-{attempt}.md"
                reviewer_out = TEMP / f"reviewer-{attempt}-response.md"
                reviewer_err = TEMP / f"reviewer-{attempt}-error.log"
                build_prompt(
                    "reviewer",
                    attempt,
                    reviewer_prompt,
                    proof=proof_path,
                )
                rcode, review_stdout, review_stderr = run_agent(
                    "factory-reviewer", reviewer_prompt, reviewer_out, reviewer_err
                )
                log(review_stdout[-6000:])
                if review_stderr.strip():
                    log("[reviewer stderr]\n" + review_stderr[-2000:])
                review_verdict = (
                    parse_review_verdict(review_stdout) if rcode == 0 else f"ERROR({rcode})"
                )
                log(
                    f"Reviewer verdict: {review_verdict}; deterministic checks: PASS; E2E: PASS"
                )
                review_comment = "<!-- factory-review -->\n### Factory review\n\n"
                review_comment += review_stdout.strip() or "_No review output was produced._"
                pr_comment(pr_number, review_comment)
            else:
                if not checks_ok:
                    log("Deterministic checks failed; skipping E2E and review on this attempt.")
                elif not e2e_ok:
                    log("E2E checks failed; skipping review and retrying Builder on this attempt.")
                if checks_ok and e2e_ok and proof_text is None:
                    log(f"Builder proof of work is invalid: {proof_error}")

            if checks_ok and e2e_ok and proof_text and review_verdict == "PASS":
                set_status(
                    head_sha,
                    "success",
                    "Factory checks, E2E, and review passed",
                    pr_number,
                )
                summary = "\n".join(
                    [
                        f"### Ready for review (#{ISSUE_NUMBER})",
                        "",
                        f"- PR: {pr_url}",
                        f"- Commit: `{head_sha}`",
                        "",
                        "### Needs human action",
                        "",
                        f"Review and approve/merge {pr_url}; `factory/gate` is required. Merging closes the issue.",
                        "",
                    ]
                )
                issue_comment(summary)
                pr_comment(
                    pr_number,
                    "\n".join(
                        [
                            "### Needs human action",
                            "",
                            "Automated checks, E2E, and review passed. Human approval is the only gate: review and merge this PR.",
                            "",
                        ]
                    ),
                )
                set_state("review")
                log("Build and review completed successfully.")
                return 0

            feedback = TEMP / f"feedback-{attempt}.md"
            parts = [f"Attempt {attempt} did not pass automated checks, E2E, or review."]
            if not checks_ok:
                parts.extend(
                    [
                        "",
                        "## Deterministic checks",
                        "",
                        "```text",
                        checks_log,
                        "```",
                    ]
                )
            elif not e2e_ok:
                parts.extend(
                    [
                        "",
                        "## E2E checks",
                        "",
                        "```text",
                        e2e_log[-10000:],
                        "```",
                    ]
                )
            if checks_ok and e2e_ok and proof_text is None:
                parts.extend(
                    [
                        "",
                        "## Proof of work format",
                        "",
                        f"Your final response must be only the proof-of-work block "
                        f"with `## Proof of work` and these headings: "
                        + ", ".join(f"`{section}`" for section in PROOF_SECTIONS)
                        + f". Problem: {proof_error}. Keep each section non-empty.",
                    ]
                )
            if review_verdict not in ("PASS", "SKIPPED"):
                parts.extend(
                    [
                        "",
                        "## Review findings",
                        "",
                        review_stdout.strip()
                        or f"Reviewer produced no output (exit {review_verdict}).",
                    ]
                )
                if review_stderr.strip():
                    parts.extend(["", f"Reviewer stderr:\n{review_stderr.strip()[-2000:]}"])
            parts.extend(
                [
                    "",
                    "Fix every concrete failure, keep changes within scope, and rerun checks.",
                ]
            )
            feedback.write_text("\n".join(parts), encoding="utf-8")
            if attempt < MAX_ATTEMPTS:
                set_state("build")

        raise RuntimeError("Checks, E2E, or review did not pass after the maximum number of attempts")

    except Exception as exc:
        log(f"Build loop failed: {exc}")
        try:
            if has_commit:
                failure_sha = head_sha or run(["git", "rev-parse", "HEAD"], check=False).stdout.strip()
                if failure_sha:
                    set_status(
                        failure_sha,
                        "failure",
                        "Factory checks or review failed",
                        pr_number,
                    )
            run_url = workflow_run_url()
            failure_body = "\n".join(
                [
                    "### Factory blocked",
                    "",
                    f"Issue #{ISSUE_NUMBER} did not complete: {exc}",
                    f"Workflow run: {run_url}" if run_url else "",
                    "",
                    "### Needs human action",
                    "",
                    "1. Review the failure details" + (f" and PR {pr_url}" if pr_url else "") + ".",
                    "2. If scope or plan needs to change, comment `/factory clarify` or `/factory ready` on the issue.",
                    "3. Retry the existing branch with `/factory build` on the issue or PR.",
                    "",
                ]
            )
            issue_comment(failure_body)
            if pr_number:
                pr_comment(pr_number, failure_body)
            set_state("blocked")
        except Exception as report_exc:  # pragma: no cover - best effort reporting
            log(f"Could not report failure cleanly: {report_exc}")
        return 1
    finally:
        try:
            cleanup_parked_runs()
        except Exception as cleanup_exc:  # pragma: no cover - best effort cleanup
            log(f"Could not clean up parked workflow runs: {cleanup_exc}")


if __name__ == "__main__":
    sys.exit(main())
