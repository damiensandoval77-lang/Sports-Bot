import copy
import datetime as dt
import unittest
from collections import defaultdict
from unittest.mock import Mock

from iphone_bot.official_form_supplement import collect, digest, verified_through, _fixtures
from iphone_bot.tests.test_season_schedule_baseline import baseline

NOW = dt.datetime(2026,11,11,12,tzinfo=dt.timezone.utc)


def inputs():
    calendar = baseline()
    matches = [g for g in calendar["games"] if "2026-11-09" <= g["date_eastern"] <= "2026-11-10"]
    official = {"version":1,"games":[{"date":g["date_eastern"],"away":g["away_abbreviation"],
                "home":g["home_abbreviation"],"game_id":"002260"+str(i).zfill(4)} for i,g in enumerate(matches)]}
    fixtures = _fixtures(calendar,official,dt.date(2026,11,9),dt.date(2026,11,10))
    boxes = {}
    for index,g in enumerate(fixtures):
        game = {"gameId":g["official_game_id"],"gameStatus":3,"gameTimeUTC":g["start"],
                "period":4,"gameClock":"PT0M0.00S"}
        for side,team in (("awayTeam",g["away_abbreviation"]),("homeTeam",g["home_abbreviation"])):
            players = []
            for slot in range(6):
                pid = str(1000+index*20+(10 if side == "homeTeam" else 0)+slot)
                active = slot < 5
                stats = {"points":10,"reboundsTotal":3,"assists":2,"fieldGoalsMade":4,
                         "fieldGoalsAttempted":8,"threePointersMade":1,"threePointersAttempted":3,
                         "freeThrowsMade":1,"freeThrowsAttempted":2,"reboundsOffensive":1,
                         "reboundsDefensive":2,"turnovers":1,"minutes":"PT48M0.00S"}
                if not active:stats = {k:0 for k in stats}
                elif side == "homeTeam":stats.update(points=11,freeThrowsMade=2)
                players.append({"personId":pid,"name":"Player "+pid,"played":"1" if active else "0",
                                "status":"ACTIVE" if active else "INACTIVE",
                                "notPlayingReason":None if active else "Inactive - injury",
                                "statistics":stats})
            game[side] = {"teamTricode":team,"score":55 if side == "homeTeam" else 50,"players":players}
        boxes[g["official_game_id"]] = {"game":game}
    base = [{"id":"777","player":"Earlier Player","team":"ATL","opponent":"BOS",
             "date":"2026-11-08","PTS":5,"REB":3,"AST":2,"PRA":10,"MIN":20}]
    request = Mock(side_effect=lambda url:copy.deepcopy(boxes[url.rsplit("_",1)[1][:-5]]))
    return base,calendar,official,boxes,request


def snapshot(base, extra, proof):
    groups = defaultdict(list)
    for row in base+extra:groups[row["id"]].append(row)
    players = []
    for pid,rows in groups.items():
        rows.sort(key=lambda r:r["date"])
        players.append({"player_id":pid,"player":rows[-1]["player"],"team":rows[-1]["team"],
                        "games":len(rows),"latest_game":rows[-1]["date"],
                        "log":[[r["date"],r["opponent"]]+[round(r[k],2) for k in ("PTS","REB","AST","PRA","MIN")]
                               for r in rows[-20:]]})
    return {"updated_at":NOW.isoformat(),"source_version":"2026-11-09",
            "csv_latest_game_date":"2026-11-08","csv_source_sha256":"a"*64,
            "latest_game_date":max(r["date"] for r in base+extra),
            "csv_observed_player_games":len(base),"observed_player_games":len(base)+len(extra),
            "players":players,"official_form_supplement":proof}


class OfficialFormSupplementTests(unittest.TestCase):
    def complete(self):
        base,calendar,official,boxes,request = inputs()
        extra,proof = collect(base,"2026-11-09",calendar,official,{},NOW,request)
        return base,calendar,official,boxes,request,extra,proof

    def test_complete_slates_append_only_observations_and_keep_csv_version(self):
        base,calendar,official,boxes,request = inputs()
        before = copy.deepcopy((base,calendar,official,boxes))
        extra,proof = collect(base,"2026-11-09",calendar,official,{},NOW,request)
        self.assertEqual(proof["status"],"COMPLETE_OFFICIAL_FINAL_SLATES")
        self.assertEqual(proof["base_source_version"],"2026-11-09")
        self.assertEqual(proof["complete_through"],"2026-11-10")
        self.assertEqual(len(extra),140)
        self.assertEqual(proof["explicit_dnps"],28)
        self.assertEqual(request.call_count,14)
        self.assertTrue(all(r["MIN"] == 48 and r["PRA"] in (15,16) for r in extra))
        self.assertEqual(before,(base,calendar,official,boxes))
        form = snapshot(base,extra,proof)
        self.assertEqual(verified_through(form,calendar,official,NOW),dt.date(2026,11,10))

    def test_valid_receipts_reuse_original_capture_times_without_calls(self):
        base,calendar,official,_,_,extra,proof = self.complete()
        previous = snapshot(base,extra,proof)
        request = Mock(side_effect=AssertionError("must not re-fetch a valid saved final"))
        rows,again = collect(base,"2026-11-09",calendar,official,previous,NOW+dt.timedelta(minutes=20),request)
        self.assertEqual(rows,extra)
        self.assertEqual(again["receipts"],proof["receipts"])
        self.assertEqual(again["provider_requests"],0)
        request.assert_not_called()

    def test_one_missing_game_prevents_all_appends_and_freshness_claim(self):
        base,calendar,official,boxes,request = inputs()
        boxes.pop(next(iter(boxes)))
        rows,proof = collect(base,"2026-11-09",calendar,official,{},NOW,request)
        self.assertEqual(rows,[])
        self.assertFalse(proof["coverage_complete"])
        self.assertIsNone(proof["complete_through"])
        self.assertEqual(len(proof["receipts"]),13)
        self.assertEqual(verified_through(snapshot(base,[],proof),calendar,official,NOW),None)

    def test_invalid_whole_box_identity_components_or_dnps_fail_closed(self):
        changes = [
            lambda g:g.update(gameStatus=2),
            lambda g:g.update(gameTimeUTC="2026-11-10T02:01:00Z"),
            lambda g:g.update(gameId="0022699999"),
            lambda g:g.update(gameClock="PT0M01.00S"),
            lambda g:g["awayTeam"].update(teamTricode=g["homeTeam"]["teamTricode"]),
            lambda g:g["awayTeam"]["players"].pop(),
            lambda g:g["awayTeam"]["players"].pop(0),
            lambda g:g["awayTeam"]["players"].append(copy.deepcopy(g["awayTeam"]["players"][0])),
            lambda g:g["awayTeam"].update(score=99),
            lambda g:g["awayTeam"].update(score=g["homeTeam"]["score"]),
            lambda g:g["awayTeam"]["players"][0]["statistics"].update(minutes="PT47M00.00S"),
            lambda g:g["awayTeam"]["players"][0]["statistics"].update(fieldGoalsMade=5),
            lambda g:g["awayTeam"]["players"][-1]["statistics"].update(points=1),
            lambda g:g["awayTeam"]["players"][-1].update(status="ACTIVE",notPlayingReason=None,played=None),
        ]
        # Removing an explicit inactive row does not alter observed playing
        # totals, but the retained raw receipt truthfully represents that
        # source roster. It cannot prove a DNP for the missing athlete.
        changes.pop(5)
        for change in changes:
            with self.subTest(change=change):
                base,calendar,official,boxes,request = inputs()
                change(boxes[next(iter(boxes))]["game"])
                rows,proof = collect(base,"2026-11-09",calendar,official,{},NOW,request)
                self.assertEqual(rows,[])
                self.assertIsNone(proof["complete_through"])

    def test_explicit_zero_minutes_without_reason_is_not_promoted_to_dnp(self):
        base,calendar,official,boxes,request=inputs()
        player=boxes[next(iter(boxes))]["game"]["awayTeam"]["players"][-1]
        player.update(status="ACTIVE",notPlayingReason=None)
        before=copy.deepcopy(player)
        extra,proof=collect(base,"2026-11-09",calendar,official,{},NOW,request)
        self.assertEqual(proof["status"],"COMPLETE_OFFICIAL_FINAL_SLATES")
        self.assertEqual(proof["explicit_dnps"],27)
        self.assertEqual(proof["zero_minute_without_dnp_reason"],1)
        self.assertNotIn(player["personId"],{r["id"] for r in extra})
        self.assertEqual(player,before)
        self.assertEqual(verified_through(snapshot(base,extra,proof),calendar,official,NOW),dt.date(2026,11,10))
        for mutate in (lambda p:p["statistics"].pop("minutes"),lambda p:p["statistics"].update(blocks=1),
                       lambda p:p.update(played=None)):
            bad=copy.deepcopy(before);mutate(bad)
            boxes[next(iter(boxes))]["game"]["awayTeam"]["players"][-1]=bad
            self.assertEqual(collect(base,"2026-11-09",calendar,official,{},NOW,request)[0],[])

    def test_balanced_team_minutes_do_not_allow_impossible_player_minutes(self):
        base,calendar,official,boxes,request = inputs()
        players=boxes[next(iter(boxes))]["game"]["awayTeam"]["players"]
        players[0]["statistics"]["minutes"]="PT60M00.00S"
        players[1]["statistics"]["minutes"]="PT36M00.00S"
        rows,proof=collect(base,"2026-11-09",calendar,official,{},NOW,request)
        self.assertEqual(rows,[])
        self.assertIn("PLAYER_MINUTES_EXCEED_FINAL_GAME_DURATION"," ".join(proof["errors"]))

    def test_exact_documented_tip_revision_is_replayed_without_tolerance(self):
        from iphone_bot.paper_pick_pipeline import TEAM_ABBREVIATIONS
        base,calendar,official,boxes,request = inputs()
        fixture=next(g for g in calendar["games"] if g["date_eastern"]=="2026-11-09")
        for side in ("away","home"):
            fixture[side]=next(n for n,c in TEAM_ABBREVIATIONS.items() if c==fixture[side+"_abbreviation"])
        fixture["game"]=fixture["away"]+" @ "+fixture["home"]
        old=dt.datetime.fromisoformat(fixture["start"])
        fixture["start"]=(old+dt.timedelta(minutes=17)).isoformat()
        mapping=next(g for g in official["games"] if g["date"]==fixture["date_eastern"]
                     and g["away"]==fixture["away_abbreviation"] and g["home"]==fixture["home_abbreviation"])
        revision={"game_id":fixture["id"],"official_game_id":mapping["game_id"],
                  "date_eastern":fixture["date_eastern"],"away":fixture["away"],"home":fixture["home"],
                  "away_abbreviation":fixture["away_abbreviation"],"home_abbreviation":fixture["home_abbreviation"],
                  "original_start":old.isoformat(),"revised_start":fixture["start"],
                  "original_observed_at":(old-dt.timedelta(days=1)).isoformat(),
                  "revised_observed_at":(old+dt.timedelta(hours=8)).isoformat(),
                  "original_commit":"a"*40,"revised_commit":"b"*40,
                  "original_blob":"c"*40,"revised_blob":"d"*40,
                  "source":"sportsdataverse hoopR 2026-27 ESPN-sourced regular-season schedule",
                  "source_path":"docs/nba_season_schedule_2026_27.json"}
        revisions={"schema":"NBA_VERIFIED_HISTORICAL_START_REVISIONS_V1","revisions":[revision]}
        self.assertEqual(collect(base,"2026-11-09",calendar,official,{},NOW,request)[0],[])
        extra,proof=collect(base,"2026-11-09",calendar,official,{},NOW,request,revisions)
        self.assertEqual(proof["status"],"COMPLETE_OFFICIAL_FINAL_SLATES")
        saved=next(r for r in proof["receipts"] if r["canonical_game_id"]==fixture["id"])
        self.assertEqual(saved["verified_start_revision"],revision)
        self.assertEqual(saved["box"]["game"]["gameTimeUTC"],old.isoformat())
        form=snapshot(base,extra,proof)
        self.assertEqual(verified_through(form,calendar,official,NOW,revisions),dt.date(2026,11,10))
        self.assertIsNone(verified_through(form,calendar,official,NOW))
        for field,value in (("official_game_id","0022699999"),("original_start",(old+dt.timedelta(seconds=1)).isoformat()),
                            ("original_commit","bad")):
            bad=copy.deepcopy(revisions);bad["revisions"][0][field]=value
            self.assertIsNone(verified_through(form,calendar,official,NOW,bad))

    def test_bad_or_unbounded_schedule_never_fetches(self):
        for case in ("ids","calendar","long_gap","duplicate"):
            with self.subTest(case=case):
                base,calendar,official,_,request = inputs()
                if case == "ids":official["games"].pop()
                if case == "calendar":calendar["total_games"] += 1
                if case == "long_gap":base[0]["date"] = "2026-11-01"
                if case == "duplicate":official["games"].append(copy.deepcopy(official["games"][0]))
                rows,proof = collect(base,"2026-11-09",calendar,official,{},NOW,request)
                self.assertEqual(rows,[])
                self.assertEqual(proof["provider_requests"],0)
                request.assert_not_called()

    def test_replay_rejects_flags_timestamps_coverage_and_changed_form_rows(self):
        base,calendar,official,_,_,extra,proof = self.complete()
        form = snapshot(base,extra,proof)
        changes = [
            lambda f:f["official_form_supplement"]["receipts"].pop(),
            lambda f:f["official_form_supplement"]["days"].pop(0),
            lambda f:f["official_form_supplement"].update(complete_through="2026-11-11"),
            lambda f:f["official_form_supplement"].update(added_player_games=139),
            lambda f:f["official_form_supplement"]["receipts"][0].update(captured_at=(NOW+dt.timedelta(seconds=1)).isoformat()),
            lambda f:f["official_form_supplement"]["receipts"][0].update(source_url="https://example.com/fake.json"),
            lambda f:f["players"][1]["log"][0].__setitem__(2,99),
            lambda f:f["players"][1]["log"].clear(),
            lambda f:f.update(csv_latest_game_date="2026-11-09"),
            lambda f:f.update(source_version="2026-11-10"),
        ]
        for change in changes:
            bad = copy.deepcopy(form);change(bad)
            with self.subTest(change=change):
                self.assertIsNone(verified_through(bad,calendar,official,NOW))
        self.assertIsNone(verified_through(form,calendar,{},NOW))
        self.assertIsNone(verified_through(form,{},official,NOW))

    def test_rehashed_future_receipt_still_fails(self):
        base,calendar,official,_,_,extra,proof = self.complete()
        form = snapshot(base,extra,proof)
        receipt = form["official_form_supplement"]["receipts"][0]
        receipt["captured_at"] = (NOW+dt.timedelta(hours=1)).isoformat()
        receipt["receipt_sha256"] = digest({k:v for k,v in receipt.items() if k != "receipt_sha256"})
        self.assertIsNone(verified_through(form,calendar,official,NOW))


if __name__ == "__main__":
    unittest.main()
