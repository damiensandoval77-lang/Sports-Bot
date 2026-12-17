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
