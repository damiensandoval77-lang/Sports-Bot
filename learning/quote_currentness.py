"""Replay current offer availability without renewing a frozen forecast.

The original quote and probability clocks remain unchanged. A separately
verified returned-scope receipt may establish that the same NBA contract was
observed again. It cannot renew sportsbook prices, payouts, model evidence or
an offer omitted from that later response.
"""

import copy
import math

from iphone_bot import nba_partner_scope as scope
from iphone_bot.nba_standard_quote_archive import PARTNER
from .feeds import stamp


SCHEMA = "DAMES_QUOTE_CURRENTNESS_V1"
IDENTITY_FIELDS = ("source", "bookmaker", "is_standard", "period", "provider_start",
                   "provider_event_id", "provider_player_id", "provider_player", "provider_opponent")
MARKETS = {"PTS": "player_points", "REB": "player_rebounds", "AST": "player_assists",
           "PRA": "player_points_rebounds_assists"}
PARTNER_FIELDS = ("status", "checked_at", "last_success", "pages", "raw", "accepted",
                  "raw_scope_receipt")


def snapshot(board, now):
    """Retain the replayable source proof once per report, not once per card."""
    if not scope.returned_standard_evidence(board, now):
        return None
    return dict(schema=SCHEMA, partner_coverage={
        key: copy.deepcopy(board["partner_coverage"][key]) for key in PARTNER_FIELDS})


def index(saved, now):
    """Validate once per report evaluation; never trust a status flag alone."""
    if not isinstance(saved, dict) or saved.get("schema") != SCHEMA:
        return {}
    evidence = scope.returned_standard_evidence(saved, now)
    if not evidence:
        return {}
    rows = saved["partner_coverage"]["raw_scope_receipt"]["standard_rows"]
    quotes = {scope.contract_key(row["quote"]): row["quote"] for row in rows
              if row.get("quote") is not None and row["quote"].get("market_key") is not None}
    return dict(evidence=evidence, quotes=quotes)


def observation(card, now, current=None):
    """Return an exact later observation, an explicit omission, or no override."""
    unavailable = dict(status="unverified", observed_at=None)
    if not current or not isinstance(card, dict):
        return unavailable
    try:
        if (card.get("sport") != "NBA" or card.get("source") != PARTNER
                or card.get("bookmaker") != "prizepicks" or card.get("is_standard") is not True
                or card.get("period") != "full_game" or card.get("stat") not in MARKETS
                or type(card.get("line")) not in (int, float) or not math.isfinite(card["line"]) or card["line"] < 0
                or stamp(card.get("provider_start")) != stamp(card.get("start"))
                or any(not isinstance(card.get(k), str) or not card[k]
                       for k in ("game", "team", "player", "provider_event_id", "provider_player_id", "provider_player", "provider_opponent"))):
            return unavailable
        start, observed, captured = (stamp(card.get(k)) for k in ("start", "observed", "capture"))
        checked = current["evidence"]["checked_at"]
        if not all((start, observed, captured)) or not observed <= captured <= checked <= now < start:
            return unavailable
        quote = dict(canonical_game_id=card["game"], event_start=card["start"],
                     event_id=card["provider_event_id"], provider_player_id=card["provider_player_id"],
                     player=card["provider_player"], provider_team=card["team"],
                     provider_opponent=card["provider_opponent"], market_key=MARKETS[card["stat"]], line=card["line"])
        found = current["quotes"].get(scope.contract_key(quote))
        summary = dict(checked_at=checked.isoformat(), source=PARTNER,
                       source_scope=current["evidence"]["source_scope"], basis=current["evidence"]["basis"])
        if found is None:
            return dict(summary, status="saved_only", observed_at=None)
        seen = stamp(found["observed_at"])
        # Page observation is the clock for this quote, not the last page time.
        if not captured <= seen <= checked:
            return unavailable
        return dict(summary, status="current", observed_at=seen.isoformat(),
                    provider_projection_id=found["provider_projection_id"])
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        return unavailable


def observed_at(card, now, current=None):
    result = observation(card, now, current)
    if result["status"] == "saved_only":
        return None
    return (stamp(result["observed_at"]) if result["status"] == "current"
            else stamp(card.get("observed", card.get("capture"))))
