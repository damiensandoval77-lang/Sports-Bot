"""Explicit inactive evidence must retain exact game and GSIS identity."""
import copy
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import export_nfl_verified_inactives as e
from reconcile_nfl_picks import verified_inactives


def game():
    return {"game_id": "2026_11_MIA_BUF", "week": 11, "away": "MIA", "home": "BUF",
            "status": "final", "away_score": 7, "home_score": 20}


def report_html(body=None, **metadata):
    article = {"@type": "NewsArticle", "url": e.article_url(11),
               "headline": "NFL Week 11 inactives: Players ruled out",
               "description": "Inactive reports for the 2026 NFL season.",
               "datePublished": "2026-11-22T16:00:00Z", **metadata}
    body = body or "<h3>BILLS</h3><ul><li>WR Named Player</li><li>QB Backup Player (emergency third QB)</li></ul>"
    return (f'<script type="application/ld+json">{json.dumps(article)}</script>'
            '<a href="https://www.nfl.com/games/dolphins-at-bills-2026-reg-11">Game</a>'
            '<div class="story-part-rich-text-editor-wrapper">' + body + '</div>').encode()


def candidate(**kwargs):
    return {"game_id": game()["game_id"], "player_id": "00-0000001", "team": "BUF",
            "player": "Named Player", **kwargs}


def registry():
    return {"00-0000001": {"gsis_id": "00-0000001", "display_name": "Named Player"}}


def collect(report=None, row=None, identity=None, fixture=None):
    report = report or e.parse_report(report_html(), 11)
    fixture = fixture or game()
    return e.collect_inactives([row or candidate()], {fixture["game_id"]: fixture}, {11: report}, identity or registry())


class TestOfficialInactives(unittest.TestCase):
    def thursday(self, **metadata):
        fixture = {"game_id": "2026_15_SF_LAC", "week": 15, "away": "SF", "home": "LAC",
                   "status": "final", "away_score": 31, "home_score": 21,
                   "kickoff_utc": "2026-12-18T01:15:00+00:00"}
        article = {"@type": "NewsArticle", "url": e.thursday_url(fixture),
                   "headline": "Week 15 Thursday night inactives: San Francisco 49ers at Los Angeles Chargers",
                   "description": "Official Thursday night inactives", "datePublished": "2026-12-17T23:49:02Z", **metadata}
        raw = (f'<script type="application/ld+json">{json.dumps(article)}</script>'
               '<a href="/games/49ers-at-chargers-2026-reg-15">Game</a>'
               '<div class="story-part-rich-text-editor-wrapper"><h3>CHARGERS</h3><ul>'
               '<li>WR Tre Harris</li><li>QB Jake Browning (emergency third QB)</li></ul></div>').encode()
        return fixture, raw

    def test_thursday_article_resolves_exact_inactive_without_sunday_roundup(self):
        fixture, raw = self.thursday()
        report = e.parse_report(raw, 15, game=fixture, now=datetime(2026, 12, 18, 7, tzinfo=timezone.utc))
        row = candidate(game_id=fixture["game_id"], team="LAC", player="Tre Harris", player_id="00-0040727")
        identity = {"00-0040727": {"gsis_id": "00-0040727", "display_name": "Tre Harris"}}
        records = e.collect_inactives([row], {fixture["game_id"]: fixture}, {fixture["game_id"]: report}, identity)
        self.assertEqual(len(records), 1)
        self.assertTrue(e.validate_record(records[0], fixture))
        self.assertNotIn(("LAC", "Jake Browning"), report["entries"])
        changed = copy.deepcopy(records[0]); changed["published_at"] = "2026-12-18T02:00:00Z"
        self.assertFalse(e.validate_record(changed, fixture))

    def test_thursday_requires_ordered_fixture_day_and_pre_kickoff_publication(self):
        for metadata in ({"headline": "Week 15 Thursday night inactives: Los Angeles Chargers at San Francisco 49ers"},
                         {"datePublished": "2026-12-16T23:49:02Z"},
                         {"datePublished": "2026-12-18T02:00:00Z"},
                         {"datePublished": "2027-12-17T23:49:02Z"}):
            fixture, raw = self.thursday(**metadata)
            with self.subTest(metadata=metadata), self.assertRaises(ValueError):
                e.parse_report(raw, 15, game=fixture, now=datetime(2026, 12, 18, 7, tzinfo=timezone.utc))
        fixture, raw = self.thursday()
        fixture["kickoff_utc"] = "2026-12-19T01:15:00Z"
        self.assertIsNone(e.thursday_url(fixture))
        with self.assertRaises(ValueError):
            e.parse_report(raw, 15, game=fixture)

    def test_explicit_team_list_and_stable_identity_release_only_that_game(self):
        rows = collect()
        self.assertEqual(len(rows), 1)
        self.assertTrue(e.validate_record(rows[0], game()))
        self.assertEqual(rows[0]["player_id"], "00-0000001")
        self.assertIn("source_sha256", rows[0]["evidence"])

    def test_emergency_qb_and_prose_mentions_are_not_inactive_evidence(self):
        p = e.parse_report(report_html(), 11)
        self.assertNotIn(("BUF", "Backup Player"), p["entries"])
        p = e.parse_report(report_html('<h3>BILLS</h3><p>Named Player is active.</p><ul><li>WR Another Player</li></ul>'), 11)
        self.assertEqual(collect(report=p), [])

    def test_plain_team_heading_used_in_actual_nfl_article_is_supported(self):
        p = e.parse_report(report_html('<p>BILLS</p><ul><li>WR Named Player</li></ul>'), 11)
        self.assertEqual(len(collect(report=p)), 1)

    def test_wrong_season_week_or_canonical_article_rejected(self):
        for change in ({"description": "2025 NFL season"}, {"headline": "NFL Week 12 inactives"},
                       {"url": e.article_url(12)}, {"datePublished": "not-a-timestamp"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                e.parse_report(report_html(**change), 11)

    def test_wrong_fixture_team_or_registry_identity_cannot_void(self):
        self.assertEqual(collect(row=candidate(team="MIA")), [])
        self.assertEqual(collect(identity={"00-0000001": {"gsis_id": "00-0000001", "display_name": "Different Person"}}), [])
        p = e.parse_report(report_html(), 11)
        p["game_links"] = {"https://www.nfl.com/games/bills-at-dolphins-2026-reg-11"}
        self.assertEqual(collect(report=p), [])
        g = game(); g["status"] = "scheduled"
        self.assertEqual(collect(fixture=g), [])

    def test_no_exact_gsis_key_means_no_void_even_when_names_match(self):
        self.assertEqual(collect(identity={"different": {"gsis_id": "different", "display_name": "Named Player"}}), [])

    def test_duplicate_registry_ids_fail_closed(self):
        with self.assertRaisesRegex(ValueError, "Duplicate GSIS"):
            e.registry_index([registry()["00-0000001"], registry()["00-0000001"]])

    def test_new_receipt_is_revalidated_by_the_grader(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder); records = collect()
            (root / "schedule_2026.json").write_text(json.dumps({"games": [game()]}))
            path = root / "verified_inactives_2026.json"
            path.write_text(json.dumps({"season": 2026, "inactives": records}))
            self.assertEqual(verified_inactives(root), {(game()["game_id"], "00-0000001")})
            records[0]["evidence"]["gsis_id"] = "different"
            path.write_text(json.dumps({"season": 2026, "inactives": records}))
            with self.assertRaisesRegex(ValueError, "exact-game"):
                verified_inactives(root)

    def test_publication_retry_keeps_existing_and_verified_new_records(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder); record = collect()[0]
            (root / "schedule_2026.json").write_text(json.dumps({"games": [game()]}))
            current = {"season": 2026, "inactives": [{"game_id": "prior", "player_id": "prior", "player": "Prior", "team": "MIA"}]}
            target = root / "verified_inactives_2026.json"
            target.write_text(json.dumps(current))
            saved = root / "saved.json"
            saved.write_text(json.dumps({"season": 2026, "inactives": [record]}))
            e.merge_saved_evidence(saved, root)
            self.assertEqual(len(json.loads(target.read_text())["inactives"]), 2)
            # An older capture never overwrites main's durable same-identity receipt.
            prior = json.loads(target.read_text())
            e.merge_saved_evidence(saved, root)
            self.assertEqual(json.loads(target.read_text()), prior)

    def test_publication_retry_rejects_changed_identity(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder); record = collect()[0]
            (root / "schedule_2026.json").write_text(json.dumps({"games": [game()]}))
            target = root / "verified_inactives_2026.json"
            target.write_text(json.dumps({"season": 2026, "inactives": [record]}))
            bad = copy.deepcopy(record); bad["team"] = "MIA"
            saved = root / "saved.json"
            saved.write_text(json.dumps({"season": 2026, "inactives": [bad]}))
            with self.assertRaisesRegex(ValueError, "identity conflict"):
                e.merge_saved_evidence(saved, root)


class ExemptReceipt(unittest.TestCase):
 def test_exact_reviewed_game_only(self):
  row=json.loads((Path(__file__).resolve().parents[1]/'docs/nfl/data/verified_inactives_2026.json').read_text())
  receipt=next(r for r in row['inactives'] if r['game_id']=='2026_16_CLE_BAL' and r['player_id']=='00-0036550')
  game={'game_id':'2026_16_CLE_BAL','season':2026,'week':16,'kickoff_utc':'2026-12-27T18:00:00Z','home':'BAL','away':'CLE','home_score':23,'away_score':20,'status':'final'}
  self.assertTrue(e.validate_record(receipt,game))
  for change in [{'game_id':'wrong'},{'week':15},{'status':'live'},{'home_score':24},{'kickoff_utc':'2026-12-27T18:05:00Z'}]:
   self.assertFalse(e.validate_record(receipt,{**game,**change}))
  for change in [{'player_id':'wrong'},{'team':'CLE'},{'source_url':'https://example.invalid'},{'published_at':'2026-12-28T00:00:00Z'}]:
   self.assertFalse(e.validate_record({**receipt,**change},game))
  tampered=copy.deepcopy(receipt);tampered['evidence']['status']='REINSTATED'
  self.assertFalse(e.validate_record(tampered,game))

if __name__ == "__main__":
    unittest.main()

