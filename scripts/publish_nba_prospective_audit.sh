#!/usr/bin/env bash
# Regenerate the research report from the latest committed finals after any race.
# A partial or obsolete audit can never replace a newer main.
set -euo pipefail
for attempt in 1 2 3 4 5 6 7; do
  if git fetch --no-tags origin main; then
    git checkout --detach FETCH_HEAD
    python3 -m iphone_bot.nba_prospective_comparisons --audit
    git add -- docs/nba_prospective_comparison_audit.json docs/nba_research_recent_results.json
    if git diff --cached --quiet; then exit 0; fi
    git commit -m 'Audit prospective model comparisons against verified cached NBA finals'
    if git push origin HEAD:main; then exit 0; fi
  fi
  if [ "$attempt" -lt 7 ]; then sleep "$((attempt + RANDOM % 3))"; fi
done
echo '::error::Concurrent publisher prevented safe prospective audit publication'
exit 1
