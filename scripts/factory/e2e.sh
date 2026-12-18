#!/usr/bin/env bash
set -euo pipefail

# Project-specific deterministic E2E checks for the factory.
#
# The factory runs this automatically after checks.sh passes on a conflict-free
# branch. Keep it non-interactive and safe to rerun.
#
# Agents cannot edit this file (see check_scope.py), so only humans change it.
# See docs/factory-hooks.md for the factory hook contract.

status=0

run() {
  echo "\$ $*"
  if ! "$@"; then
    status=1
  fi
}

# Auto-detect an npm e2e script when a package.json is present.
if [[ -f package.json ]] && command -v node >/dev/null 2>&1; then
  if node -e 'const p = require("./package.json"); process.exit(p.scripts && p.scripts.e2e ? 0 : 1)'; then
    run npm run e2e
  else
    echo "No npm e2e script configured; skipping E2E."
  fi
else
  echo "No npm e2e script configured; skipping E2E."
fi

exit "$status"
