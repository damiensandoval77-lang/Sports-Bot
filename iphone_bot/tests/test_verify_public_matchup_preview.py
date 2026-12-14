"""The real-browser research gate must not convert missing evidence to success."""
import unittest

from iphone_bot.verify_public_matchup_preview import RELEASE,SHELL_RELEASE,assess_preview


class MatchupPreviewEvidenceTests(unittest.TestCase):
    def evidence(self):
        return dict(shellRelease=SHELL_RELEASE,wrapperVerified=True,release=RELEASE,
            matchupPreviewRows=3,visiblePreviewCards=1,selectedCardVisible=True,
            noRedundantCardLabel=True,noRedundantDetailLabel=True,
            detailExplainsUncertainty=True,noCertifiedHitChance=True,
            cardEstimateUncalibrated=True,frozenValuesUnchanged=True,browser_errors=[])

    def test_actual_eligible_uncalibrated_preview_and_unchanged_forecast_pass(self):
        self.assertEqual(assess_preview(self.evidence())["status"],"READY")

    def test_missing_or_nonrendered_research_cannot_pass(self):
        for field,value in (("matchupPreviewRows",0),("visiblePreviewCards",0),
                            ("selectedCardVisible",False)):
            with self.subTest(field=field):
                data=self.evidence();data[field]=value
                self.assertEqual(assess_preview(data)["status"],"BLOCKED")

    def test_separate_shell_and_live_release_identities_are_both_required(self):
        for field in ("shellRelease","release"):
            data=self.evidence();data[field]="stale"
            self.assertEqual(assess_preview(data)["status"],"BLOCKED")

    def test_certification_label_mutated_forecast_or_hidden_uncertainty_fail(self):
        for field in ("noCertifiedHitChance","cardEstimateUncalibrated",
                      "detailExplainsUncertainty","frozenValuesUnchanged"):
            with self.subTest(field=field):
                data=self.evidence();data[field]=False
                self.assertEqual(assess_preview(data)["status"],"BLOCKED")

    def test_browser_crash_is_not_a_coverage_measurement(self):
        data=self.evidence();data["browser_errors"]=["render failed"]
        self.assertIn("NO_BROWSER_ERRORS",assess_preview(data)["reasons"])


if __name__=="__main__":unittest.main()
