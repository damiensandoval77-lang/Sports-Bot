import datetime as dt
import unittest
from learning import nba_model_persistence as m
from learning.pipeline import key

UTC=dt.timezone.utc
TIP="2026-12-19T22:00:00+00:00"
BEFORE="2026-12-19T21:50:00+00:00"
AFTER=dt.datetime.fromisoformat("2026-12-20T12:00:00+00:00")

def entry(pid="15",**kwargs):
    first=dict(sport="NBA",game="401999999",fixture="A @ B",team="A",pid=pid,stat="PTS",
               start=TIP,saved=BEFORE,capture=BEFORE,models=dict(A=5,B=3,C=4,D=5,E=3))
    q=dict(first,line=4,period="full_game",bookmaker="prizepicks",quote_id="test",
           is_standard=True,research_only=True,observed=BEFORE,provider_start=TIP)
    return dict(first=first,quotes=[dict(q,**kwargs)])

class NBAArmPersistenceTests(unittest.TestCase):
    def test_all_arms_use_the_original_exact_line_and_verified_final(self):
        good=entry()
        good["quotes"].append(dict(good["quotes"][0],line=8,saved="2026-12-19T21:59:00+00:00"))
        unknown=entry(pid="16")
        excluded=entry(pid="17")
        late=entry(pid="18",saved=TIP)
        invalid=entry(pid="19",is_standard=False)
        result=m.report(dict(good=good,unknown=unknown,excluded=excluded,late=late,invalid=invalid),
            {key(good["first"]):5,key(excluded["first"]):"excluded",key(late["first"]):9,
             key(invalid["first"]):3},AFTER,key)
        a,b,c,d,e=[result["games"][0]["arms"][arm] for arm in m.CANDIDATES]
        self.assertEqual(a,result["totals"]["A"])
        self.assertEqual((a["frozen"],a["point_graded"],a["exact_lines"],a["without_verified_line"]),(5,3,3,2))
        self.assertEqual((a["wins"],d["wins"],b["losses"],e["losses"],c["no_decision"]),(1,1,1,1,1))
        self.assertEqual((a["overdue"],a["excluded"],c["at_line"]),(1,1,3))

    def test_upcoming_does_not_consume_a_final_and_push_is_not_a_loss(self):
        one=entry()
        result=m.report({"good":one},{key(one["first"]):4},dt.datetime.fromisoformat(BEFORE),key)
        self.assertEqual(result["totals"]["A"]["pending"],1)
        result=m.report({"good":one},{key(one["first"]):4},AFTER,key)
        self.assertEqual(result["totals"]["A"]["pushes"],1)
        self.assertEqual(result["totals"]["A"]["losses"],0)
        self.assertEqual(result["totals"]["C"]["no_decision"],1)
