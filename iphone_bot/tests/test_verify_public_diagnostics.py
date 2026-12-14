"""A clean board must render actual eligible markets or explain an empty feed."""
import unittest
from iphone_bot.verify_public_diagnostics import rendered_eligibility_matches

class PublicDiagnosticsEligibilityTests(unittest.TestCase):
    def observation(self):
        return dict(mode="board",loaded=True,cardsCount=3,eligibleMarketCount=3,
                    playerCardCount=2,eligiblePlayerCount=2,missingMarkets=0,
                    unexpectedMarkets=0,duplicateMarkets=0,emptyVisible=False,emptyText="")

    def test_grouped_players_keep_every_eligible_market(self):
        self.assertTrue(rendered_eligibility_matches(self.observation()))

    def test_one_missing_or_substituted_market_fails_even_if_counts_match(self):
        for changes in ({"cardsCount":2},{"playerCardCount":1},{"missingMarkets":1},
                        {"unexpectedMarkets":1},{"duplicateMarkets":1}):
            self.assertFalse(rendered_eligibility_matches({**self.observation(),**changes}),changes)

    def test_no_eligible_markets_requires_a_visible_honest_empty_state(self):
        empty={**self.observation(),"cardsCount":0,"eligibleMarketCount":0,
               "playerCardCount":0,"eligiblePlayerCount":0,"emptyVisible":True,
               "emptyText":"No NBA upcoming frozen predictions available from the current published feed. No sample data is substituted."}
        self.assertTrue(rendered_eligibility_matches(empty))
        self.assertFalse(rendered_eligibility_matches({**empty,"emptyVisible":False}))
        self.assertFalse(rendered_eligibility_matches({**empty,"emptyText":"No games today"}))
        self.assertFalse(rendered_eligibility_matches({**empty,"eligibleMarketCount":1}))

    def test_loading_unknown_counts_or_wrong_view_cannot_pass_as_empty(self):
        for changes in ({"loaded":False},{"mode":"live"},{"cardsCount":None},
                        {"eligibleMarketCount":-1},{"duplicateMarkets":True}):
            self.assertFalse(rendered_eligibility_matches({**self.observation(),**changes}),changes)

if __name__=="__main__":unittest.main()
