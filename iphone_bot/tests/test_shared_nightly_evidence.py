import unittest
from iphone_bot import nba_standard_quote_archive as archive
from iphone_bot.shared_nightly_evidence import verify
from iphone_bot.tests.test_nba_prospective_comparisons import quote, final, pc, INDEX, AFTER, PRETIP

DAY = '2026-12-13'


def fixtures():
    q = quote()
    original = archive.freeze([q],DAY,PRETIP)
    records = pc.freeze([q],now=PRETIP)
    audit = pc.audit(records,[final()],INDEX,AFTER)
    return {
        "nightly_grade_health.json": dict(game_date_eastern=DAY, ai_forecasts_fully_accounted_for=True,
            ai_forecasts_recorded=1, ai_forecasts_graded=1, capture_missing=True),
        "production_grading_reconciliation.json": dict(checked_at=AFTER.isoformat(), game_date_eastern=DAY,
            status="READY", blockers={}, uses_real_verified_final_sources_only=True,
            ai_only=dict(unresolved=0, overdue=0, frozen=1, graded=1, verified_exclusion=0)),
        "automatic_line_coverage.json": dict(generated_at=AFTER.isoformat(),schema="AUTOMATIC_STANDARD_LINE_COVERAGE_V1",
            input_errors=[],games=[dict(sport="NBA",date_eastern=DAY,game_id=q["canonical_game_id"],
            away="New Orleans Pelicans",home="Sacramento Kings",game_has_capture_proof=True,
            start=q["event_start"],originally_saved_pretip_quotes=1,missing_reasons=[])]),
        "official_nba_game_ids.json":dict(games=list(INDEX)),
        "nba/standard-quotes/"+DAY+".json":original,
        "comparison_archive":records,
        "nba_prospective_comparison_audit.json":audit,
        "verified_final_player_cache.json":dict(rows=[final()])}


class EvidenceTests(unittest.TestCase):
    def test_research_proof_stays_separate(self):
        data=verify(fixtures(),DAY,AFTER)
        self.assertTrue(data["legacy_capture_missing"] and data["research_only"])
        self.assertEqual(data["graded"],1)
        self.assertFalse(data["provider_board_complete"])

    def test_quote_only_counts_separately(self):
        f=fixtures()
        key="nba/standard-quotes/"+DAY+".json"
        q=quote()
        q.pop("model_attachment")
        q["player"]="Other Player"
        f[key]=archive.freeze([q],DAY,PRETIP,previous=f[key])
        f["automatic_line_coverage.json"]["games"][0].update(originally_saved_pretip_quotes=2,
            missing_reasons=["MODEL_MISSING_FOR_SOME_SOURCE_QUOTES"])
        data=verify(f,DAY,AFTER)
        self.assertEqual((data["graded"],data["quotes_without_forecast"]),(1,1))

    def test_missing_game_final_and_corruption_are_failures(self):
        for change in (
            lambda d:d["official_nba_game_ids.json"]["games"].append(dict(date=DAY,away="UTA",home="PHX")),
            lambda d:d["verified_final_player_cache.json"]["rows"].clear(),
            lambda d:d["automatic_line_coverage.json"]["games"].clear(),
            lambda d:d["comparison_archive"]["records"][0]["quote"].update(line=13),
            lambda d:d["production_grading_reconciliation.json"]["ai_only"].update(unresolved=1),
            lambda d:d["nba_prospective_comparison_audit.json"]["outcomes"][0].update(actual=0),
            lambda d:d["automatic_line_coverage.json"].update(generated_at=PRETIP.isoformat())):
            f=fixtures()
            change(f)
            with self.assertRaises(ValueError):
                verify(f,DAY,AFTER)
