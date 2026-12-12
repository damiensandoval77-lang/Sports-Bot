"""Focused deterministic checks for the receiving chain."""
from datetime import datetime, timezone
import unittest

import nfl_receiving_opportunity_chain as chain


class TestReceivingOpportunityChain(unittest.TestCase):
    def fixtures(self):
        cap = datetime(2026,12,10,23,tzinfo=timezone.utc)
        tg = [(datetime(2026,12,d,10,tzinfo=timezone.utc), str(d), 25+d) for d in range(1,9)]
        pg = [(t,key,(a,4,2,24)) for t,key,a in tg]
        return cap,tg,pg

    def test_future_and_current_game_cannot_change_rates(self):
        cap,t,p = self.fixtures()
        baseline = chain.features(cap,"G",t,p)
        t.append((cap,"future",99))
        p.append((cap,"future",(99,99,99,99)))
        t.append((datetime(2026,12,9,10,tzinfo=timezone.utc),"G",99))
        p.append((datetime(2026,12,9,10,tzinfo=timezone.utc),"G",(99,99,99,99)))
        self.assertEqual(baseline,chain.features(cap,"G",t,p))

    def test_missing_recent_row_remains_unavailable(self):
        cap,t,p = self.fixtures()
        p[-1] = (*p[-1][:2],None)
        self.assertEqual(chain.features(cap,"G",t,p),(None,"INCOMPLETE_MEASURED_OPPORTUNITIES"))

    def test_explicit_zero_counts_are_not_missing(self):
        cap,t,p = self.fixtures()
        p[-1] = (*p[-1][:2],(p[-1][2][0],0,0,0))
        feature,reason=chain.features(cap,"G",t,p)
        self.assertIsNone(reason)
        self.assertLess(feature[1]["target_share"],feature[0]["target_share"])

    def test_stage_swap_affects_expected_outputs_in_order(self):
        p = {"pass_volume":40,"target_share":.25,"catch_rate":.6,"yards_per_catch":12}
        self.assertEqual(chain.expected(p),{"TGT":10,"REC":6,"REC_YDS":72})
        self.assertEqual(chain.expected({**p,"yards_per_catch":10}),{"TGT":10,"REC":6,"REC_YDS":60})
        self.assertEqual(chain.expected({**p,"catch_rate":.5}),{"TGT":10,"REC":5,"REC_YDS":60})

    def test_integer_outcomes_catch_targets_order_and_determinism(self):
        p = {"pass_volume":40,"target_share":.25,"catch_rate":.6,"yards_per_catch":12}
        args = p,[37,40,43],[10,12,14],25,500
        a = chain.simulated(*args)
        self.assertEqual(a,chain.simulated(*args))
        self.assertTrue(all(type(x) is int for row in a for x in row))
        self.assertTrue(all(0<=c<=t and (c or y==0) for t,c,y in a))
        self.assertLess(abs(sum(row[0] for row in a)/len(a)-10),.5)

    def test_zero_catches_zero_yards_positive_targets_possible(self):
        p = {"pass_volume":30,"target_share":.5,"catch_rate":0,"yards_per_catch":13}
        a = chain.simulated(p,[28,30,32],[12,13,14],42,100)
        self.assertTrue(all(c == y == 0 for t,c,y in a))
        self.assertTrue(any(t > 0 for t,c,y in a))


if __name__=="__main__":
    unittest.main()
