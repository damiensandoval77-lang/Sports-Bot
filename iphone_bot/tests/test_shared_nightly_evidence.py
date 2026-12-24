import unittest
from iphone_bot import nba_standard_quote_archive as archive
from iphone_bot.shared_nightly_evidence import verify
from iphone_bot.tests.test_nba_prospective_comparisons import quote, final, pc, INDEX, AFTER, PRETIP, transfer_evidence, complete_absence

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
    def test_pretip_review_requires_both_original_price_and_unchanged_pinned_model(self):
        import json
        from iphone_bot import nba_market_projection_join as join
        evidence=json.loads((join.ROOT/"docs/nba/reviewed_prequote_forecasts.json").read_text())
        raw=evidence["forecasts"][0]["quote"]
        day="2026-12-15"
        before=pc.moment("2026-12-15T23:30:00Z")
        after=pc.moment("2026-12-16T09:00:00Z")
        game=dict(id=raw["canonical_game_id"],start=raw["event_start"],away="Denver Nuggets",
                  home="Portland Trail Blazers",away_abbreviation="DEN",home_abbreviation="POR")
        report=dict(status="OFFICIAL_NBA_REPORT_VERIFIED",injury_data_verified=True,
            source_pdf="https://ak-static.cms.nba.com/referee/injury/Injury-Report_2026-12-15_06_00PM.pdf",
            report_issued_at="2026-12-15T23:00:00Z",players=[dict(player_id="1",team="POR",
                game_date=day,status="OUT")])
        joined=join.attach_rows([raw],dict(games=[game],coverage_complete=True),[],report,before)
        f=fixtures()
        f["nightly_grade_health.json"]["game_date_eastern"]=day
        f["production_grading_reconciliation.json"].update(game_date_eastern=day,checked_at=after.isoformat())
        f["automatic_line_coverage.json"]["generated_at"]=after.isoformat()
        f["automatic_line_coverage.json"]["games"][0].update(date_eastern=day,game_id=game["id"],
            away=game["away"],home=game["home"],start=game["start"])
        ids=[dict(date=day,away="DEN",home="POR",game_id="0022600367")]
        f["official_nba_game_ids.json"]["games"]=ids
        key=f"nba/standard-quotes/{day}.json"
        f[key]=archive.freeze([raw],day,pc.moment(raw["captured_at"]))
        f["comparison_archive"]=pc.freeze(joined,now=before)
        rows=[{**final(),"date":day,"player":"Robert Williams III","nba_person_id":"1629057",
               "team":"POR","opponent":"DEN","source_game_id":"0022600367"}]
        f["verified_final_player_cache.json"]["rows"]=rows
        f["nba_prospective_comparison_audit.json"]=pc.audit(f["comparison_archive"],rows,ids,after)
        self.assertEqual(verify(f,day,after)["graded"],1)
        self.assertNotIn("model_attachment",f[key]["records"][0]["quote"])
        f[key]=archive.freeze([dict(raw,line=8.5)],day,pc.moment(raw["captured_at"]))
        with self.assertRaises(ValueError):
            verify(f,day,after)

    def test_research_proof_stays_separate(self):
        data=verify(fixtures(),DAY,AFTER)
        self.assertTrue(data["legacy_capture_missing"] and data["research_only"])
        self.assertEqual(data["graded"],1)
        self.assertFalse(data["provider_board_complete"])

    def test_transfer_exclusion_replays_exact_evidence_without_becoming_dnp_or_grade(self):
        f=fixtures()
        f["verified_nba_roster_departures.json"]=transfer_evidence()
        f["verified_final_player_cache.json"]["rows"]=complete_absence()
        f["nba_prospective_comparison_audit.json"]=pc.audit(f["comparison_archive"],complete_absence(),INDEX,AFTER,
                                                              departure_evidence=transfer_evidence())
        result=verify(f,DAY,AFTER)
        self.assertEqual((result["graded"],result["verified_dnp"],result["verified_transfer_exclusions"]),(0,0,1))
        f["nba_prospective_comparison_audit.json"]["outcomes"][0]["actual"]=0
        with self.assertRaisesRegex(ValueError,"unverified result"):verify(f,DAY,AFTER)
        f["nba_prospective_comparison_audit.json"]["outcomes"][0]["actual"]=None
        f.pop("verified_nba_roster_departures.json")
        with self.assertRaisesRegex(ValueError,"unverified result"):verify(f,DAY,AFTER)

    def test_clippers_verified_alias_matches_exact_ordered_fixture_without_amending_receipt(self):
        import copy
        q=quote()
        q.update(matchup="Golden State Warriors @ Los Angeles Clippers")
        q["model_attachment"].update(matchup=q["matchup"],forecast_game=q["matchup"],
                                     away_team="GSW",home_team="LAC",team="GSW")
        f=fixtures()
        f["automatic_line_coverage.json"]["games"][0].update(
            away="Golden State Warriors",home="LA Clippers")
        ids=[dict(date=DAY,away="GSW",home="LAC",game_id=INDEX[0]["game_id"])]
        rows=[{**final(),"team":"GSW","opponent":"LAC"}]
        f["official_nba_game_ids.json"]["games"]=ids
        f["verified_final_player_cache.json"]["rows"]=rows
        key="nba/standard-quotes/"+DAY+".json"
        f[key]=archive.freeze([q],DAY,PRETIP)
        f["comparison_archive"]=pc.freeze([q],now=PRETIP)
        f["nba_prospective_comparison_audit.json"]=pc.audit(f["comparison_archive"],rows,ids,AFTER)
        original=copy.deepcopy(f)
        result=verify(f,DAY,AFTER)
        self.assertEqual((result["games"],result["original_quotes"],result["graded"]),(1,1,1))
        self.assertEqual(f,original)
        for label in ("LA Clippers @ Golden State Warriors",
                      "Golden State Warriors @ Wrong Clippers",
                      "Golden State Warriors @ Los Angeles Lakers"):
            bad=copy.deepcopy(f)
            raw={k:v for k,v in q.items() if k!="model_attachment"}
            raw["matchup"]=label
            raw["player"]="Other Player"
            # A correctly signed immutable source receipt for a different team
            # must still fail the nightly fixture check, not get normalized away.
            bad[key]=archive.freeze([raw],DAY,PRETIP,previous=bad[key])
            with self.subTest(label=label), self.assertRaisesRegex(ValueError,"quote fixture mismatch"):
                verify(bad,DAY,AFTER)
        self_match={k:v for k,v in q.items() if k!="model_attachment"}
        self_match.update(matchup="Golden State Warriors @ Golden State Warriors",player="Other Player")
        # Self-match never enters the source archive in the first place.
        self.assertFalse(archive.valid_quote(self_match,PRETIP))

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

    def test_second_observation_of_same_line_keeps_both_receipts_and_one_grade(self):
        f=fixtures()
        key="nba/standard-quotes/"+DAY+".json"
        q=quote()
        q.update(observed_at="2026-12-14T01:44:00Z",captured_at="2026-12-14T01:45:00Z")
        q["model_attachment"].update(quote_observed_at=q["observed_at"],
            attached_at=q["captured_at"],quote_captured_at=q["captured_at"])
        stamp=pc.moment(q["captured_at"])
        f[key]=archive.freeze([q],DAY,stamp,previous=f[key])
        f["comparison_archive"]=pc.freeze([q],f["comparison_archive"],stamp)
        result=verify(f,DAY,AFTER)
        self.assertEqual((result["source_observations"],result["original_quotes"],result["graded"]),(2,1,1))

    def test_exact_historical_tip_revision_preserves_nightly_proof(self):
        import datetime as dt
        f=fixtures()
        q=quote()
        start=pc.moment(q["event_start"])
        revised=start+dt.timedelta(minutes=17)
        row=dict(game_id=q["canonical_game_id"],official_game_id=INDEX[0]["game_id"],
            date_eastern=DAY,away="New Orleans Pelicans",home="Sacramento Kings",
            away_abbreviation="NOP",home_abbreviation="SAC",
            original_start=start.isoformat(),revised_start=revised.isoformat(),
            original_observed_at=(start-dt.timedelta(days=1)).isoformat(),
            revised_observed_at=AFTER.isoformat(),original_commit="a"*40,revised_commit="b"*40,
            original_blob="c"*40,revised_blob="d"*40,
            source_path="docs/nba_season_schedule_2026_27.json",
            source="sportsdataverse hoopR 2026-27 ESPN-sourced regular-season schedule")
        key="nba/verified_historical_start_revisions.json"
        f[key]=dict(schema="NBA_VERIFIED_HISTORICAL_START_REVISIONS_V1",revisions=[row])
        game=f["automatic_line_coverage.json"]["games"][0]
        game.update(start=revised.isoformat(),verified_historical_start_revision=row.copy())
        self.assertEqual(verify(f,DAY,AFTER)["graded"],1)
        game["verified_historical_start_revision"]["official_game_id"]="wrong"
        with self.assertRaises(ValueError):
            verify(f,DAY,AFTER)
        game["verified_historical_start_revision"]=row.copy()
        f.pop(key)
        with self.assertRaises(ValueError):
            verify(f,DAY,AFTER)

    def test_later_slate_append_does_not_invalidate_verified_previous_day(self):
        f=fixtures()
        q=quote()
        q.update(event_id="b"*32, canonical_game_id="401910104",
                 event_start="2026-12-15T00:00:00Z",
                 observed_at="2026-12-14T23:29:00Z", captured_at="2026-12-14T23:30:00Z")
        q["model_attachment"].update(event_id=q["event_id"], canonical_game_id=q["canonical_game_id"],
            event_start=q["event_start"], forecast_start=q["event_start"],
            quote_observed_at=q["observed_at"], quote_captured_at=q["captured_at"],
            attached_at=q["captured_at"], forecast_captured_at="2026-12-14T23:00:00Z",
            probability=None)
        now=pc.moment("2026-12-14T23:31:00Z")
        f["comparison_archive"]=pc.freeze([q],f["comparison_archive"],now)
        self.assertEqual(len(f["comparison_archive"]["records"]),2)
        f["production_grading_reconciliation.json"]["checked_at"]=now.isoformat()
        f["automatic_line_coverage.json"]["generated_at"]=now.isoformat()
        self.assertEqual(verify(f,DAY,now)["graded"],1)
        # Missing later-day records are allowed only if actually frozen after
        # the audit. A report claiming to cover that time cannot omit them.
        f["nba_prospective_comparison_audit.json"]["generated_at"]=now.isoformat()
        with self.assertRaises(ValueError):
            verify(f,DAY,now)

    def test_missing_same_day_record_and_rewritten_archive_fail_closed(self):
        f=fixtures()
        q=quote()
        q["line"]=11
        q["model_attachment"]["line"]=11
        f["comparison_archive"]=pc.freeze([q],f["comparison_archive"],PRETIP)
        self.assertEqual(len(f["comparison_archive"]["records"]),2)
        with self.assertRaises(ValueError):
            verify(f,DAY,AFTER)
        f=fixtures()
        # Even a structurally valid changed record must not reconstruct the
        # exact archive that was audited.
        record=f["comparison_archive"]["records"][0]
        record["quote"]["model_attachment"]["projection"]=13
        record["source_sha256"]=pc.digest(record["quote"])
        with self.assertRaisesRegex(ValueError,"stale comparison report"):
            verify(f,DAY,AFTER)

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
