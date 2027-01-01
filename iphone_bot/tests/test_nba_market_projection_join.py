import datetime as dt
import hashlib
import json
import unittest
import tempfile
from pathlib import Path
from copy import deepcopy
from unittest.mock import patch

from iphone_bot import nba_market_projection_join as join

try:
    from iphone_bot.projection_uncertainty import valid_reference
except ImportError:
    valid_reference = None


class ProjectionJoinTests(unittest.TestCase):
    def setUp(self):
        self.now = join.when("2026-12-14T01:31:00Z")
        self.quote = dict(league="NBA", source="the_odds_api", bookmaker="prizepicks", is_standard=True,
            event_id="a"*32, canonical_game_id="401910103", event_start="2026-12-14T02:00:00Z",
            observed_at="2026-12-14T01:30:00Z", captured_at=self.now.isoformat(),
            matchup="New Orleans Pelicans @ Sacramento Kings", market_key="player_points",
            player="Zion Williamson", line=10, model_projection=None, hit_estimate=None, grade=None,
            player_identity_verified=False)
        self.game = dict(id=self.quote["canonical_game_id"], start=self.quote["event_start"],
            away="New Orleans Pelicans", home="Sacramento Kings", away_abbreviation="NOP", home_abbreviation="SAC")
        self.schedule = dict(coverage_complete=True, games=[self.game])
        self.prediction = dict(player_id="1629627", player="Zion Williamson", team="NOP", game=self.quote["matchup"],
            start=self.game["start"], stat="PTS", projection=10.0, captured_at="2026-12-14T00:45:00Z",
            source_recent_games=20, latest_prior_game="2026-12-12", is_pregame_prediction=True,
            model_reference="b"*64, line=None, direction=None, calibrated_probability=None)
        self.reference = dict(model_reference="b"*64, source_sha256="d"*64, stat="PTS", method=join.METHOD,
            support="nonnegative_integer", rounding="nearest_integer_half_up", calibrated=False,
            generated_at=self.prediction["captured_at"], calibration_train_before="2026-12-01",
            calibration_from="2026-12-01", calibration_through="2026-12-10", training_cutoff="2026-12-13",
            sample_size=1000, sorted_residuals=[-1.0]*250+[0.0]*500+[1.0]*250)
        payload={k:v for k,v in self.reference.items() if k not in {"generated_at","reference_id"}}
        rid=hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(",", ":"),allow_nan=False).encode()).hexdigest()
        self.reference["reference_id"]=rid;self.prediction["error_reference_id"]=rid
        self.report = dict(status="PREGAME_PROJECTIONS_NO_LINES", predictions=[self.prediction], error_references={rid:self.reference})
        self.injuries = dict(status="OFFICIAL_NBA_REPORT_VERIFIED", injury_data_verified=True,
            report_issued_at="2026-12-13T23:45:00Z", source_pdf="https://ak-static.cms.nba.com/referee/injury/Injury-Report_2026-12-13_06_45PM.pdf",players=[])

    def attach(self):
        return join.attachment(self.quote,self.schedule,[self.report],self.injuries,self.now)

    @patch.object(join, "LIVE_STANDARD_MINUTES_MARKETS", frozenset(("PTS", "AST", "PRA")))
    def test_standard_minutes_only_uses_pretip_candidate_without_old_probability(self):
        from iphone_bot.nba_standard_minutes import MODEL, REFERENCE
        for stat, key in (("PTS","player_points"),("AST","player_assists"),
                          ("PRA","player_points_rebounds_assists"),("REB","player_rebounds")):
            with self.subTest(stat=stat):
                self.quote["market_key"] = key
                self.prediction["stat"] = stat
                self.prediction["nba_standard_candidate"] = {
                    "model": MODEL, "projection": 12.3, "history_games": 10,
                    "latest_history_date": "2026-12-12"}
                a=self.attach()
                if stat=="REB":
                    self.assertEqual(a["projection"],10.0)
                    self.assertEqual(a["model_reference"],"b"*64)
                    self.assertNotIn("standard_model_receipt",a)
                else:
                    self.assertEqual(a["projection"],12.3)
                    self.assertEqual(a["model_reference"],REFERENCE)
                    self.assertEqual(a["standard_model_receipt"]["previous_projection"],10.0)
                    self.assertIsNone(a["error_reference_id"])
                    self.assertIsNone(a["probability"])
                    self.assertEqual(a["forecast_captured_at"],"2026-12-14T00:45:00+00:00")
                    self.assertEqual(self.prediction["projection"],10.0)

    @patch.object(join, "LIVE_STANDARD_MINUTES_MARKETS", frozenset(("PTS", "AST", "PRA")))
    def test_minutes_rollout_preserves_prior_attachment_and_rejects_post_cutoff(self):
        from iphone_bot.nba_standard_minutes import MODEL
        frozen={**self.quote,"model_attachment":self.attach()}
        self.prediction["nba_standard_candidate"]={
            "model":MODEL,"projection":12.3,"history_games":8,"latest_history_date":"2026-12-12"}
        self.assertEqual(join.attach_rows([frozen],self.schedule,[self.report],self.injuries,self.now),[frozen])
        self.quote["is_standard"]=False
        self.assertIsNone(self.attach())
        self.quote["is_standard"]=True
        after_tip=join.when("2026-12-14T02:15:00Z")
        a=join.attachment(self.quote,self.schedule,[self.report],self.injuries,after_tip)
        self.assertEqual(a["projection"],10.0)
        self.prediction["nba_standard_candidate"]["latest_history_date"]="2026-12-13"
        self.assertEqual(self.attach()["projection"],10.0)
        self.prediction["captured_at"]="2026-12-14T01:35:00Z"
        self.assertIsNone(join.attachment(self.quote,self.schedule,[self.report],self.injuries,
                                         join.when("2026-12-14T01:45:00Z")))

    def test_restored_standard_uses_original_projection_keeps_shadow_and_preserves_old_attachment(self):
        from iphone_bot.nba_standard_minutes import MODEL, REFERENCE
        self.assertEqual(join.LIVE_STANDARD_MINUTES_MARKETS, frozenset())
        for stat, key in (("PTS","player_points"),("AST","player_assists"),
                          ("PRA","player_points_rebounds_assists"),("REB","player_rebounds")):
            with self.subTest(stat=stat):
                self.quote["market_key"] = key
                self.prediction["stat"] = stat
                self.prediction["nba_standard_candidate"] = {
                    "model": MODEL, "projection": 12.3, "history_games": 10,
                    "latest_history_date": "2026-12-12"}
                original = deepcopy(self.prediction)
                with patch.object(join, "LIVE_STANDARD_MINUTES_MARKETS", frozenset(("PTS","AST","PRA"))):
                    previous = self.attach()
                restored = self.attach()
                self.assertEqual(restored["projection"], 10.0)
                self.assertEqual(restored["model_reference"], "b"*64)
                self.assertNotIn("standard_model_receipt", restored)
                self.assertEqual(self.prediction, original)
                frozen = {**self.quote, "model_attachment": previous}
                self.assertEqual(join.attach_rows([frozen], self.schedule, [self.report],
                                                  self.injuries, self.now), [frozen])
                if stat != "REB":
                    self.assertEqual(previous["model_reference"], REFERENCE)
                    self.assertEqual(previous["standard_model_receipt"]["projection"], 12.3)
                else:
                    self.assertEqual(restored, previous)

    def test_exact_projection_and_original_quotes_unchanged(self):
        original=deepcopy(self.quote)
        rows=join.attach_rows([self.quote],self.schedule,[self.report],self.injuries,self.now)
        self.assertEqual(self.quote,original)
        self.assertEqual({k:v for k,v in rows[0].items() if k!="model_attachment"},original)
        self.assertEqual(rows[0]["model_attachment"]["projection"],10)
        self.assertFalse(rows[0]["player_identity_verified"])
        self.assertFalse(rows[0]["model_attachment"]["eligible_for_top_picks"])

    def test_fail_closed_on_identity_game_time_nonforecast_or_out(self):
        for field,value in [("player","Zion"),("team","LAC"),("start","2026-12-15T02:00:00Z"),
                ("stat","REB"),("game","Sacramento Kings @ New Orleans Pelicans"),
                ("captured_at","2026-12-14T01:32:00Z"),("captured_at","2026-12-13T01:00:00Z"),
                ("is_pregame_prediction",False),("line",10),("direction","MORE"),
                ("calibrated_probability",.6),("projection",float("nan"))]:
            with self.subTest(field=field,value=value):
                saved=deepcopy(self.prediction);self.prediction[field]=value
                self.assertIsNone(self.attach());self.prediction.clear();self.prediction.update(saved)
        self.injuries["players"]=[dict(player_id="1629627",team="NOP",game_date="2026-12-13",status="Out")]
        self.assertIsNone(self.attach())

    def test_ambiguous_identity_or_same_timestamp_conflict_withheld(self):
        self.report["predictions"].append({**self.prediction,"player_id":"123"})
        self.assertIsNone(self.attach())
        self.report["predictions"][-1]={**self.prediction,"projection":11}
        self.assertIsNone(self.attach())

    def test_archived_comparison_records_actual_attach_time_and_no_retro_probability(self):
        self.now=join.when(self.quote["event_start"])+dt.timedelta(minutes=1)
        x=self.attach();self.assertEqual(x["kind"],"ARCHIVED_PRETIP_COMPARISON")
        self.assertEqual(x["attached_at"],self.now.isoformat());self.assertIsNone(x["probability"])
        self.assertEqual(x["forecast_captured_at"],join.when(self.prediction["captured_at"]).isoformat())

    def test_immutable_original_attachment_and_latest_valid_prediction_version(self):
        x=self.attach();self.quote["model_attachment"]=x
        self.report["prediction_versions"]=[{**self.prediction,"projection":12,"captured_at":"2026-12-14T01:00:00Z"}]
        self.assertEqual(self.attach()["projection"],12)
        self.assertEqual(join.attach_rows([self.quote],self.schedule,[self.report],self.injuries,self.now)[0]["model_attachment"],x)

    def test_archive_publication_timestamp_cannot_refresh_old_forecast(self):
        self.report.update(status="IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE",generated_at=self.now.isoformat())
        del self.prediction["captured_at"]
        self.assertIsNone(self.attach())

    def test_missing_model_validator_keeps_projection_without_fabricated_chance(self):
        with patch.dict("sys.modules",{"iphone_bot.projection_uncertainty":None}):
            x=self.attach();self.assertEqual(x["projection"],10);self.assertIsNone(x["probability"])

    def test_malformed_optional_reports_keep_raw_quotes(self):
        for reports in ([None], [{"status":"PREGAME_PROJECTIONS_NO_LINES","predictions":None}],
                [{"status":"PREGAME_PROJECTIONS_NO_LINES","predictions":{},"prediction_versions":"bad"}],
                [{**self.report,"error_references":[],"predictions":[{**self.prediction,"error_reference_id":[]}]}]):
            with self.subTest(reports=reports):
                rows=join.attach_rows([self.quote],self.schedule,reports,{"players":None},self.now)
                self.assertEqual({k:v for k,v in rows[0].items() if k!="model_attachment"},self.quote)
                self.assertIsNone(rows[0].get("model_attachment",{}).get("probability"))
        with patch.object(join,"attachment",side_effect=TypeError("invalid local metadata")):
            self.assertEqual(join.attach_rows([self.quote],self.schedule,[self.report],self.injuries,self.now),[self.quote])

    def departure(self, **changes):
        # Synthetic test receipt; never written to a production evidence file.
        return dict(dict(status="OFFICIAL_TRADE_VERIFIED",player_id=self.prediction["player_id"],
            player=self.prediction["player"],departed_team="NOP",destination_team="BKN",
            effective_at="2026-12-11T18:30:00Z",observed_at="2026-12-14T01:00:00Z",
            sources=["https://www.nba.com/pelicans/news/fixture-transfer",
                "https://www.nba.com/nets/news/fixture-transfer",
                "https://www.nba.com/player/1629627/zion-williamson"]),**changes)

    def test_departed_team_cannot_return_from_old_report_or_archive_versions(self):
        archive={"status":"IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE",
            "predictions":[deepcopy(self.prediction)],
            "prediction_versions":[{**self.prediction,"captured_at":"2026-12-14T01:15:00Z"}]}
        reports=[self.report,archive,{"roster_departures":[self.departure()]}]
        before=deepcopy(reports)
        self.assertIsNone(join.attachment(self.quote,self.schedule,reports,self.injuries,self.now))
        self.assertEqual(reports,before,"The gate must not edit archived predictions")
        reports[-1]["roster_departures"].append(self.departure(departed_team="BKN",destination_team="NOP",
            effective_at="2026-12-12T18:30:00Z"))
        self.assertIsNotNone(join.attachment(self.quote,self.schedule,reports,self.injuries,self.now))

    def test_committed_receipts_apply_before_forecast_report_is_rebuilt(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/"docs").mkdir()
            for filename,data in (("ai_projection_fallback.json",self.report),("injury_context.json",self.injuries),
                    ("verified_nba_roster_departures.json",{"roster_departures":[self.departure()]})):
                (root/"docs"/filename).write_text(json.dumps(data))
            self.assertEqual(join.attach_published_models([self.quote],self.schedule,self.now,root),[self.quote])

    @unittest.skipUnless(valid_reference,"Model producer validator lands in the companion model PR")
    def test_actual_reference_validator_and_discrete_push_mass(self):
        self.assertTrue(valid_reference(self.reference,self.prediction["captured_at"]))
        p=self.attach()["probability"]
        self.assertEqual((p["more"],p["less"],p["push"]),(.25,.25,.5))
        self.quote["line"]=9.5;p=self.attach()["probability"]
        self.assertEqual((p["more"],p["less"],p["push"]),(.75,.25,0))
        self.reference["sorted_residuals"][-1]=2
        self.assertIsNone(self.attach()["probability"],"Mutated content cannot retain the original reference hash")

    @unittest.skipUnless(valid_reference,"Model producer validator lands in the companion model PR")
    def test_reference_model_time_and_availability_gates(self):
        for field,value in [("model_reference","f"*64),("generated_at","2026-12-14T01:00:00Z")]:
            old=self.reference[field];self.reference[field]=value
            self.assertIsNone(self.attach()["probability"]);self.reference[field]=old
        self.injuries["players"]=[dict(player_id="1629627",team="NOP",game_date="2026-12-13",status="Questionable")]
        self.assertIsNone(self.attach()["probability"])


if __name__ == "__main__":
    unittest.main()


class ReviewedAliases(unittest.TestCase):
    def test_late_review_requires_original_price_prequote_prediction_and_live_clearance(self):
        from iphone_bot.nba_prospective_comparisons import valid_comparison
        evidence=json.loads((join.ROOT/"docs/nba/reviewed_prequote_forecasts.json").read_text())
        now=join.when("2026-12-15T23:30:00Z")
        for row in evidence["forecasts"]:
            q=row["quote"]
            game=dict(id=q["canonical_game_id"],start=q["event_start"],away="Denver Nuggets",
                      home="Portland Trail Blazers",away_abbreviation="DEN",home_abbreviation="POR")
            schedule=dict(games=[game],coverage_complete=True)
            injuries=dict(status="OFFICIAL_NBA_REPORT_VERIFIED",injury_data_verified=True,
                source_pdf="https://ak-static.cms.nba.com/referee/injury/Injury-Report_2026-12-15_06_00PM.pdf",
                report_issued_at="2026-12-15T23:00:00Z",players=[dict(player_id="1",team="POR",
                    game_date="2026-12-15",status="OUT")])
            if q["player"]=="Christian Anderson Jr.":
                now=join.when("2026-12-16T19:08:00Z")
                game.update(away="LA Clippers",home="Charlotte Hornets",away_abbreviation="LAC",home_abbreviation="CHA")
                injuries.update(source_pdf=row["availability"]["source"],report_issued_at=row["availability"]["observed_at"])
                injuries["players"][0].update(team="CHA",game_date="2026-12-16")
                self.assertIsNone(join.attachment(dict(q,provider_player_id="999"),schedule,[],injuries,now))
            elif q["player"]=="Carlton Carrington":
                from iphone_bot import nba_prospective_comparisons as prospective
                now=join.when("2027-01-01T17:45:00Z")
                game.update(away="San Antonio Spurs",home="Washington Wizards",away_abbreviation="SAS",home_abbreviation="WAS")
                injuries.update(source_pdf=row["availability"]["source"],report_issued_at=row["availability"]["observed_at"])
                injuries["players"][0].update(team="WAS",game_date="2027-01-01")
                self.assertIsNone(join.verified_alias(dict(q,source="prizepicks_partner"),"carltoncarrington"))
                receipt=row["identity_corroboration"]
                earlier=dict(receipt["provider_quote"],model_attachment=receipt["provider_attachment"])
                self.assertTrue(prospective.valid_comparison(earlier,now))
                match=join.attachment(q,schedule,[],injuries,now)
                self.assertEqual((match["player_id"],match["team"]),("1642267","WAS"))
                normalized=dict(q,model_attachment=match)
                self.assertEqual(prospective.identity(earlier),prospective.identity(normalized))
                archive=prospective.freeze([earlier],now=now)
                self.assertEqual(len(archive["records"]),1)
                self.assertEqual(prospective.freeze([earlier,normalized],archive,now),archive)
            elif q["player"]=="Paul Reed Jr":
                now=join.when("2026-12-23T21:53:00Z")
                game.update(away="Detroit Pistons",home="Atlanta Hawks",away_abbreviation="DET",home_abbreviation="ATL")
                injuries.update(source_pdf=row["availability"]["source"],report_issued_at=row["availability"]["observed_at"])
                injuries["players"][0].update(team="DET",game_date="2026-12-23")
                self.assertIsNone(join.verified_alias(dict(q,source="prizepicks_partner"),"paulreedjr"))
                # Both observed feeds use the same actual ID, fixture, stat and
                # line. The prospective archive must not add another grade.
                from iphone_bot import nba_prospective_comparisons as prospective
                partner = row["identity_corroboration"]["provider_quote"]
                from copy import deepcopy
                q_before=deepcopy(q)
                attachment=join.attachment(q,schedule,[],injuries,now)
                normalized=dict(q,model_attachment=attachment)
                earlier=dict(partner,model_attachment=row["identity_corroboration"]["provider_attachment"])
                self.assertTrue(prospective.valid_comparison(earlier,now))
                self.assertEqual(prospective.identity(earlier),prospective.identity(normalized))
                archive=prospective.freeze([earlier],now=now)
                self.assertEqual(len(archive["records"]),1)
                self.assertEqual(prospective.freeze([earlier,normalized],archive,now),archive)
                self.assertEqual(q,q_before)
            elif q["player"]=="Ron Holland":
                now=join.when("2026-12-16T23:37:00Z")
                game.update(away="Phoenix Suns",home="Detroit Pistons",away_abbreviation="PHX",home_abbreviation="DET")
                injuries.update(source_pdf=row["availability"]["source"],report_issued_at=row["availability"]["observed_at"])
                injuries["players"][0].update(team="DET",game_date="2026-12-16")
            else:
                now=join.when("2026-12-15T23:30:00Z")
            x=join.attachment(q,schedule,[],injuries,now)
            self.assertTrue(valid_comparison(dict(q,model_attachment=x),now))
            self.assertEqual(x["projection"],row["prediction"]["projection"])
            self.assertEqual(x["attached_at"],now.isoformat())
            self.assertIsNone(x["probability"])
            self.assertFalse(x["eligible_for_top_picks"])
            self.assertIsNone(join.attachment(q,schedule,[],injuries,join.when(q["event_start"])))
            self.assertIsNone(join.attachment(q,schedule,[],injuries,join.when(q["captured_at"])))
            self.assertIsNone(join.attachment(dict(q,line=q["line"]+1),schedule,[],injuries,now))
            for patch in [dict(prequote_review={}),dict(projection=x["projection"]+1),dict(probability={})]:
                self.assertFalse(valid_comparison(dict(q,model_attachment={**x,**patch}),now))
            injuries["players"][0]["player_id"]=row["prediction"]["player_id"]
            self.assertIsNone(join.attachment(q,schedule,[],injuries,now))

    def test_prospective_labels_require_exact_team_id_and_pretip_proof(self):
        from iphone_bot.nba_prospective_comparisons import valid_comparison
        for label, team, city, pid, official in [
                ("Bobby Portis","MIA","Miami Heat","1626171","Bobby Portis Jr."),
                ("Robert Williams","POR","Portland Trail Blazers","1629057","Robert Williams III"),
                ("Herb Jones","NOP","New Orleans Pelicans","1630529","Herbert Jones")]:
            fixture=ProjectionJoinTests()
            fixture.setUp()
            q, game, p = fixture.quote, fixture.game, fixture.prediction
            for obj in [q,game,p]:
                for k,v in obj.items():
                    if isinstance(v,str):
                        obj[k]=v.replace("2026-12-14T","2026-12-16T").replace("New Orleans Pelicans",city)
            game.update(away_abbreviation=team)
            q.update(player=label)
            p.update(player=official,player_id=pid,team=team)
            fixture.now=join.when(q["captured_at"])
            x=fixture.attach()
            self.assertIsNotNone(x)
            self.assertTrue(valid_comparison(dict(q,model_attachment=x),fixture.now))
            forged=deepcopy(x)
            forged["identity_alias"]["team"]="SAC"
            self.assertFalse(valid_comparison(dict(q,model_attachment=forged),fixture.now))
            p["player_id"]="123"
            self.assertIsNone(fixture.attach())
            p.update(player_id=pid,team="SAC")
            self.assertIsNone(fixture.attach())
            p.update(team=team)
            for obj in [q,game,p]:
                for k,v in obj.items():
                    if isinstance(v,str):
                        obj[k]=v.replace("2026-12-16T","2026-12-14T")
            self.assertIsNone(fixture.attach())
