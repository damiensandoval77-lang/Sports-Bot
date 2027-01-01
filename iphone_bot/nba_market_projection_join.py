"""Attach existing pregame model evidence to exact, already purchased NBA lines.

This module makes no network requests. Quote provenance stays unchanged; model
comparisons are separate, uncalibrated evidence and never a grading/pick record.
"""
import argparse
import datetime as dt
import hashlib
import json
import math
import os
import re
import unicodedata
from pathlib import Path
from iphone_bot.nba_standard_quote_archive import PARTNER, valid_provider
from zoneinfo import ZoneInfo
from iphone_bot.verified_roster_departures import departed_before
from iphone_bot import nba_standard_minutes

UTC = dt.timezone.utc
ROOT = Path(__file__).resolve().parents[1]
MARKETS = {"player_points": "PTS", "player_rebounds": "REB", "player_assists": "AST",
           "player_points_rebounds_assists": "PRA"}
METHOD = "CHRONOLOGICAL_VALIDATION_EMPIRICAL_RESIDUALS_UNCALIBRATED"
# Revert new Standard attachments to the original frozen baseline after the
# first matched post-rollout slate underperformed. Continue capturing the
# minutes-only estimate for shadow evaluation; historical receipts stay valid.
LIVE_STANDARD_MINUTES_MARKETS = frozenset()
# Audited explicit provider label, not a global Jr/suffix-removal rule. The
# official NBA player and Clippers roster pages resolve the same numeric ID.
PLAYER_ALIASES = {"derrickjones": {"player_id": "1627884", "player": "Derrick Jones Jr.",
    "team": "LAC", "observed_at": "2026-12-14T00:16:31+00:00", "sources": [
        "https://www.nba.com/player/1627884/derrick-jones-jr",
        "https://www.nba.com/clippers/player/1627884/derrick-jones-jr"]}}


# Verified full player profiles. Apply these provider spellings prospectively.
PLAYER_ALIASES.update({
    # The Wizards identify Carlton "Bub" Carrington. Only the Odds API
    # spelling, same Washington identity and verified pre-tip inputs qualify.
    "carltoncarrington": {"player_id": "1642267", "player": "Bub Carrington", "team": "WAS",
        "observed_at": "2027-01-01T17:43:43+00:00", "sources": [
            "https://www.nba.com/player/1642267/bub-carrington",
            "https://www.nba.com/wizards/news/wizards-complete-trade-with-trail-blazers"]},
    # Odds API uses a suffix for this player; saved same-fixture PrizePicks
    # partner receipt and official Detroit/NBA IDs corroborate the identity.
    "paulreedjr": {"player_id": "1630194", "player": "Paul Reed", "team": "DET",
        "observed_at": "2026-12-23T21:52:36+00:00", "sources": [
            "https://www.nba.com/player/1630194/paul-reed",
            "https://www.nba.com/pistons/player/1630194/paul_reed"]},
    "ronholland": {"player_id": "1641842", "player": "Ronald Holland II", "team": "DET",
        "observed_at": "2026-12-16T23:36:28+00:00", "sources": [
            "https://www.nba.com/player/1641842/ron-holland",
            "https://www.nba.com/pistons/player/1641842/ronald-holland-ii"]},
    "christianandersonjr": {"player_id": "1643515", "player": "Christian Anderson", "team": "CHA", "observed_at": "2026-12-16T19:07:02.865000+00:00", "sources": ["https://www.nba.com/player/1643515", "https://www.nba.com/hornets/news/hornets-select-christian-anderson-jr-18th-overall-in-2026-nba-draft"]},
    "robertwilliams": {"player_id": "1629057", "player": "Robert Williams III", "team": "POR",
        "observed_at": "2026-12-15T23:21:38+00:00", "sources": [
            "https://www.nba.com/player/1629057",
            "https://www.nba.com/blazers/news/portland-trail-blazers-sign-robert-williams-iii-to-multi-year-contract-extension"]},
    "herbjones": {"player_id": "1630529", "player": "Herbert Jones", "team": "NOP",
        "observed_at": "2026-12-15T02:29:00+00:00", "sources": [
            "https://www.nba.com/player/1630529",
            "https://www.nba.com/player/1630529/herbert_jones"]},
    "bobbyportis": {"player_id": "1626171", "player": "Bobby Portis Jr.", "team": "MIA",
        "observed_at": "2026-12-15T02:29:00+00:00", "sources": [
            "https://www.nba.com/player/1626171",
            "https://www.nba.com/player/1626171/bobby-portis"]},
})


def when(value):
    if not isinstance(value, str):
        return None
    try:
        stamp = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        return stamp.replace(tzinfo=UTC) if stamp.tzinfo is None and len(value) == 10 else (
            stamp.astimezone(UTC) if stamp.tzinfo else None)
    except ValueError:
        return None


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def name(value):
    # Punctuation/case/accents only: never remove Jr/Sr, infer nicknames or fuzzy-match.
    return "".join(c for c in unicodedata.normalize("NFKD", str(value or "")).casefold() if c.isalnum())


def team(value):
    return "losangelesclippers" if name(value) == "laclippers" else name(value)


def pair(value):
    parts = str(value or "").split(" @ ")
    return tuple(map(team, parts)) if len(parts) == 2 else None


def availability(injuries, prediction, tip, captured):
    issued = when(injuries.get("report_issued_at"))
    if (injuries.get("status") != "OFFICIAL_NBA_REPORT_VERIFIED"
            or injuries.get("injury_data_verified") is not True or not issued
            or not isinstance(injuries.get("players"), list)
            or not issued <= captured < tip or captured-issued > dt.timedelta(hours=8)
            or not re.fullmatch(r"https://ak-static\.cms\.nba\.com/referee/injury/Injury-Report_[A-Za-z0-9_.-]+\.pdf",
                                str(injuries.get("source_pdf", "")))):
        return {"status": "unavailable", "observed_at": None}
    day = tip.astimezone(ZoneInfo("America/New_York")).date().isoformat()
    states = {str(p.get("status", "")).upper() for p in injuries.get("players", [])
              if isinstance(p, dict) and str(p.get("player_id")) == str(prediction["player_id"])
              and p.get("team") == prediction["team"] and p.get("game_date") == day}
    status = "OUT" if "OUT" in states else next(iter(states)) if len(states) == 1 else (
        "conflicting" if states else "not_listed")
    return {"status": status, "observed_at": issued.isoformat(), "source": injuries["source_pdf"]}


def probability(prediction, reference, line, captured):
    """Strict sides and explicit push mass on nonnegative integer stat outcomes."""
    # The model producer owns the canonical content/hash validator. Until that
    # producer is installed, projections remain available and chance fails closed.
    try:
        from iphone_bot.projection_uncertainty import valid_reference,reference_applies,CONDITIONAL_METHOD
    except ImportError:
        return None
    if not valid_reference(reference, captured.isoformat()) or not reference_applies(reference,prediction.get("projection")):
        return None
    n = reference.get("sample_size")
    residuals = reference.get("sorted_residuals")
    dates = [when(reference.get(k)) for k in (
        "calibration_train_before", "calibration_from", "calibration_through", "training_cutoff")]
    if (reference.get("reference_id") != prediction.get("error_reference_id")
            or not prediction.get("error_reference_id")
            or not re.fullmatch(r"[a-f0-9]{64}", str(prediction.get("model_reference", "")))
            or reference.get("model_reference") != prediction["model_reference"]
            or reference.get("stat") != prediction["stat"] or reference.get("method") not in (METHOD,CONDITIONAL_METHOD)
            or reference.get("calibrated") is not False
            or reference.get("support") != "nonnegative_integer"
            or reference.get("rounding") != "nearest_integer_half_up"
            or type(n) is not int or n < 1000 or not isinstance(residuals, list) or len(residuals) != n
            or not all(finite(v) for v in residuals) or residuals != sorted(residuals)
            or not all(dates) or not dates[0] <= dates[1] <= dates[2] <= dates[3] <= captured):
        return None
    outcomes = [max(0, math.floor(prediction["projection"]+r+0.5)) for r in residuals]
    counts = {"more": sum(v > line for v in outcomes), "less": sum(v < line for v in outcomes),
              "push": sum(v == line for v in outcomes)}
    result = {"method": reference["method"], "calibrated": False, "reference_id": reference["reference_id"],
            "model_reference": reference["model_reference"], "sample_size": n,
            "support": reference["support"], "rounding": reference["rounding"],
            "reference_sha256": hashlib.sha256(json.dumps(reference, sort_keys=True,
                separators=(",", ":"), allow_nan=False).encode()).hexdigest(),
            "reference_generated_at": reference["generated_at"],
            "training_cutoff": reference["training_cutoff"],
            "calibration_train_before": reference["calibration_train_before"],
            "calibration_from": reference["calibration_from"],
            "calibration_through": reference["calibration_through"],
            "counts": counts, **{k: v/n for k, v in counts.items()}}
    if "conditioning" in reference:
        result["conditioning"] = reference["conditioning"]
    return result


def candidates(reports):
    result = []
    for report in reports:
        if not isinstance(report, dict):
            continue
        if report.get("status") not in ("PREGAME_PROJECTIONS_NO_LINES", "IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE"):
            continue
        refs = report.get("error_references", {})
        rows = [p for key in ("predictions", "prediction_versions", "recent_prediction_versions")
                for p in (report.get(key) if isinstance(report.get(key), list) else [])]
        for p in rows:
            if not isinstance(p, dict):
                continue
            # Only the current report's generated_at is an original prediction capture.
            # An archive's publication date must never renew its old predictions.
            stamp = p.get("captured_at") or (report.get("generated_at")
                if report["status"] == "PREGAME_PROJECTIONS_NO_LINES" else None)
            key = p.get("error_reference_id")
            result.append((p, when(stamp), refs.get(key) if isinstance(refs, dict) and isinstance(key, str) else None))
    return result


def reviewed_input(quote):
    """An identity reviewed after capture needs the exact original quote and prequote input.

    The checked-in extract comes from docs/ai_projection_fallback.json (excluding
    model_context) and docs/injury_context.json at the recorded collector revision.
    No rolling feed, newly trained projection or later report can stand in for it.
    """
    from iphone_bot.nba_standard_quote_archive import digest
    source = digest({k:v for k,v in quote.items() if k != "model_attachment"})
    try:
        data = json.loads((ROOT/"docs/nba/reviewed_prequote_forecasts.json").read_text())
        rows = [r for r in data["forecasts"]
                if r["source_sha256"] == source == digest(r["quote"])]
        if len(rows) != 1:
            return None
        row = rows[0]
        reference = {"source_commit":row.get("source_commit",data["source_commit"]),
                     "quote_commit":row.get("quote_commit",data["quote_commit"]),
                     "source_sha256":source}
        clearance = row.get("availability",data["availability"])
        prediction = row["prediction"]
    except (OSError, KeyError, ValueError, TypeError):
        return None
    return prediction, clearance, reference


def reviewed_match(quote):
    x = quote.get("model_attachment") or {}
    if not x.get("prequote_review") or x.get("probability") is not None:
        return False
    evidence = reviewed_input(quote)
    if not evidence:
        return False
    p, availability_at_capture, reference = evidence
    return (x["prequote_review"] == reference and x.get("availability") == availability_at_capture
            and x.get("identity_method") == "EXPLICIT_OFFICIAL_PLAYER_ALIAS"
            and x.get("forecast_captured_at") == p["captured_at"]
            and x.get("forecast_player") == p["player"] and x.get("forecast_start") == p["start"]
            and x.get("forecast_game") == p["game"]
            and all(x.get(k) == p[k] for k in ("stat","player_id","team","projection","model_reference","error_reference_id")))


def forecast_index(reports):
    """Keep every version and its original error reference, indexed once per board."""
    index = {}
    for row in candidates(reports):
        prediction = row[0]
        key = (name(prediction.get("player")), str(prediction.get("stat")))
        index.setdefault(key, []).append(row)
    return index


def verified_alias(quote, label):
    # Require the partner ID as well as the official name, team and fixture.
    if label == "christianandersonjr" and (quote.get("source") != PARTNER
            or quote.get("provider_player_id") != "363581" or quote.get("provider_team") != "CHA"):
        return None
    if label in {"paulreedjr", "carltoncarrington"} and quote.get("source") != "the_odds_api":
        return None
    return PLAYER_ALIASES.get(label)


def player_key(quote):
    label = name(quote["player"])
    alias = verified_alias(quote, label)
    if alias and quote.get("provider_team", alias["team"]) == alias["team"]:
        return name(alias["player"])
    return label


def attachment(quote, schedule, reports, injuries, now, diagnostic=None, index=None):
    def withheld(reason):
        if diagnostic is not None:diagnostic["reason"]=reason
        return None
    tip, seen, captured = (when(quote.get(k)) for k in ("event_start", "observed_at", "captured_at"))
    if (quote.get("league") != "NBA" or not valid_provider(quote)
            or quote.get("bookmaker") != "prizepicks" or quote.get("is_standard") is not True
            or quote.get("market_key") not in MARKETS or not finite(quote.get("line"))
            or not 0 <= quote["line"] < 200 or not name(quote.get("player"))
            or not all((tip, seen, captured)) or not seen <= captured <= now or captured >= tip
            or captured-seen > dt.timedelta(minutes=30) or schedule.get("coverage_complete") is not True):
        return withheld("INVALID_QUOTE_OR_SCHEDULE")
    fixtures = [g for g in (schedule.get("games") if isinstance(schedule.get("games"), list) else []) if isinstance(g, dict)
        and str(g.get("id")) == str(quote.get("canonical_game_id"))
        and (start := when(g.get("start"))) and tip <= start <= tip+dt.timedelta(minutes=15)
        and (team(g.get("away")), team(g.get("home"))) == pair(quote.get("matchup"))]
    if len(fixtures) != 1:
        return withheld("QUOTE_FIXTURE_IDENTITY_UNVERIFIED")
    game = fixtures[0]
    teams = [game.get("away_abbreviation"), game.get("home_abbreviation")]
    if not all(isinstance(t, str) and re.fullmatch(r"[A-Z]{2,3}", t) for t in teams) or len(set(teams)) != 2:
        return withheld("FIXTURE_TEAM_IDENTITY_INVALID")
    if (quote["source"] == PARTNER and (tip != when(game["start"])
            or {quote["provider_team"], quote["provider_opponent"]} != set(teams))):
        return withheld("QUOTE_FIXTURE_IDENTITY_UNVERIFIED")
    valid = []
    exact_names=exact_fixtures=prequote=0
    departed=0
    label = name(quote.get("player"))
    alias = verified_alias(quote, label)
    review = None
    if alias and label != "derrickjones" and when(alias["observed_at"]) > captured:
        review = reviewed_input(quote) if when(alias["observed_at"]) <= now < tip else None
        if review:
            reports = [*reports, {"status": "PREGAME_PROJECTIONS_NO_LINES", "predictions": [review[0]]}]
        else:
            alias = None
    if index is None or review:
        rows = candidates(reports)
    else:
        labels = {label, name(alias["player"])} if alias else {label}
        rows = (row for key in labels for row in index.get((key, MARKETS[quote["market_key"]]), ()))
    for p, stamp, ref in rows:
        prior = when(p.get("latest_prior_game"))
        exact_name = name(p.get("player")) == name(quote["player"])
        alias_name = (alias and str(p.get("player_id")) == alias["player_id"]
            and p.get("team") == alias["team"] and name(p.get("player")) == name(alias["player"])
            and when(alias["observed_at"]) <= now)
        # Count the actual rejection stages, only for the exact named market.
        if (exact_name or alias_name) and p.get("stat")==MARKETS[quote["market_key"]]:
            exact_names+=1
            if (when(p.get("start"))==when(game["start"]) and pair(p.get("game"))==pair(quote["matchup"])
                    and p.get("team") in teams):
                exact_fixtures+=1
                if stamp and stamp<=captured<tip and captured-stamp<=dt.timedelta(hours=12):
                    prequote+=1
        if (p.get("is_pregame_prediction") is not True or not stamp or not stamp <= captured < tip
                or any(p.get(key) is not None for key in ("line", "direction", "calibrated_probability"))
                or captured-stamp > dt.timedelta(hours=12) or when(p.get("start")) != when(game["start"])
                or pair(p.get("game")) != pair(quote["matchup"]) or p.get("team") not in teams
                or (quote["source"] == PARTNER and p.get("team") != quote["provider_team"])
                or not (exact_name or alias_name) or p.get("stat") != MARKETS[quote["market_key"]]
                or not re.fullmatch(r"\d+", str(p.get("player_id", "")))
                or not finite(p.get("projection")) or not 0 <= p["projection"] < 200
                or type(p.get("source_recent_games")) is not int or p["source_recent_games"] < 5
                or not prior or prior.date() >= stamp.date()):
            continue
        if departed_before(p["player_id"], p["team"], p["start"], reports, now):
            departed+=1
            continue
        valid.append((p, stamp, ref))
    if diagnostic is not None:
        diagnostic.update(exact_name_stat_candidates=exact_names,exact_fixture_candidates=exact_fixtures,
                          prequote_candidates=prequote,verified_departure_exclusions=departed,
                          eligible_candidates=len(valid))
    if not valid:
        return withheld("NO_EXACT_PLAYER_STAT_FORECAST" if not exact_names else
                        "FORECAST_FIXTURE_OR_TEAM_MISMATCH" if not exact_fixtures else
                        "NO_ELIGIBLE_PREQUOTE_FORECAST" if not prequote else
                        "VERIFIED_ROSTER_DEPARTURE" if departed else "FORECAST_EVIDENCE_INCOMPLETE")
    if len({(str(p["player_id"]), p["team"]) for p, _, _ in valid}) != 1:
        return withheld("AMBIGUOUS_PLAYER_IDENTITY")
    latest = max(stamp for _, stamp, _ in valid)
    latest_rows = [(p, stamp, ref) for p, stamp, ref in valid if stamp == latest]
    if len({(p["projection"], p.get("model_reference"), p.get("error_reference_id")) for p, _, _ in latest_rows}) != 1:
        return withheld("CONFLICTING_FROZEN_FORECAST_VERSIONS")
    p, stamp, ref = latest_rows[0]
    rollout = None
    if not review and now < tip and p["stat"] in LIVE_STANDARD_MINUTES_MARKETS:
        # Only choose a value actually published with this original no-line
        # forecast; a quote capture or a later re-run cannot create one.
        cutoff = min(stamp, tip).astimezone(ZoneInfo("America/New_York")).date().isoformat()
        alternates = [nba_standard_minutes.selected_candidate(row, cutoff) for row, _, _ in latest_rows]
        alternates = [a for a in alternates if a is not None]
        if alternates and any(a != alternates[0] for a in alternates[1:]):
            return withheld("CONFLICTING_STANDARD_MINUTES_VERSIONS")
        if alternates:
            rollout = {**alternates[0], "previous_projection": p["projection"]}
            p = {**p, "projection": rollout["projection"],
                 "model_reference": nba_standard_minutes.REFERENCE, "error_reference_id": None}
            ref = None  # The earlier model's calibration must never transfer.
    injury = availability(injuries, p, tip, captured)
    if review:
        if any(p.get(k) != v for k,v in review[0].items()):
            return withheld("PREQUOTE_REVIEW_MISMATCH")
        if availability(collection_context(injuries, {}, now), p, tip, now)["status"] not in ("not_listed", "PROBABLE", "AVAILABLE"):
            return withheld("CURRENT_AVAILABILITY_UNVERIFIED")
        injury = review[1]
    if injury["status"] == "OUT":
        return withheld("VERIFIED_PLAYER_OUT")
    # Existing source rows can gain an honest archived comparison. Probability
    # evidence is frozen only while pregame; never create retrospective picks.
    uses_alias = name(p["player"]) != name(quote["player"])
    chance = probability(p, ref, quote["line"], stamp) if (now < tip
        and (not uses_alias or when(alias["observed_at"]) <= captured)
        and injury["status"] in ("not_listed", "PROBABLE", "AVAILABLE")) else None
    return {"schema": "NBA_EXACT_LINE_MODEL_COMPARISON_V1", "calibrated": False,
        "research_only": True, "eligible_for_top_picks": False,
        "kind": "FROZEN_PRETIP_COMPARISON" if now < tip else "ARCHIVED_PRETIP_COMPARISON",
        "attached_at": now.isoformat(), "forecast_captured_at": stamp.isoformat(),
        "quote_captured_at": quote["captured_at"], "quote_observed_at": quote["observed_at"],
        "event_id": quote["event_id"], "canonical_game_id": str(quote["canonical_game_id"]),
        "event_start": quote["event_start"], "forecast_start": p["start"],
        "matchup": quote["matchup"], "forecast_game": p["game"], "player": quote["player"],
        "forecast_player": p["player"], "player_id": str(p["player_id"]), "team": p["team"],
        "away_team": teams[0], "home_team": teams[1], "market_key": quote["market_key"],
        "stat": p["stat"], "line": quote["line"], "projection": p["projection"],
        "model_reference": p.get("model_reference"), "error_reference_id": p.get("error_reference_id"),
        "identity_method": "EXPLICIT_OFFICIAL_PLAYER_ALIAS" if uses_alias else "UNIQUE_EXACT_FULL_NAME_TEAM_FIXTURE_STAT",
        "identity_alias": alias if uses_alias else None, "availability": injury,
        **({"prequote_review":review[2]} if review else {}),
        **({"standard_model_receipt":rollout} if rollout else {}),
        "probability": chance}


def attach_rows(rows, schedule, reports, injuries, now, index=None):
    output = []
    if index is None:
        index = forecast_index(reports)
    for quote in rows:
        row = dict(quote)
        # A frozen original comparison is never replaced by a newer forecast.
        if not row.get("model_attachment"):
            try:
                evidence = attachment(row, schedule, reports,
                    injuries if isinstance(injuries, dict) else {}, now, index=index)
            except (TypeError, ValueError, KeyError, IndexError, AttributeError, OverflowError):
                # Optional local-model metadata must never discard a valid,
                # already-paid source quote or affect its receipt/budget state.
                evidence = None
            if evidence:
                row["model_attachment"] = evidence
        output.append(row)
    return output


def collection_context(published, candidate, now):
    from iphone_bot.official_report_sync import verified
    usable = []
    for report in (published, candidate):
        try:
            issued = verified(report)
            if issued and dt.timedelta() <= now-issued <= dt.timedelta(minutes=90):
                usable.append((issued, report))
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
    return max(usable,key=lambda x:x[0])[1] if usable else {}


def published_injuries(now, root=ROOT):
    try:
        published = json.loads((root/"docs/injury_context.json").read_text())
    except (OSError, ValueError):
        published = {}
    candidate = {}
    if os.environ.get("NBA_PRECOLLECTION_REPORT"):
        try:
            candidate = json.loads(Path(os.environ["NBA_PRECOLLECTION_REPORT"]).read_text())
        except (OSError, ValueError):
            pass
    return collection_context(published, candidate, now)


def attach_published_models(rows, schedule, now, root=ROOT, *, injuries=None):
    def read(filename):
        try:
            value = json.loads((root/"docs"/filename).read_text())
            return value if isinstance(value, dict) else {}
        except (OSError, ValueError):
            return {}
    return attach_rows(rows, schedule, [read("ai_projection_fallback.json"),
        read("ai_no_line_pregame_archive.json"), read("verified_nba_roster_departures.json")],
        published_injuries(now, root) if injuries is None else injuries, now)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--attach-existing", action="store_true", required=True,
                        help="Only enrich existing source rows; do not collect or change source times")
    args = parser.parse_args()
    path = ROOT/"docs/nba_odds_github_board.json"
    board = json.loads(path.read_text())
    schedule = json.loads((ROOT/"docs/nba_schedule.json").read_text())
    board["quotes"] = attach_published_models(board["quotes"], schedule, dt.datetime.now(UTC))
    path.write_text(json.dumps(board, indent=2, ensure_ascii=False)+"\n")
    print(json.dumps({"quotes": len(board["quotes"]), "model_comparisons": sum(bool(q.get("model_attachment")) for q in board["quotes"])}))
