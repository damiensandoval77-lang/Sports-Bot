"""Exact PrizePicks offensive scoring from complete nflverse final components.

The generic nflverse PPR total uses different turnover penalties. Recompute
the published PrizePicks rules, and refuse missing or ambiguous components.
This does not create predictions or infer participation from an absent row.
"""
import math
from decimal import Decimal

SCHEMA = "NFLVERSE_PRIZEPICKS_FINAL_COMPONENTS_V1"
SOURCE = "https://github.com/nflverse/nflverse-data/releases/download/stats_player/stats_player_week_2026.parquet"
SCORING_REFERENCE = "https://www.prizepicks.com/playbook-article/how-to-play-prizepicks-nfl-fantasy-scoring-system"
OFFENSIVE_POSITIONS = {"QB", "RB", "FB", "WR", "TE"}
BASE_FIELDS = ("passing_yards", "passing_tds", "passing_interceptions",
               "rushing_yards", "rushing_tds", "receptions",
               "receiving_yards", "receiving_tds")
EXTRA_FIELDS = ("passing_2pt_conversions", "rushing_2pt_conversions",
                "receiving_2pt_conversions", "sack_fumbles_lost",
                "rushing_fumbles_lost", "receiving_fumbles_lost",
                "fumbles_lost_total", "special_teams_tds", "fumble_recovery_tds")
REQUIRED_FIELDS = BASE_FIELDS + EXTRA_FIELDS
YARD_FIELDS = {"passing_yards", "rushing_yards", "receiving_yards"}


def finite_number(value):
    if isinstance(value, bool):
        return None
    try:
        value = float(value)
        return value if math.isfinite(value) else None
    except (TypeError, ValueError):
        return None


def components_complete(player, game_id=None):
    """Present zeroes are evidence; absent values are never replaced by zero."""
    values = {key: finite_number(player.get(key)) for key in REQUIRED_FIELDS}
    if any(value is None for value in values.values()):
        return False
    if any(not value.is_integer() or (key not in YARD_FIELDS and value < 0)
           for key, value in values.items()):
        return False
    if str(player.get("position", "")).upper() not in OFFENSIVE_POSITIONS:
        return False
    # PrizePicks Fantasy Score eligibility explicitly allows an offensive
    # snap OR a return touchdown. The specific scoring rule takes precedence
    # over the general offensive-snap DNP rule for yardage/count props.
    participation = [finite_number(player.get(key)) for key in
                     ("attempts", "carries", "targets")]
    if not any(value is not None and value > 0 for value in participation) and values["special_teams_tds"] == 0:
        from nfl_verified_participation import verified_offensive_snaps
        if not verified_offensive_snaps(player, game_id):
            return False
    # The aggregate recovery-TD field covers all units. Positive values need
    # an event-level offensive attribution; never credit a defensive score.
    if values["fumble_recovery_tds"] != 0:
        return False
    offensive_losses = sum(values[key] for key in
                           ("sack_fumbles_lost", "rushing_fumbles_lost", "receiving_fumbles_lost"))
    # A different total signals a fumble in another unit. Keep it pending
    # until its applicable scoring treatment is explicitly established.
    if values["fumbles_lost_total"] != offensive_losses:
        return False
    return True


def attach_source_receipt(player, game_id):
    if not components_complete(player, game_id):
        return
    player["fantasy_components"] = {
        "schema": SCHEMA,
        "source_url": SOURCE,
        "scoring_reference": SCORING_REFERENCE,
        "game_id": game_id,
        "player_id": player["player_id"],
        "team": player["team"],
        "scope": "FINAL_OFFENSIVE_COMPONENTS_NO_AMBIGUOUS_RECOVERY_OR_FUMBLE",
    }


def exact_score(player, game_id):
    proof = player.get("fantasy_components")
    if not isinstance(proof, dict) or not game_id:
        return None
    expected = {"schema": SCHEMA, "source_url": SOURCE,
                "scoring_reference": SCORING_REFERENCE,
                "game_id": game_id, "player_id": player.get("player_id"),
                "team": player.get("team"),
                "scope": "FINAL_OFFENSIVE_COMPONENTS_NO_AMBIGUOUS_RECOVERY_OR_FUMBLE"}
    if any(proof.get(key) != value for key, value in expected.items()):
        return None
    if not components_complete(player, game_id):
        return None
    v = {key: Decimal(str(player[key])) for key in REQUIRED_FIELDS}
    score = (Decimal("0.04") * v["passing_yards"] + 4 * v["passing_tds"]
             - v["passing_interceptions"] + Decimal("0.1") * v["rushing_yards"]
             + 6 * v["rushing_tds"] + v["receptions"]
             + Decimal("0.1") * v["receiving_yards"] + 6 * v["receiving_tds"]
             - v["fumbles_lost_total"] + 6 * v["special_teams_tds"]
             + 2 * sum(v[key] for key in
                       ("passing_2pt_conversions", "rushing_2pt_conversions", "receiving_2pt_conversions")))
    return float(score)
