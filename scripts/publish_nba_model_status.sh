#!/usr/bin/env bash
# Recompute against each new main, never replay an obsolete readiness report.
set -euo pipefail
for attempt in 1 2 3 4 5; do
  if git fetch --no-tags origin main; then
    git checkout --detach FETCH_HEAD
    python3 iphone_bot/check_models.py
    git add -- docs/model_status.json
    if git diff --cached --quiet; then exit 0; fi
    git commit -m 'Update AI model readiness status'
    if git push origin HEAD:main; then exit 0; fi
  fi
  if [ "$attempt" -lt 5 ]; then sleep "$attempt"; fi
done
exit 1
