import copy
import unittest
from game_predictions.common import _cdf_from_scores, simulate

class SimulationTests(unittest.TestCase):
    def fixture(self, sport="NBA"):
        game = dict(sport=sport, game_id="future", start="2027-01-03T01:00:00+00:00", home="BOS", away="NYK", game_type="REG")
        home, away, sd = (115.,109.,11.) if sport=="NBA" else (24.,21.,10.)
        forecast = dict(status="ready", model=sport+("_GAME_V2" if sport=="NFL" else "_GAME_V1"), projection=dict(home_score=home,away_score=away,total=home+away,home_margin=home-away), uncertainty=dict(home_sd=sd,away_sd=sd,score_correlation=.15))
        if sport == "NFL":
            forecast["uncertainty"]["final_tie_probability"] = .5 / 210
        return game, forecast

    def nfl_fixture(self):
        game, forecast = self.fixture("NFL")
        forecast["uncertainty"]["score_support"] = {str(k):n for k,n in [(0,2),(3,4),(7,8),(10,9),(14,9),(17,22),(20,23),(21,25),(24,35),(27,18),(28,18),(31,10),(35,7),(42,3),(49,1)]}
        return game, forecast

    def test_totals_margins_and_wins_share_one_distribution(self):
        game,f=self.fixture();r=simulate(game,f,2000);d=r['distribution']
        self.assertEqual(sum(d['margin_counts'].values()),2000)
        self.assertEqual(sum(d['total_counts'].values()),2000)
        margin=sum(int(k)*v for k,v in d['margin_counts'].items())/2000
        total=sum(int(k)*v for k,v in d['total_counts'].items())/2000
        self.assertAlmostEqual(margin,r['simulated_means']['home_score']-r['simulated_means']['away_score'],places=2)
        self.assertAlmostEqual(total,r['simulated_means']['home_score']+r['simulated_means']['away_score'],places=2)
        self.assertAlmostEqual(sum(r['probabilities'].values()),1,places=6)
        self.assertEqual(r['probabilities']['tie'],0)
        self.assertGreater(r['probabilities']['home_win'],.5)
        self.assertFalse(r['calibrated'])

    def test_repeats_and_prices_do_not_change_independent_forecast(self):
        game,f=self.fixture();original=copy.deepcopy(f);first=simulate(game,f,1000)
        game['moneyline']={'home':-500,'away':340}
        self.assertEqual(first,simulate(game,f,1000))
        self.assertEqual(f,original)

    def test_nfl_key_numbers_regular_ties_and_postseason(self):
        game,f=self.nfl_fixture()
        r=simulate(game,f,3000)
        self.assertEqual(r['distribution']['method'],'empirical_football_score_copula_v2')
        self.assertGreater(r['probabilities']['tie'],0)
        self.assertAlmostEqual(r['probabilities']['tie'], f['uncertainty']['final_tie_probability'], delta=1/3000)
        self.assertGreater(r['simulation_diagnostics']['proposal_tie_probability'], 4*r['probabilities']['tie'])
        self.assertAlmostEqual(r['simulated_means']['home_score'],24,delta=1)
        self.assertAlmostEqual(r['simulated_means']['away_score'],21,delta=1)
        game['game_type']='POST'
        self.assertEqual(simulate(game,f,1000)['probabilities']['tie'],0)

    def test_empirical_score_uncertainty_changes_realized_width(self):
        game, narrow = self.nfl_fixture()
        narrow['uncertainty'].update(home_sd=5.0, away_sd=5.0)
        wide = copy.deepcopy(narrow)
        wide['uncertainty'].update(home_sd=13.0, away_sd=13.0)
        first, second = simulate(game, narrow, 8000), simulate(game, wide, 8000)
        for side in ('home', 'away'):
            self.assertGreater(second['simulated_sds'][side+'_score'], first['simulated_sds'][side+'_score']+6)
            self.assertAlmostEqual(first['simulated_sds'][side+'_score'], 5, delta=.5)
            self.assertAlmostEqual(second['simulated_sds'][side+'_score'], 13, delta=.6)
            self.assertAlmostEqual(second['simulation_diagnostics']['marginal_fits'][side]['fitted_sd'], 13, places=5)
        self.assertEqual(sum(second['distribution']['total_counts'].values()), 8000)
        self.assertEqual(sum(second['distribution']['margin_counts'].values()), 8000)

    def test_two_moments_match_and_infeasible_variance_is_visible(self):
        _, forecast = self.nfl_fixture()
        support = forecast['uncertainty']['score_support']
        for sd in (7.0, .1, 100.0):
            values, cumulative, diagnostic = _cdf_from_scores(support, 23.5, sd)
            weights = [high-low for high,low in zip(cumulative, [0]+cumulative[:-1])]
            mean = sum(v*w for v,w in zip(values, weights))
            variance = sum((v-mean)**2*w for v,w in zip(values, weights))
            self.assertAlmostEqual(mean, 23.5, places=6)
            self.assertAlmostEqual(variance, diagnostic['applied_variance'], places=5)
            self.assertEqual(diagnostic['variance_clamped'], sd != 7.0)
            self.assertEqual(diagnostic['requested_variance'], sd**2)
            self.assertGreater(diagnostic['applied_variance'], diagnostic['feasible_variance']['minimum'])
            self.assertLess(diagnostic['applied_variance'], diagnostic['feasible_variance']['maximum'])
            self.assertEqual(set(values), {int(v) for v in support})

    def test_simulation_reports_actual_moment_drift_and_clamping(self):
        game, forecast = self.nfl_fixture()
        forecast['uncertainty'].update(home_sd=100.0)
        result = simulate(game, forecast, 3000)
        diagnostic = result['simulation_diagnostics']
        self.assertTrue(diagnostic['marginal_fits']['home']['variance_clamped'])
        self.assertLess(result['simulated_sds']['home_score'], 26)
        for side in ('home', 'away'):
            self.assertAlmostEqual(diagnostic['mean_drift_from_projection'][side],
                result['simulated_means'][side+'_score']-forecast['projection'][side+'_score'], places=2)
            self.assertAlmostEqual(diagnostic['sd_drift_from_requested'][side],
                result['simulated_sds'][side+'_score']-forecast['uncertainty'][side+'_sd'], places=2)

    def test_missing_or_invalid_regular_tie_prior_cannot_create_probability(self):
        game, forecast = self.nfl_fixture()
        for value in (None, float('nan'), -0.1, 1.0, True):
            forecast['uncertainty']['final_tie_probability'] = value
            with self.assertRaises(ValueError):
                simulate(game, forecast, 1000)
        forecast['tie_allowed'] = False
        self.assertEqual(simulate(game, forecast, 1000)['probabilities']['tie'], 0)

    def test_incoherent_or_invalid_parameters_withheld(self):
        game,f=self.fixture()
        for key,value in [('total',2),('home_margin',-90)]:
            bad=copy.deepcopy(f);bad['projection'][key]=value
            with self.assertRaises(ValueError):simulate(game,bad,1000)
        f['uncertainty']['home_sd']=float('nan')
        with self.assertRaises(ValueError):simulate(game,f,1000)

if __name__=='__main__':unittest.main()
