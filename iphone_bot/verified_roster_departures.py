"""Apply explicitly verified NBA departures without rewriting observed history.

Receipts are reviewed official transaction evidence, not a complete live roster.
They only exclude a documented former-team assignment after its effective time.
New-team predictions still need the publisher's normal same-team game history.
"""
from datetime import datetime, timezone
import re


def when(value):
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return stamp.astimezone(timezone.utc) if stamp.tzinfo else None
    except (TypeError, ValueError):
        return None


def valid_departure(receipt, now):
    if not isinstance(receipt, dict):
        return False
    effective, observed = (when(receipt.get(key)) for key in ("effective_at", "observed_at"))
    player_id = receipt.get("player_id")
    sources = receipt.get("sources")
    if (receipt.get("status") not in {"OFFICIAL_TRADE_VERIFIED", "OFFICIAL_WAIVER_SIGNING_VERIFIED"}
            or not isinstance(player_id, str) or not re.fullmatch(r"\d+", player_id)
            or not isinstance(receipt.get("player"), str) or not receipt["player"].strip()
            or not all(isinstance(receipt.get(key), str) and re.fullmatch(r"[A-Z]{3}", receipt[key])
                       for key in ("departed_team", "destination_team"))
            or receipt["departed_team"] == receipt["destination_team"]
            or not effective or not observed or not effective <= observed <= now
            or not isinstance(sources, list) or not all(isinstance(url, str) for url in sources)):
        return False
    releases = {match.group(1) for url in sources
                if (match := re.fullmatch(r"https://www\.nba\.com/([a-z0-9-]+)/news/[^?#\s]+", url))}
    profile = any(re.fullmatch(r"https://www\.nba\.com/player/" + player_id + r"/[a-z0-9-]+", url)
                  for url in sources)
    if receipt["status"] == "OFFICIAL_TRADE_VERIFIED":
        return len(releases) >= 2 and profile
    # A waiver followed by a signing has no two-team trade release. Require
    # the reviewed league transaction register, a signing team release and
    # the exact numeric player profile instead. Other receipt types cannot
    # use this route; neither route implies new-team forecast eligibility.
    transactions = "https://www.nba.com/players/transactions" in sources
    return len(releases) >= 1 and transactions and profile


def merge_departures(*reports, now=None):
    now = now or datetime.now(timezone.utc)
    merged = {}
    for report in reports:
        values = report.get("roster_departures", []) if isinstance(report, dict) else []
        for receipt in values if isinstance(values, list) else []:
            if not valid_departure(receipt, now):
                continue
            # Retain contradictory destinations for the same instant so they
            # cannot be collapsed into an accidental authorization.
            key = (receipt["player_id"], receipt["departed_team"],
                   receipt["destination_team"], when(receipt["effective_at"]).isoformat())
            previous = merged.get(key)
            if previous is None or when(receipt["observed_at"]) < when(previous["observed_at"]):
                merged[key] = receipt
    return sorted(merged.values(), key=lambda row: (row["effective_at"], row["player_id"], row["departed_team"]))


def departed_before(player_id, team, event_start, reports, now):
    """Reject a documented former team, respecting a later verified return."""
    tip = when(event_start)
    if not tip:
        return False
    moves = [receipt for receipt in merge_departures(*reports, now=now)
             if str(player_id) == receipt["player_id"] and when(receipt["effective_at"]) <= tip]
    if not moves:
        return False
    latest = max(when(receipt["effective_at"]) for receipt in moves)
    destinations = {receipt["destination_team"] for receipt in moves
                    if when(receipt["effective_at"]) == latest}
    former_teams = {receipt["departed_team"] for receipt in moves}
    if len(destinations) != 1:
        # Conflicting latest receipts do not authorize any involved assignment.
        return team in former_teams | destinations
    return team in former_teams and team not in destinations


def apply_departures(report, evidence, now):
    receipts = merge_departures(report, evidence, now=now)
    proof = {"roster_departures": receipts}
    rows = report.get("predictions", [])
    kept = [row for row in rows if not departed_before(row.get("player_id"), row.get("team"),
            row.get("start"), [proof], now)]
    result = {**report, "predictions": kept, "roster_departures": receipts,
        "roster_departure_scope": "DOCUMENTED_OFFICIAL_DEPARTURES_ONLY",
        "roster_departure_rows_withheld": len(rows) - len(kept),
        "games_covered": len({row.get("game") for row in kept})}
    if rows and not kept and report.get("status") == "PREGAME_PROJECTIONS_NO_LINES":
        result["status"] = "NO_ELIGIBLE_PLAYER_PROJECTIONS"
    return result
