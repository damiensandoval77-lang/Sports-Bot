import datetime as dt
import json
import unittest
from unittest.mock import patch

from iphone_bot import nba_independent_backup_pilot as p

NOW=dt.datetime(2026,12,12,21,tzinfo=dt.timezone.utc)
KEY="fixture-key"
XRUN="900"


def ledger():
    return dict(scope=p.APP_ID,attempts=[])


def env():
    consent=dict(id=p.APP_ID,existingPrepaidAllowed=True,maxSlates=7,maxPerSlate=10,maxCredits=70,
                 starts_at="2026-12-12T00:00:00Z",expires_at="2026-12-26T00:00:00Z")
    billing=dict(approval_id=p.APP_ID,provider="prizepicksapi.com",plan="FREE",
                 overage_enabled=False,auto_topup_enabled=False,new_charges_disabled=True,
                 providerHardStopWhenBalancesExhausted=True,verifiedExistingCredits=90,
                 providerEvidenceReference="private-test-fixture",keySha256=p.sha256(KEY.encode()).hexdigest(),
                 checked_at="2026-12-12T01:00:00Z",valid_until="2026-12-26T00:00:00Z")
    return dict(NBA_BACKUP_PILOT_APPROVED="true",GITHUB_RUN_ATTEMPT="1",GITHUB_RUN_ID=XRUN,
                NBA_BACKUP_PILOT_CONSENT=json.dumps(consent),NBA_BACKUP_PILOT_BILLING_EVIDENCE=json.dumps(billing))


class Pilot(unittest.TestCase):
    def test_off_default_missing_billing_and_no_retry(self):
        for change in ({}, {"NBA_BACKUP_PILOT_BILLING_EVIDENCE":""}, {"GITHUB_RUN_ATTEMPT":"2"}):
            invalid={**env(),**change} if change else {}
            with self.assertRaises(p.Closed):
                p.authorization(invalid,NOW)
        self.assertEqual(p.authorization(env(),NOW),XRUN)

    def test_unknown_billing_flags_fail_closed(self):
        for flag in ("auto_topup_enabled","overage_enabled","new_charges_disabled",
                     "providerHardStopWhenBalancesExhausted","providerEvidenceReference","keySha256"):
            data=env()
            private=json.loads(data["NBA_BACKUP_PILOT_BILLING_EVIDENCE"])
            private.pop(flag)
            data["NBA_BACKUP_PILOT_BILLING_EVIDENCE"]=json.dumps(private)
            with self.assertRaises(p.Closed):p.authorization(data,NOW)

    def test_seventh_claim_is_maximum_and_same_day_never_retried(self):
        state=ledger()
        for i in range(7):
            when=NOW+dt.timedelta(days=i)
            state=p.claim(state,when,str(int(XRUN)+i))
            with self.assertRaises(p.Closed):p.claim(state,when,str(int(XRUN)+900))
        self.assertEqual(len(p.attempts(state)),7)
        self.assertEqual(sum(a["maxCredits"] for a in state["attempts"]),70)
        with self.assertRaises(p.Closed):p.claim(state,NOW+dt.timedelta(days=7),"998")

    def test_origin_must_have_claim_before_supplier_contact(self):
        state=p.claim(ledger(),NOW,XRUN)
        with patch.object(p,"claim_is_remote",return_value=False),patch.object(p,"supplier_request") as call:
            with self.assertRaises(p.Closed):p.obtain(state,XRUN,NOW)
            call.assert_not_called()

    def test_native_ready_closes_fallback(self):
        tip=(NOW+dt.timedelta(hours=1)).isoformat()
        game=dict(id="g",game="Away @ Home",start=tip,away_abbreviation="AWY",home_abbreviation="HME")
        native=dict(status="LIVE_NATIVE_PRIZEPICKS_LINES",board_offers=[dict(
            game=game["game"],observed_at=(NOW-dt.timedelta(minutes=1)).isoformat(),
            starts_at=tip,team="AWY",opponent="HME",stat="PTS",more_tier="standard",less_tier="standard")])
        with self.assertRaisesRegex(p.Closed,"NATIVE_FRESH_SKIP"):
            p.check_window(dict(games=[game]),native,{},{},NOW)

    def test_only_first_tip_and_documented_denial_pause_qualify(self):
        old=(NOW-dt.timedelta(hours=4)).isoformat()
        games=[dict(id="g1",game="Away @ Home",start=(NOW+dt.timedelta(hours=1)).isoformat())]
        denial=dict(status="NATIVE_REFRESH_FAILED_PRIOR_SNAPSHOT_PRESERVED",
                    fresh_quotes_published=False,checked_at=old,http_status=403)
        with patch.object(p.backup,"validate_injuries"):
            p.check_window(dict(games=games),{},denial,{},NOW)
            with self.assertRaisesRegex(p.Closed,"NATIVE_OUTAGE_NOT_RECENTLY_VERIFIED"):
                p.check_window(dict(games=games),{},{**denial,"http_status":503},{},NOW)
            started=dict(id="g0",game="Started @ Already",start=(NOW-dt.timedelta(minutes=1)).isoformat())
            with self.assertRaisesRegex(p.Closed,"SLATE_OUTSIDE_BACKUP_WINDOW"):
                p.check_window(dict(games=[started,*games]),{},denial,{},NOW)

    def test_higher_cost_quote_never_calls_authenticated_line_route(self):
        class Reply:
            status=200
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def read(self):return b'{"quoted_credits":11}'
        with patch.object(p.urllib.request,"build_opener") as mock:
            mock.return_value.open.return_value=Reply()
            with self.assertRaisesRegex(p.Closed,"PRICE_MISMATCH"):
                p.supplier_request(KEY)
            self.assertEqual(mock.return_value.open.call_count,1)

    def test_one_attempt_regardless_failed_path(self):
        state=p.claim(ledger(),NOW,XRUN)
        with patch.object(p,"claim_is_remote",return_value=True),patch.object(p,"files",return_value=({},)*4),patch.object(
             p,"check_window",side_effect=p.Closed("NATIVE_FRESH_SKIP")),patch.object(p,"supplier_request") as call:
            closed=p.obtain(state,XRUN,NOW)
            self.assertEqual(closed["attempts"][0]["status"],"STOPPED_NO_REQUEST")
            call.assert_not_called()
        with self.assertRaises(p.Closed):p.claim(closed,NOW,"999")

    def test_strict_30_minute_observation(self):
        from iphone_bot.tests import test_nba_free_backup as original
        ref=original.NOW
        older={**original.OFFER,"observed_at":(ref-dt.timedelta(minutes=31)).isoformat()}
        with self.assertRaises(ValueError):
            p.backup.build({**original.PAGE,"data":[older]},original.SCHEDULE,original.FORECASTS,
                           original.INJURIES,ref,max_observation_age=p.MAX_OBSERVATION)
        valid={**original.OFFER,"id":"pp_322"}
        result=p.backup.build({**original.PAGE,"data":[older,valid]},original.SCHEDULE,original.FORECASTS,
                              original.INJURIES,ref,max_observation_age=p.MAX_OBSERVATION)
        self.assertEqual([x["observed"] for x in result["rows"]],["2026-12-12T14:50:00+00:00"])


if __name__=="__main__":
    unittest.main()
