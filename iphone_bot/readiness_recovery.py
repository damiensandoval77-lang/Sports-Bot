"""Deterministic recovery routing for a degraded NBA readiness report.

No provider calls, mutations, or wagering here. GitHub workflow owns bounded dispatch.
A failed/degraded report remains failed until the next independent verification.
"""
import json
import sys
from pathlib import Path

RECOVERABLE = {
    "schedule": "nba-schedule.yml",
    "season_calendar": "nba-season-horizon-audit.yml",
    "published_pick_settlement": "nba-published-pick-settlement.yml",
    "nightly_grades": "nightly_settlement_health.yml",
    "ai_forecasts": "nba-no-line-daily-projections.yml",
    "prizepicks_lines": "nba-prizepicks-full-slate.yml",
    "pregame_capture": "nba-new-ai-all-markets.yml",
    "public_browser": "verify_unified_dames_browser.yml",
    "scoreboard": "independent_scoreboard_refresh.yml",
    "live_player_stats": "independent_nba_player_boxscores.yml",
}
NO_COST = ("verify_unified_dames_browser.yml", "nba-schedule.yml", "nba-no-line-daily-projections.yml", "nba-prizepicks-site-publish.yml", "nba-new-ai-all-markets.yml",
           "nba-current-exact-line-comparisons.yml",
           "independent_scoreboard_refresh.yml", "independent_nba_player_boxscores.yml",
           "nba-live-tracker-backup.yml", "nba-season-horizon-audit.yml",
           "nba-published-pick-settlement.yml", "nightly_settlement_health.yml",
           "grade_frozen_ai_forecasts.yml", "nba-prizepicks-research-ledger.yml",
           "nba-prospective-comparison-audit.yml", "authoritative-nba-grading-reconciliation.yml")

def recovery_targets(report):
    components = report.get("components")
    if not isinstance(components, dict):
        return []
    shared = isinstance(report.get("active_standard_source"), dict)
    # A delayed hourly cron can miss the 120-minute freshness limit. Start
    # the existing free producer early. It refreshes fixtures as well as
    # forecasts and still passes through the workflow's dedup and cooldown.
    expiring = set()
    if shared and report.get("upcoming_games", 0) > 0:
        for key in ("schedule", "ai_forecasts"):
            row = components.get(key)
            if (isinstance(row, dict) and row.get("required") is True and row.get("state") == "READY"
                    and type(row.get("age_minutes")) in (int, float) and row["age_minutes"] >= 90):
                expiring.add(key)
        if "ai_forecasts" in expiring:
            expiring.discard("schedule")
    if report.get("status") == "READY":
        return [RECOVERABLE[key] for key in sorted(expiring)]
    failed = {key for key, value in components.items()
              if isinstance(value, dict) and value.get("required") is True
              and value.get("state") in ("BLOCKED", "DEGRADED")}
    failed.update(expiring)
    out = []
    # These required inputs previously went red without any recovery route.
    # Refresh real fixtures at any time; no-line generation is pretip only.
    if "schedule" in failed:
        out.append(RECOVERABLE["schedule"])
    # Refresh the audit itself, not a different source producer.
    if "season_calendar" in failed:
        out.append(RECOVERABLE["season_calendar"])
    if "published_pick_settlement" in failed:
        out.append(RECOVERABLE["published_pick_settlement"])
    if "nightly_grades" in failed:
        reasons=components["nightly_grades"].get("reasons") or []
        # Historical absent captures cannot be repaired after tipoff.
        if any(x in reasons for x in ("STALE_SOURCE","MISSING_OR_INVALID_TIMESTAMP",
                "FUTURE_TIMESTAMP_INVALID","WRONG_GRADING_DATE","OVERDUE_GRADING",
                "PREVIOUS_DAY_AI_GRADING_INCOMPLETE","MISSING_PREVIOUS_DAY_AI_GRADE_REPORT")):
            out.append(RECOVERABLE["nightly_grades"])
        if {"PREVIOUS_DAY_AI_GRADING_INCOMPLETE","MISSING_PREVIOUS_DAY_AI_GRADE_REPORT"} & set(reasons):
            out.append("grade_frozen_ai_forecasts.yml")
        if "OVERDUE_GRADING" in reasons:
            out.append("nba-prizepicks-research-ledger.yml")
        if shared and "SHARED_NIGHTLY_EVIDENCE_UNVERIFIED" in reasons:
            # Refresh only derived grading proof from existing source receipts
            # and verified final caches. Missing historical captures still fail;
            # no provider refresh or late forecast creation is authorized.
            out.extend(("nba-prospective-comparison-audit.yml",
                        "authoritative-nba-grading-reconciliation.yml"))
    if "ai_forecasts" in failed and report.get("upcoming_games", 0) > 0:
        out.append(RECOVERABLE["ai_forecasts"])
    if "prizepicks_lines" in failed and report.get("upcoming_games", 0) > 0 and not shared:
        out.append(RECOVERABLE["prizepicks_lines"])
    # A feed publisher cannot refresh the real DOM verification receipt.
    # Recheck the deployed app; failure remains visible until it actually passes.
    if "public_browser" in failed:
        out.append(RECOVERABLE["public_browser"])
    # Never leave an in-progress game waiting for a user to refresh the live
    # feeds. These free source collectors preserve only verified observations.
    if "scoreboard" in failed:
        out.append(RECOVERABLE["scoreboard"])
    if "live_player_stats" in failed:
        out.append(RECOVERABLE["live_player_stats"])
        # An official-feed outage needs an independent verified fallback, not
        # repeated retries against only the same unavailable provider.
        out.append("nba-live-tracker-backup.yml")
    # Rerunning a capture audit cannot repair absent frozen projections.
    # Route pretip gaps to model generation and verify in the next audit.
    if "pregame_capture" in failed and report.get("upcoming_games", 0) > 0 and not shared:
        out.append(RECOVERABLE["pregame_capture"])
    # The shared collector has its own budgeted clock. A health check must not
    # spend another provider credit or wake a retired feed. This publisher only
    # attaches eligible, already captured forecasts and preserves original times.
    if (shared and report.get("upcoming_games", 0) > 0
            and {"pregame_capture", "current_standard_model_comparisons"} & failed
            and report["active_standard_source"].get("source_quotes", 0) > 0):
        out.append("nba-current-exact-line-comparisons.yml")
    return out

def main():
    report = json.loads(Path(sys.argv[1]).read_text())
    for workflow in recovery_targets(report):
        print(workflow)

if __name__ == "__main__":
    main()
