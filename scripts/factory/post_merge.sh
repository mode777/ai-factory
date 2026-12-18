#!/usr/bin/env bash
set -euo pipefail

# Project-specific post-merge actions for auto-merged factory PRs.
# See docs/factory-hooks.md for the factory hook contract.
#
# Events created by GITHUB_TOKEN merges do not trigger new push workflows.
# Add project deployment dispatches here when needed, for example:
#   gh workflow run deploy.yml --repo "$GITHUB_REPOSITORY" --ref main
pr="${1:-unknown}"
echo "No project post-merge hook configured for PR #${pr}."
