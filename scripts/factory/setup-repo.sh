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

label "factory:epic" "6f42c1" "Epic container for a staged roadmap; never add factory:<state> labels"
label "factory:intake" "0e8a16" "Maintainer-approved issue; applying this label starts Clarifier intake"
label "factory:needs-info" "fbca04" "Clarifier posted questions or context; waiting for human input"
label "factory:ready" "1d76db" "Human approved the clarified scope; planner may start"
label "factory:plan" "5319e7" "Planner is preparing the GitHub plan comment"
label "factory:build" "0075ca" "Builder and Reviewer are implementing and checking the plan"
label "factory:review" "fbca04" "Automated checks and review passed; awaiting human review and merge"
label "factory:blocked" "b60205" "Factory needs human intervention"
label "factory:done" "0e8a16" "Implementation merged and issue complete"
label "factory:retrospective" "5319e7" "Weekly AI factory retrospective and improvement suggestions"

# Remove retired factory state labels if they still exist.
for legacy in factory:spec factory:spec-review factory:spec-change factory:verify factory:archive; do
  gh label delete "$legacy" --repo "$REPO" --yes >/dev/null 2>&1 || true
done

if [[ "$PROTECT" == "true" ]]; then
  existing_contexts=$(gh api \
    "repos/$REPO/branches/main/protection" \
    --jq '.required_status_checks.contexts // []' 2>/dev/null || echo '[]')
  contexts_json=$(python3 - "$existing_contexts" <<'PY'
import json
import sys

try:
    contexts = json.loads(sys.argv[1])
except ValueError:
    contexts = []
if not isinstance(contexts, list):
    contexts = []
if "factory/gate" not in contexts:
    contexts.append("factory/gate")
print(json.dumps(sorted(contexts)))
PY
)
  if gh api \
    --method PUT \
    "repos/$REPO/branches/main/protection" \
    --input - >/dev/null 2>&1 <<JSON
{
  "required_status_checks": {
    "strict": false,
    "contexts": ${contexts_json}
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
