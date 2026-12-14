import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from nfl_unresolved_source_audit import espn_evidence
class EvidenceTests(unittest.TestCase):
    def test_exact_id_and_team_flags_only(self):
        payload={"rosters":[{"team":{"abbreviation":"JAX"},"athletes":[{"athlete":{"id":"12"},"didNotPlay":True,"active":False},
            {"athlete":{"id":"13"},"didNotPlay":True}]},{"team":{"abbreviation":"TEN"},"athletes":[{"athlete":{"id":"12"},"didNotPlay":False}]}]}
        result=espn_evidence(payload,"12","JAX")
        self.assertEqual(len(result),1)
        self.assertIs(result[0]["flags"]["didNotPlay"],True)
        self.assertFalse(espn_evidence(payload,"99","JAX"))
    def test_absence_never_implies_dnp(self):
        self.assertFalse(espn_evidence({},"12","JAX"))
if __name__=="__main__":unittest.main()
