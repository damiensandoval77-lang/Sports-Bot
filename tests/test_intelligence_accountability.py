import unittest
from datetime import datetime,timedelta,timezone
from research import intelligence_accountability as a
from research.intelligence_team import DEPARTMENTS

class AccountabilityTests(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,12,16,23,0,tzinfo=timezone.utc)
        self.team={"agents":{w:{"state":"OBSERVED","evidence":{}} for group in DEPARTMENTS.values() for w in group},"supervisors":{},"assignments":[]}
    def incident(self,**kw):
        return {"state":"OPEN","episodes":1,"first_seen":(self.now-timedelta(hours=3)).isoformat(),"evidence":{},"action":"verify",**kw}
    def test_boss_and_escalation(self):
        i={"comparison:1":self.incident(evidence={"capture_due":True}),"release:nfl_grading":self.incident()}
        r,m=a.accountability(self.team,{"incidents":i},{},self.now)
        self.assertEqual(len(r["workers"]),12)
        self.assertEqual(len(r["supervisors"]),3)
        self.assertEqual(r["tasks"]["comparison:1"]["reports_to"],"model_supervisor")
        self.assertEqual(r["tasks"]["comparison:1"]["escalated_to"],"CEO")
        self.assertEqual(r["tasks"]["release:nfl_grading"]["escalated_to"],"quality_supervisor")
    def test_verified_closure_once_and_reopening(self):
        key="production:schedule"
        i=self.incident()
        _,old=a.accountability(self.team,{"incidents":{key:i}},{},self.now)
        i.update(state="CLEARED_FROM_REPORT",cleared_at=self.now.isoformat())
        r,m=a.accountability(self.team,{"incidents":{key:i}},old,self.now)
        self.assertEqual(r["workers"]["statistics_agent"]["verified_closed_episodes"],1)
        r,m=a.accountability(self.team,{"incidents":{key:i}},m,self.now)
        self.assertEqual(r["workers"]["statistics_agent"]["verified_closed_episodes"],1)
        i.update(state="OPEN",episodes=2)
        r,m=a.accountability(self.team,{"incidents":{key:i}},m,self.now)
        self.assertEqual(r["tasks"][key]["age_minutes_at_review"],0)
        self.assertEqual(r["tasks"][key]["escalated_to"],"data_supervisor")
        self.assertEqual(r["workers"]["statistics_agent"]["verified_closed_episodes"],1)
    def test_missing_evidence_not_closure(self):
        key="production:schedule"
        _,m=a.accountability(self.team,{"incidents":{key:self.incident()}},{},self.now)
        r,m=a.accountability(self.team,{"incidents":{}},m,self.now)
        self.assertEqual(r["tasks"][key]["state"],"UNVERIFIED")
        self.assertEqual(r["workers"]["statistics_agent"]["verified_closed_episodes"],0)
    def test_calibration_waiting_is_not_overdue(self):
        self.team["assignments"]=[{"owner":"calibration_agent","state":"WAITING_FOR_EVIDENCE"}]
        r,_=a.accountability(self.team,{"incidents":{}},{},self.now)
        self.assertEqual(r["workers"]["calibration_agent"]["waiting_for_evidence"],1)
        self.assertEqual(r["workers"]["calibration_agent"]["overdue"],0)
if __name__=="__main__":unittest.main()
