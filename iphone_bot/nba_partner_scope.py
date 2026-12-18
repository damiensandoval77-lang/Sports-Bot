"""Independent accounting of the returned NBA partner response.

This deliberately does not certify the entire provider catalogue. The request
is filtered to league 7 and single-stat offers; only its returned rows can be
audited without further source evidence.
"""
import math
import re
from collections import Counter
from datetime import timedelta
from .nba_standard_quote_archive import PARTNER, valid_provider, valid_quote, moment

SCHEMA = "NBA_PARTNER_RETURNED_SCOPE_V1"
SCOPE = "NBA league 7, single_stat=true, standard full-game single-player two-sided offers"
MARKET_MAP = dict(zip(("Points","Rebounds","Assists","Pts+Rebs+Asts"),
                      ("player_points","player_rebounds","player_assists","player_points_rebounds_assists")))


def valid_scope_quote(q, checked):
    if not isinstance(q, dict) or not checked or q.get("source") != PARTNER:
        return False
    tip, seen, captured = (moment(q.get(k)) for k in ("event_start","observed_at","captured_at"))
    raw_stat = q.get("raw_stat_type")
    line = q.get("line")
    if not (isinstance(raw_stat, str) and 1 <= len(raw_stat) <= 100
            and raw_stat == raw_stat.strip() and raw_stat.isprintable()
            and isinstance(q.get("player"), str) and q["player"].strip()
            and q.get("league") == "NBA" and q.get("bookmaker") == "prizepicks"
            and q.get("is_standard") is True
            and re.fullmatch(r"(?:401\d{6}|002\d{7})", str(q.get("canonical_game_id", "")))
            and isinstance(q.get("matchup"),str) and " @ " in q["matchup"]
            and type(line) in (float,int) and math.isfinite(line) and line >= 0
            and all((tip,seen,captured)) and seen <= captured <= checked < tip
            and q.get("player_identity_verified") is False
            and all(k in q and q[k] is None for k in ("model_projection","hit_estimate","grade"))
            and valid_provider(q)):
        return False
    if q.get("market_key") != MARKET_MAP.get(raw_stat):
        return False
    return (valid_quote(q,checked) and q.get("quote_only") is False if q.get("market_key") is not None
            else q.get("quote_only") is True)


def audit(receipt, now):
    """Verify fresh, explicit returned-row accounting; never extrapolate offers."""
    result = dict(status="UNVERIFIED", returned_scope_complete=False, provider_board_complete=False,
                  source_scope=SCOPE)
    try:
        checked = moment(receipt["checked_at"])
        rows = receipt["standard_rows"]
        pages = receipt["page_counts"]
        raw, declared = receipt["returned_rows"], receipt["declared_total_count"]
        nonstandard, unknown = receipt["nonstandard_rows"], receipt["unclassified_rows"]
        if (receipt["schema"] != SCHEMA or receipt["source_scope"] != SCOPE
                or not checked or not timedelta() <= now-checked <= timedelta(minutes=90)
                or not isinstance(rows,list) or not isinstance(pages,list) or not pages
                or type(receipt["declared_pages"]) is not int
                or len(pages) != receipt["declared_pages"]
                or not all(type(v) is int and v >= 0 for v in [raw,nonstandard,unknown,*pages])
                or sum(pages) != raw or len(rows)+nonstandard+unknown != raw):
            return result
        ids=set()
        reasons=Counter()
        stats=Counter()
        accepted=0
        for row in rows:
            pid=row["provider_projection_id"]
            if not re.fullmatch(r"[0-9]{1,20}",pid) or pid in ids:
                return result
            ids.add(pid)
            q=row.get("quote")
            if q is None:
                reason=row.get("reason")
                if not isinstance(reason,str) or not reason:
                    return result
                reasons[reason]+=1
            else:
                if row.get("reason") is not None or q.get("provider_projection_id") != pid or not valid_scope_quote(q,checked):
                    return result
                stats[q["raw_stat_type"]]+=1
                accepted+=1
        count_verified=type(declared) is int and declared==raw
        # A complete returned scope still says nothing about an unrequested league,
        # multi-player offer, missing fixture, or the provider's unpublished lines.
        complete=bool(count_verified and not unknown and not reasons and raw>0)
        result.update(status="RETURNED_SCOPE_VERIFIED" if complete else "OBSERVED_PARTIAL",
                      returned_scope_complete=complete, declared_count_verified=count_verified,
                      checked_at=checked.isoformat(), returned_rows=raw, standard_rows=len(rows),
                      standard_quotes_verified=accepted, quote_only_or_supported_by_stat=dict(stats),
                      excluded_standard_by_reason=dict(reasons), unclassified_rows=unknown)
        return result
    except (KeyError,TypeError,ValueError,AttributeError,OverflowError):
        return result


def audit_board(board, now):
    partner=board.get("partner_coverage") if isinstance(board,dict) else None
    return audit(partner.get("raw_scope_receipt",{}) if isinstance(partner,dict) else {},now)


def contract_key(quote):
    """Exact provider identity and threshold; no player-name-only matching."""
    return (str(quote["canonical_game_id"]), moment(quote["event_start"]), quote["event_id"],
            quote["provider_player_id"], quote["player"], quote["provider_team"],
            quote["provider_opponent"], quote["market_key"], float(quote["line"]))


def observed_pages_accounted(receipt):
    """Replay actual page headers, IDs and clocks; no missing count inference."""
    try:
        pages = receipt["page_observations"]
        count = receipt["declared_pages"]
        checked = moment(receipt["checked_at"])
        if (type(count) is not int or not 1 <= count <= 6 or not isinstance(pages, list)
                or len(pages) != count or len(receipt["page_counts"]) != count or not checked):
            return False
        identifiers = {}
        previous = None
        for index, page in enumerate(pages):
            observed = moment(page["observed_at"])
            ids = page["returned_projection_ids"]
            if (type(page["current_page"]) is not int or page["current_page"] != index+1
                    or type(page["total_pages"]) is not int or page["total_pages"] != count
                    or page["declared_total_count"] != receipt["declared_total_count"]
                    or not observed or not timedelta() <= checked-observed <= timedelta(minutes=5)
                    or (previous and observed < previous)
                    or not isinstance(ids,list) or len(ids) != receipt["page_counts"][index]
                    or (count > 1 and not ids)):
                return False
            for pid in ids:
                if not isinstance(pid,str) or not re.fullmatch(r"[0-9]{1,20}",pid) or pid in identifiers:
                    return False
                identifiers[pid] = observed
            previous = observed
        if previous != checked or len(identifiers) != receipt["returned_rows"]:
            return False
        for row in receipt["standard_rows"]:
            observed = identifiers.get(row["provider_projection_id"])
            if not observed:
                return False
            q = row.get("quote")
            if q is not None and (moment(q["observed_at"]) != observed or moment(q["captured_at"]) != observed):
                return False
        return True
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        return False


def returned_standard_evidence(board, now):
    """A complete recent response can distinguish saved offers from its contents.

    This verifies only the requested endpoint's returned scope, never the
    provider's entire catalogue. Missing/partial pagination, ambiguous player
    markets, parser errors or stale evidence cannot erase a currentness hold.
    A known ineligible offer is an explicit exclusion, not a parser failure.
    """
    try:
        partner = board["partner_coverage"]
        receipt = partner["raw_scope_receipt"]
        proof = audit(receipt, now)
        checked = moment(receipt["checked_at"])
        declared = proof.get("declared_count_verified") is True
        pages = receipt.get("declared_total_count") is None and observed_pages_accounted(receipt)
        if (partner.get("status") != "observed" or not (declared or pages)
                or proof.get("unclassified_rows") != 0
                or not checked or moment(partner.get("checked_at")) != checked
                or moment(partner.get("last_success")) != checked
                or type(partner.get("pages")) is not int or not 1 <= partner["pages"] <= 6
                or partner["pages"] != receipt["declared_pages"]
                or type(partner.get("raw")) is not int or partner["raw"] != receipt["returned_rows"]
                or any(reason not in {"ineligible_offer", "other_market_or_tier", "not_full_game_single_player"}
                       for reason in proof.get("excluded_standard_by_reason", {}))):
            return None
        rows = [row["quote"] for row in receipt["standard_rows"]
                if row.get("quote") is not None and row["quote"].get("market_key") is not None]
        keys = [contract_key(q) for q in rows]
        # A stable provider fixture/player/market cannot have conflicting
        # returned offers. Names and team labels must not split that identity
        # and disguise a second price or contradictory player description.
        stable = {(key[0], key[1], key[2], key[3], key[7]) for key in keys}
        if (type(partner.get("accepted")) is not int or partner["accepted"] != len(rows)
                or len(stable) != len(keys)):
            return None
        return {"checked_at": checked, "contracts": frozenset(keys), "source_scope": SCOPE,
                "basis": "DECLARED_TOTAL_COUNT" if declared else "OBSERVED_PAGE_SEQUENCE"}
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        return None


def retained_only(quote, evidence):
    """True only when a later verified response did not return this contract."""
    try:
        captured = moment(quote.get("captured_at"))
        return bool(evidence and quote.get("source") == PARTNER and captured
                    and captured <= evidence["checked_at"]
                    and contract_key(quote) not in evidence["contracts"])
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        return False
