"""Replay one generated commit over unrelated changes, never over newer inputs."""
from fnmatch import fnmatchcase
import subprocess
import sys
from pathlib import Path

MAX_PUBLISH_BLOB_BYTES = 100 * 1024 * 1024
LEARNING_STORAGE_REJECTED = 76

COMPARISONS = ("docs/nba_odds_github_board.json", "docs/nba_current_comparison_status.json",
               "data/nba/research/exact_line_model_comparisons.json", "docs/nba_prospective_comparison_audit.json",
               "docs/nba_research_recent_results.json")
OUTPUTS = {"nightly_grades": ("docs/nightly_grade_health.json",),
           "learning": ("data/model_lab/feeds.json", "data/model_lab/frozen_v2/", "docs/model_learning.json", "docs/nba_model_persistence.json",
                         "data/model_lab/calibration_trials.json",
                         "data/model_lab/slips.json", "docs/slip_value.json",
                         "data/model_lab/market_learning.json", "docs/market_intelligence.json",
                         "data/goblin/frozen_evidence.json", "data/goblin/frozen_evidence.json.gz", "data/goblin/combined_vectors/", "docs/goblin_candidates.json", "docs/goblin_browser.json", "docs/nba_goblin_results.json"),
           "form": ("docs/current_form.json",),
           "comparisons": COMPARISONS,
           "coverage": ("docs/automatic_line_coverage.json", "docs/odds_slate_health.json"),
           "lifecycle": ("docs/pregame_lifecycle_readiness.json",),
           "capture": ("docs/tonight_capture_gradeability.json", "docs/primary_model_missing_diagnostics.json"),
           "game_predictions": ("data/game_predictions/observations.json", "data/game_predictions/evidence.json",
                                "docs/game_predictions.json"),
         "readiness": ("docs/production_readiness.json","docs/dames-picks/app_release_gate.json",
                         "docs/nba_scoreboard_independent.json","docs/nba_player_tracking_independent.json")}
SHARED = ("iphone_bot/", "scripts/", "learning/", ".github/workflows/", "docs/nba_schedule.json",
          "docs/injury_context.json", "docs/ai_projection_fallback.json", "docs/verified_final_player_cache.json",
          "docs/official_nba_game_ids.json", "docs/verified_nba_roster_departures.json",
          "data/nba/research/exact_line_model_comparisons.json", "docs/nba_odds_github_board.json")
EXTRA = {"nightly_grades": ("docs/paper_pick_ledger.json", "docs/prizepicks_research_ledger.json",
                            "docs/prizepicks_research_results.json", "docs/current_form.json",
                            "docs/ai_no_line_pregame_archive.json", "docs/ai_forecast_grade_status.json",
                            "docs/ai_forecast_today_grade_status.json", "docs/ai_forecast_grade_status_????-??-??.json"),
         "learning": ("docs/nfl/data/", "docs/ai_forecast_actual_ledger.json", "data/nfl/private/",
                      "data/nba/tracking/", "data/model_lab/", "docs/market_quote_collection.json",
                      "docs/ai_no_line_pregame_archive.json"),
         "form": ("docs/nba_season_schedule_2026_27.json",
                  "docs/nba/verified_historical_start_revisions.json"),
         # Observation and evidence outputs are inputs on the next run, so a
         # concurrent writer requires reloading main and recomputing.
         "game_predictions": ("game_predictions/", "data/model_lab/feeds.json",
                              "docs/nba_season_schedule_2026_27.json",
                              "docs/nfl/data/schedule_2026.json",
                              "docs/nfl/data/verified_inactives_2026.json",
                              "docs/nfl/data/game_availability_2026.json"),
         "comparisons": ("docs/ai_no_line_pregame_archive.json", "docs/nba/standard-quotes/",
                         "docs/nba_current_comparison_status.json", "docs/nba_prospective_comparison_audit.json"),
         "coverage": ("docs/nba/standard-quotes/", "docs/nfl/data/",
                      "docs/nba_season_schedule_2026_27.json", "docs/verified_official_nba_fixtures.json",
                      "docs/nba/verified_historical_start_revisions.json",
                      "docs/odds_compact.json", "docs/odds_fetch_status.json", "docs/ai_pregame_archive.json"),
         "lifecycle": ("docs/nba/standard-quotes/", "docs/nfl/data/",
                       "docs/nba_season_schedule_2026_27.json", "docs/verified_official_nba_fixtures.json",
                       "docs/nba/verified_historical_start_revisions.json",
                       "docs/ai_no_line_pregame_archive.json", "docs/ai_forecast_actual_ledger.json",
                       "docs/current_form.json", "docs/ai_projection_form_evidence.json"),
         # Both capture reports read the immutable source board, exact forecast
         # history, current eligibility inputs, and the independent calendars.
         # A change to any of these requires a fresh computation, not a rebase.
         "capture": ("docs/nba/", "docs/nfl/data/", "docs/nba_season_schedule_2026_27.json",
                     "docs/verified_official_nba_fixtures.json", "docs/current_form.json",
                     "docs/ai_projection_form_evidence.json", "docs/ai_no_line_pregame_archive.json",
                     "docs/ai_forecast_actual_ledger.json", "docs/prizepicks_pregame_line_archive.json",
                     "docs/lagged_matchup_all_market_ledger.json", "docs/lagged_matchup_live_all_markets.json",
                     "docs/standard_quote_ai_research_archive.json", "src/"),
         "readiness": (
             "research/intelligence_comparison_history.py",
             "docs/prizepicks_site.json",
             "docs/nightly_grade_health.json",
             "docs/live_player_tracking.json",
             "docs/data.json",
             "docs/ai_comparisons.json",
             "docs/verified_official_nba_fixtures.json",
             "docs/ai_prizepicks_quick_join_health.json",
             "docs/tonight_capture_gradeability.json",
             "docs/dames-picks/browser_readiness.json",
             "docs/dames-picks/published_pick_settlement.json",
             "docs/nba_schedule_horizon_audit.json",
             "docs/automatic_line_coverage.json",
             "docs/current_form.json",
             "docs/ai_projection_form_evidence.json",
             "docs/ai_no_line_pregame_archive.json",
             "docs/nba/standard-quotes/",
             "docs/production_grading_reconciliation.json",
             "docs/nba/verified_historical_start_revisions.json",
             "docs/nba_prospective_comparison_audit.json",
             "docs/dames-picks/index.html",
             "docs/dames-picks/unified_readiness.json",
             "docs/ai_forecast_coverage_audit.json",
             "docs/nfl/data/",
         )}


def matches(path, patterns):
    return any(path.startswith(p) if p.endswith("/") else fnmatchcase(path, p) for p in patterns)


def publish(kind, repo=Path("."), retries=4):
    def git(*args, check=True):
        return subprocess.run(["git",*args],cwd=repo,capture_output=True,text=True,check=check)

    def changed(before,after):
        return set(git("diff","--name-only","--no-renames","-z",before,after).stdout.split("\0"))-{""}

    outputs = OUTPUTS[kind]
    if git("status","--porcelain","--untracked-files=no").stdout.strip():
        return 75
    if len(git("rev-list","--parents","-1","HEAD").stdout.split()) != 2:
        return 75
    files = changed("HEAD^","HEAD")
    if not files or not all(matches(p,outputs) for p in files):
        return 75
    # Check only changed blobs before the first learning push. Existing large
    # immutable history need not be downloaded or rewritten.
    if kind == "learning":
        tree = git("ls-tree", "-r", "-l", "-z", "HEAD", "--", *sorted(files)).stdout
        for entry in filter(None, tree.split("\0")):
            metadata, path = entry.split("\t", 1)
            mode, object_type, oid, size = metadata.split()
            if object_type == "blob" and int(size) > MAX_PUBLISH_BLOB_BYTES:
                print(f"Learning publication blocked: GitHub file limit exceeded ({path}: {size} bytes)")
                return LEARNING_STORAGE_REJECTED
    snapshot = git("rev-parse","HEAD").stdout.strip()
    for attempt in range(retries+1):
        pushed = git("push","origin","HEAD:main",check=False)
        if pushed.returncode == 0:
            print("Published",kind,"after",attempt,"unrelated advances")
            return 0
        # Never echo remote stdout/stderr: it may include credentials or
        # sensitive URLs. Only report recognized, fixed rejection categories.
        rejection = (pushed.stderr or "").lower()
        # Large-file advisories can accompany an unrelated failed ref
        # update. Keep hard or ambiguous size rejections terminal. Only
        # a confirmed race plus warning-only GH001 can use normal retries.
        race = ("non-fast-forward" in rejection or "fetch first" in rejection or
                any("cannot lock ref 'refs/heads/main'" in line and "is at " in line
                    and "but expected " in line for line in rejection.splitlines()))
        advisory_race = (kind == "learning" and race and
                         all(line.strip().startswith(("remote: warning: gh001:", "warning: gh001:"))
                             and line.count("gh001") == 1
                             for line in rejection.splitlines() if "gh001" in line))
        if ("exceeds github's file size limit" in rejection or
                ("gh001" in rejection and not advisory_race)):
            print("Publication rejected: GitHub file size limit")
            if kind == "learning":
                return LEARNING_STORAGE_REJECTED
        elif "gh006" in rejection or "gh013" in rejection:
            print("Publication rejected: GitHub branch or repository rules")
        elif "authentication failed" in rejection or "permission denied" in rejection:
            print("Publication rejected: authentication or permission")
        elif race:
            print("Publication rejected: concurrent main advance")
        else:
            print("Publication rejected: unclassified Git push failure")
        if attempt==retries:
            break
        git("fetch","--no-tags","origin","main")
        # Compare exact trees. No history walk is needed in Actions shallow checkouts.
        incoming = changed("HEAD^","FETCH_HEAD")
        if not incoming:
            print("Publication failed without an incoming tree change; inspect the rejection category")
            return 75
        if any(matches(p,SHARED+EXTRA[kind]+outputs) for p in incoming):
            print("Publication requires recomputation from current main")
            return 75
        if git("-c","rerere.enabled=false","rebase","--onto","FETCH_HEAD","HEAD^",check=False).returncode:
            git("rebase","--abort",check=False)
            return 75
        if changed("HEAD^","HEAD")!=files or changed(snapshot,"HEAD") & files:
            return 75
    return 75


if __name__=="__main__":
    sys.exit(publish(sys.argv[1]))
