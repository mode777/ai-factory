#!/usr/bin/env python3
"""Orchestrate the Builder -> Verifier loop for a merged OpenSpec spec PR.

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
REPO = os.environ.get("GITHUB_REPOSITORY", "")
ISSUE_NUMBER = os.environ.get("ISSUE_NUMBER", "")
CHANGE_ID = os.environ.get("CHANGE_ID", "")
BRANCH = os.environ.get("BRANCH", "")
TEMP = Path(tempfile.gettempdir()) / "factory-build"
TEMP.mkdir(parents=True, exist_ok=True)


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


def set_status(sha: str, state: str, description: str, pr_number: str = "") -> None:
    args = [
        "python3",
        "scripts/factory/post_status.py",
        "--sha",
        sha,
        "--state",
        state,
        "--description",
        description,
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
) -> None:
    cmd = [
        sys.executable,
        "scripts/factory/build_prompt.py",
        "--role",
        role,
        "--issue",
        ISSUE_NUMBER,
        "--change-id",
        CHANGE_ID,
        "--attempt",
        str(attempt),
        "--output",
        str(output),
    ]
    if feedback and feedback.exists():
        cmd.extend(["--feedback-file", str(feedback)])
    for path in conflict_files or []:
        cmd.extend(["--conflict-file", path])
    run(cmd)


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


def deterministic_checks() -> tuple[bool, str]:
    commands = [
        (["bash", "scripts/factory/checks.sh"], "scripts/factory/checks.sh"),
        (["openspec", "validate", CHANGE_ID, "--strict"], f"openspec validate {CHANGE_ID} --strict"),
    ]
    lines: list[str] = []
    ok = True

    for args, label in commands:
        result = run(args, check=False)
        lines.append(f"$ {label}")
        if result.stdout.strip():
            lines.append(result.stdout.strip())
        if result.stderr.strip():
            lines.append(result.stderr.strip())
        lines.append(f"exit={result.returncode}")
        lines.append("")
        if result.returncode != 0:
            ok = False

    list_result = run(["openspec", "list", "--json"], check=False)
    lines.append("$ openspec list --json")
    lines.append(list_result.stdout.strip() or list_result.stderr.strip())
    if list_result.returncode != 0:
        ok = False
        lines.append("Task completeness check: FAILED (could not list changes)")
    else:
        try:
            data = json.loads(list_result.stdout)
            item = next(
                (change for change in data.get("changes", []) if change.get("name") == CHANGE_ID),
                None,
            )
            if not item:
                ok = False
                lines.append(f"Task completeness check: FAILED (change {CHANGE_ID} not found)")
            else:
                total = int(item.get("totalTasks", 0))
                completed = int(item.get("completedTasks", 0))
                if total <= 0 or completed != total:
                    ok = False
                    lines.append(
                        f"Task completeness check: FAILED ({completed}/{total} tasks checked)"
                    )
                else:
                    lines.append(f"Task completeness check: PASSED ({completed}/{total} tasks checked)")
        except (ValueError, TypeError) as exc:
            ok = False
            lines.append(f"Task completeness check: FAILED ({exc})")

    lines.append("")
    return ok, "\n".join(lines).strip()


def parse_verdict(response: str) -> str:
    matches = re.findall(r"^FACTORY_VERDICT:\s*(PASS|FAIL)\s*$", response, flags=re.MULTILINE)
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
                "## OpenSpec change",
                "",
                f"- Change: `{CHANGE_ID}`",
                f"- Spec PR branch: `factory/spec/issue-{ISSUE_NUMBER}`",
                "",
                "## Factory gates",
                "",
                "- Automated verification must pass and publish `factory/gate`.",
                "- Human review and approval are required before merge.",
                "",
                f"Refs #{ISSUE_NUMBER}",
                "",
                "The issue stays open through implementation and archive; the maintainer closes it explicitly after finalization.",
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
    if not all([REPO, ISSUE_NUMBER, CHANGE_ID, BRANCH]):
        raise SystemExit("Missing required factory environment variables")

    log(f"Building change {CHANGE_ID} for issue #{ISSUE_NUMBER} on branch {BRANCH}")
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
                    feedback = TEMP / f"feedback-{attempt}.md"
                    feedback.write_text(
                        "Builder produced no working-tree changes on this attempt. "
                        "Continue or complete the implementation tasks; do not stop without changes.",
                        encoding="utf-8",
                    )
                    if attempt == MAX_ATTEMPTS:
                        raise RuntimeError("Builder produced no changes on the final attempt")
                    run(["git", "reset", "--hard", "HEAD"])
                    run(["git", "clean", "-fd"])
                    continue
                log("No Builder edits, but the branch advanced from latest main; continuing to verification.")

            if git_has_changes() or merge_in_progress():
                run(["git", "add", "-A"])
                message = (
                    f"impl: issue #{ISSUE_NUMBER}"
                    if attempt == 1
                    else f"fix: issue #{ISSUE_NUMBER} verification attempt {attempt}"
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
                    "--change-id",
                    CHANGE_ID,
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

            log(f"=== Verifier attempt {attempt}/{MAX_ATTEMPTS} ===")
            verifier_prompt = TEMP / f"verifier-{attempt}.md"
            verifier_out = TEMP / f"verifier-{attempt}-response.md"
            verifier_err = TEMP / f"verifier-{attempt}-error.log"
            build_prompt("verifier", attempt, verifier_prompt)
            vcode, vstdout, vstderr = run_agent(
                "factory-verifier", verifier_prompt, verifier_out, verifier_err
            )
            log(vstdout[-6000:])
            if vstderr.strip():
                log("[verifier stderr]\n" + vstderr[-2000:])
            verdict = parse_verdict(vstdout) if vcode == 0 else f"ERROR({vcode})"
            log(f"Verifier verdict: {verdict}; deterministic checks: {'PASS' if checks_ok else 'FAIL'}")

            report = "\n".join(
                [
                    f"### Factory Verifier — attempt {attempt}/{MAX_ATTEMPTS}",
                    "",
                    "**Deterministic checks**",
                    "",
                    "```text",
                    checks_log,
                    "```",
                    "",
                    "**Independent verifier report**",
                    "",
                    vstdout.strip() or "_No verifier output was produced._",
                    "",
                    f"**Decision:** `{verdict}`",
                    "",
                ]
            )
            pr_comment(pr_number, report)

            # Remove any test artifacts before the next attempt.
            run(["git", "reset", "--hard", "HEAD"], check=False)
            run(["git", "clean", "-fd"], check=False)

            if checks_ok and verdict == "PASS":
                set_status(head_sha, "success", "Factory verification passed", pr_number)
                summary = "\n".join(
                    [
                        f"### Factory Builder / Verifier passed for #{ISSUE_NUMBER}",
                        "",
                        f"- PR: {pr_url}",
                        f"- Commit: `{head_sha}`",
                        f"- OpenSpec change: `{CHANGE_ID}`",
                        "",
                        "### Needs human action",
                        "",
                        "Human approval is required before merging:",
                        f"1. Review and approve {pr_url}.",
                        "2. Confirm the required `factory/gate` check is passing, then merge the PR.",
                        "3. Merging starts the archive workflow automatically; the issue stays open until the maintainer closes it explicitly.",
                        "",
                        (builder_out.read_text(encoding="utf-8", errors="replace").strip()[-4000:] or ""),
                    ]
                )
                issue_comment(summary)
                pr_comment(
                    pr_number,
                    "\n".join(
                        [
                            "### Needs human action",
                            "",
                            "Factory verification passed on this commit. Human approval is required before merge:",
                            "- Review and approve this PR.",
                            "- Confirm `factory/gate` is passing, then merge.",
                            "",
                        ]
                    ),
                )
                set_state("review")
                log("Build and verification completed successfully.")
                return 0

            feedback = TEMP / f"feedback-{attempt}.md"
            feedback.write_text(
                "\n".join(
                    [
                        f"Attempt {attempt} did not pass verification.",
                        "",
                        "## Deterministic checks",
                        "",
                        "```text",
                        checks_log,
                        "```",
                        "",
                        "## Verifier report",
                        "",
                        vstdout.strip() or f"Verifier produced no output (exit {vcode}).",
                        f"\nVerifier stderr:\n{vstderr.strip()[-2000:]}",
                        "",
                        "Fix the concrete failures, keep changes within scope, complete tasks, and rerun tests.",
                    ]
                ),
                encoding="utf-8",
            )
            if attempt < MAX_ATTEMPTS:
                set_state("build")

        raise RuntimeError("Verification did not pass after the maximum number of attempts")

    except Exception as exc:
        log(f"Build loop failed: {exc}")
        try:
            if has_commit:
                head_sha = run(["git", "rev-parse", "HEAD"], check=False).stdout.strip()
                if head_sha:
                    set_status(
                        head_sha,
                        "failure",
                        "Factory verification failed",
                        pr_number,
                    )
            run_url = workflow_run_url()
            failure_body = "\n".join(
                [
                    "### Factory Builder / Verifier blocked",
                    "",
                    f"OpenSpec change `{CHANGE_ID}` did not complete: {exc}",
                    "",
                    f"The issue is labeled `factory:blocked` and automation has stopped.{(f' Workflow run: {run_url}') if run_url else ''}",
                    "",
                    "### Needs human action",
                    "",
                    "1. Review the failure details above" + (f" and PR {pr_url}" if pr_url else "") + ".",
                    "2. Resolve the blocker. If scope or intended behavior needs to change, comment `/factory clarify` or `/factory ready` on the issue to update the plan.",
                    "3. Retry the existing implementation branch by commenting `/factory build` on the issue or PR. The factory merges the latest `main`, lets the Builder resolve merge conflicts automatically, and re-runs checks and verification.",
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


if __name__ == "__main__":
    sys.exit(main())
