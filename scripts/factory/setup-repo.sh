#!/usr/bin/env bash
set -euo pipefail

# Create/update the factory labels and optionally enable the main branch gate.
# Usage: scripts/factory/setup-repo.sh [--protect]
# Requires gh authentication with repository admin access.

REPO="${GITHUB_REPOSITORY:-$(gh repo view --json nameWithOwner --jq .nameWithOwner 2>/dev/null || true)}"
if [[ -z "$REPO" ]]; then
  echo "Could not determine repository. Set GITHUB_REPOSITORY=owner/repo or run from a gh-authenticated checkout." >&2
  exit 1
fi
PROTECT=false
if [[ "${1:-}" == "--protect" ]]; then
  PROTECT=true
fi

label() {
  gh label create "$1" \
    --repo "$REPO" \
    --color "$2" \
    --description "$3" \
    --force >/dev/null
  echo "label $1"
}

label "factory:intake" "0e8a16" "Maintainer-approved issue; applying this label starts Clarifier intake"
label "factory:needs-info" "fbca04" "Clarifier posted questions or context; waiting for human input"
label "factory:ready" "1d76db" "Human approved the clarified scope; planner may start"
label "factory:spec" "5319e7" "Planner is preparing or revising the OpenSpec spec"
label "factory:spec-review" "6f42c1" "Spec PR is open at the intent gate"
label "factory:spec-change" "d93f0b" "Implementation found a plan problem; return to spec gate"
label "factory:build" "0075ca" "Builder is implementing the merged spec"
label "factory:verify" "c2e0c6" "Implementation is being verified"
label "factory:review" "fbca04" "Automated verification passed; awaiting human review and merge"
label "factory:archive" "006b75" "Implementation merged; archiving the OpenSpec change"
label "factory:blocked" "b60205" "Factory needs human intervention"
label "factory:done" "0e8a16" "Implementation and archive are complete"
label "factory:retrospective" "5319e7" "Weekly AI factory retrospective and improvement suggestions"

if [[ "$PROTECT" == "true" ]]; then
  if gh api \
    --method PUT \
    "repos/$REPO/branches/main/protection" \
    --input - >/dev/null 2>&1 <<'JSON'
{
  "required_status_checks": {
    "strict": false,
    "contexts": ["factory/gate"]
  },
  "enforce_admins": false,
  "required_pull_request_reviews": {
    "required_approving_review_count": 1,
    "dismiss_stale_reviews": true,
    "require_code_owner_reviews": false
  },
  "restrictions": null,
  "allow_force_pushes": false,
  "allow_deletions": false
}
JSON
  then
    echo "main branch protection enabled: pull request + approval + factory/gate"
  else
    echo "Warning: native branch protection requires GitHub Pro/Team or a public repo."
    echo "         Keeping PR gates workflow-enforced on this private free repo."
  fi
fi

echo "Factory repo setup complete for $REPO."

# Required for factory workflows to open pull requests with GITHUB_TOKEN.
# Workflows keep explicit minimal permissions; the repo default stays read-only.
if gh api \
  --method PUT \
  "repos/$REPO/actions/permissions/workflow" \
  --input - >/dev/null 2>&1 <<'JSON'
{
  "default_workflow_permissions": "read",
  "can_approve_pull_request_reviews": true
}
JSON
then
  echo "Enabled GitHub Actions pull request creation (workflows cannot approve/merge themselves)."
else
  echo "Warning: could not update Actions workflow PR permissions; enable 'Allow GitHub Actions to create and approve pull requests' in repository settings."
fi
