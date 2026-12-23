import copy,json,unittest
from iphone_bot import publish_current_nba_comparisons as pub
from iphone_bot import nba_prospective_comparisons as models
from iphone_bot import nba_standard_quote_archive as source
from iphone_bot import nba_market_projection_join as join

class CrossfeedDedup(unittest.TestCase):
    def test_exact_duplicate_collapses_only_with_both_source_receipts_and_first_freeze(self):
        data=json.loads((join.ROOT/"docs/nba/reviewed_prequote_forecasts.json").read_text())
        row=next(r for r in data["forecasts"] if r["quote"]["player"]=="Paul Reed Jr")
        q=row["quote"]; proof=row["identity_corroboration"]; p=proof["provider_quote"]
        first={**p,"model_attachment":proof["provider_attachment"]}
        now=join.when("2026-12-23T21:54:00Z")
        fixture={"id":q["canonical_game_id"],"start":q["event_start"],"away":"Detroit Pistons","home":"Atlanta Hawks","away_abbreviation":"DET","home_abbreviation":"ATL","game_state":"pre"}
        schedule={"coverage_complete":True,"games":[fixture],"generated_at":now.isoformat(),"dates_eastern":["2026-12-23"]}
        injuries={"status":"OFFICIAL_NBA_REPORT_VERIFIED","injury_data_verified":True,"source_pdf":row["availability"]["source"],"report_issued_at":row["availability"]["observed_at"],"players":[{"player_id":"1","team":"DET","game_date":"2026-12-23","status":"OUT"}]}
        later={**q,"model_attachment":join.attachment(q,schedule,[],injuries,now)}
        self.assertTrue(models.valid_comparison(later,now))
        first_frozen=models.freeze([first],now=now)
        raw=source.freeze([first,q],"2026-12-23",now)
        proof_input={"nba/standard-quotes/2026-12-23.json":raw}
        rows=[first,later]; orig=copy.deepcopy(rows); old=copy.deepcopy(first_frozen); history=copy.deepcopy(proof_input)
        result,n=pub.collapse_saved_crossfeed_duplicates(rows,first_frozen,proof_input,now)
        self.assertEqual((result,n),([later],1))
        self.assertEqual((rows,first_frozen,proof_input),(orig,old,history))
        self.assertEqual(models.freeze(result,first_frozen,now),first_frozen)
        self.assertEqual(pub.collapse_saved_crossfeed_duplicates(rows,first_frozen,{},now),(rows,0))
        bad=copy.deepcopy(proof_input);bad["nba/standard-quotes/2026-12-23.json"]["records"].pop()
        self.assertEqual(pub.collapse_saved_crossfeed_duplicates(rows,first_frozen,bad,now),(rows,0))
        self.assertEqual(pub.collapse_saved_crossfeed_duplicates(rows,{"schema":models.SCHEMA,"records":[]},proof_input,now),(rows,0))
        book={"schema":1,"source":"the_odds_api","generated_at":now.isoformat(),"quotes":[first,q]}
        out,arch,report=pub.build(book,schedule,[],injuries,first_frozen,now,history_inputs=proof_input)
        self.assertEqual(len(out["quotes"]),1)
        self.assertEqual(report["collapsed_verified_crossfeed_duplicates"],1)
        self.assertEqual(report["unresolved_quote_only_rows"],0)
        self.assertEqual(arch,first_frozen)
        # Production first frozen record was at 18:47, not the current
        # same-source 20:47 refresh. Keep it and verify all original receipts.
        fixture=json.loads((join.ROOT/"iphone_bot/tests/fixtures/paul_reed_crossfeed_older_frozen.json").read_text())
        historical={"schema":models.SCHEMA,"records":[fixture["first_comparison"]]}
        raw_archive={"schema":source.SCHEMA,"date_eastern":fixture["source_date"],"records":fixture["source_receipts"]}
        history={"nba/standard-quotes/2026-12-23.json":raw_archive}
        snapshot=copy.deepcopy(historical);orig_history=copy.deepcopy(history)
        out,arch,report=pub.build(book,schedule,[],injuries,historical,now,history_inputs=history)
        self.assertEqual(len(out["quotes"]),1)
        self.assertEqual(report["collapsed_verified_crossfeed_duplicates"],1)
        self.assertEqual(arch,snapshot)
        self.assertEqual(history,orig_history)
        # Refuse collapse if first original source proof is removed.
        missing=copy.deepcopy(history)
        original_id=source.identity(fixture["first_comparison"]["quote"])
        missing["nba/standard-quotes/2026-12-23.json"]["records"]=[r for r in raw_archive["records"] if r["quote_id"]!=original_id]
        self.assertEqual(pub.collapse_saved_crossfeed_duplicates(rows,historical,missing,now),(rows,0))

if __name__=="__main__":unittest.main()
