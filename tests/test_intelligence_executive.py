import unittest
from datetime import datetime, timezone
from research.intelligence_executive import audit
class ExecutiveTests(unittest.TestCase):
    def test_structure_and_no_idle_department(self):
        now=datetime.now(timezone.utc)
        r,p=audit({}, {}, None, {}, {}, {"candidates":[],"errors":[],"credit_spending_allowed":False},{},now)
        self.assertEqual(len(r["organization"]),30)
        self.assertEqual(len(r["departments"]),6)
        self.assertTrue(all(d["program"] for d in r["departments"].values()))
        self.assertEqual(r["departments"]["COO"]["audit_state"],"BLOCKED_ON_SOURCE")
        self.assertEqual(r["departments"]["CFO"]["audit_state"],"EXECUTED")
    def test_routing_and_dedup(self):
        now=datetime.now(timezone.utc)
        plan={"candidates":[{"workflow":"model-learning.yml"},{"workflow":"phase1-free-recovery.yml"}],"errors":[],"credit_spending_allowed":False}
        reviews={"tasks":{"x":{"owner":"line_collector","state":"OPEN","overdue":True}}}
        meta={"production":{"ok":True,"sha256":"a"}}
        r,p=audit({},meta,None,{},reviews,plan,{},now)
        self.assertEqual(p["candidates"][0]["workflow"],"phase1-free-recovery.yml")
        self.assertEqual(r["deputy_queue"],["COO"])
        r2,_=audit({},meta,None,{},reviews,plan,r["departments"],now)
        self.assertEqual(r2["departments"]["COO"]["distinct_evidence_reviews"],1)
        self.assertFalse(p["credit_spending_allowed"])
    def test_unknown_route_blocked(self):
        r,p=audit({}, {}, None, {}, {}, {"candidates":[{"workflow":"paid.yml"}],"errors":[]}, {},datetime.now(timezone.utc))
        self.assertIn("UNASSIGNED_EXECUTIVE_ROUTE",p["errors"])
        self.assertEqual(p["candidates"],[])
