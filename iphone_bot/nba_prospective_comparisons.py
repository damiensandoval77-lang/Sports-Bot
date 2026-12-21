"""Freeze actual pretip card comparisons and audit them from existing final caches.

The collector and shared comparison publisher freeze the same original proof.
The audit writes a separate research report, never fetches odds/finals, changes
a forecast, or writes official pick grades.
"""
import argparse
import copy
import datetime as dt
import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path
from iphone_bot.nba_standard_quote_archive import PARTNER, valid_provider
from statistics import mean
from zoneinfo import ZoneInfo

from iphone_bot.official_game_id_index import merge_entries
from iphone_bot.paper_pick_pipeline import TEAM_ABBREVIATIONS, strict_player_name
from iphone_bot.verified_final_cache import verified_row
from iphone_bot import nba_standard_minutes
from iphone_bot.projection_uncertainty import CONDITIONAL_METHOD,valid_conditioning

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = Path("data/nba/research/exact_line_model_comparisons.json")
REPORT = Path("docs/nba_prospective_comparison_audit.json")
RECENT_REPORT = Path("docs/nba_research_recent_results.json")
SCHEMA = "NBA_PROSPECTIVE_EXACT_LINE_COMPARISONS_V1"
METHOD = "CHRONOLOGICAL_VALIDATION_EMPIRICAL_RESIDUALS_UNCALIBRATED"
MARKETS = {"player_points": "PTS", "player_rebounds": "REB", "player_assists": "AST",
           "player_points_rebounds_assists": "PRA"}
UTC = dt.timezone.utc
ET = ZoneInfo("America/New_York")


def moment(value, date_allowed=False):
    if not isinstance(value, str):
        return None
    try:
        value_dt = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        if value_dt.tzinfo is None:
            return value_dt.replace(tzinfo=UTC) if date_allowed and len(value) == 10 else None
        return value_dt.astimezone(UTC)
    except ValueError:
        return None


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def lean(line, projection):
    if abs(projection-line) <= .25+1e-9:
        return "PASS"
    return "MORE" if projection > line else "LESS"


def probability_valid(evidence):
    probability = evidence.get("probability")
    if probability is None:
        return True
    if not isinstance(probability, dict):
        return False
    n = probability.get("sample_size")
    counts = probability.get("counts")
    forecast = moment(evidence.get("forecast_captured_at"))
    dates = [moment(probability.get(key), True) for key in (
        "calibration_train_before", "calibration_from", "calibration_through", "training_cutoff")]
    generated = moment(probability.get("reference_generated_at"))
    method = probability.get("method")
    if ((method == METHOD and "conditioning" in probability)
            or (method == CONDITIONAL_METHOD and not valid_conditioning(
                probability.get("conditioning"),n,evidence.get("projection")))):
        return False
    if (method not in (METHOD,CONDITIONAL_METHOD) or probability.get("calibrated") is not False
            or probability.get("support") != "nonnegative_integer"
            or probability.get("rounding") != "nearest_integer_half_up"
            or type(n) is not int or n < 1000 or not isinstance(counts, dict)
            or not all(dates) or not generated or not forecast
            or not dates[0] <= dates[1] <= dates[2] <= dates[3] <= forecast
            or generated > forecast
            or not re.fullmatch(r"[a-f0-9]{64}", str(probability.get("reference_sha256", "")))
            or not re.fullmatch(r"[a-f0-9]{64}", str(probability.get("model_reference", "")))
            or probability.get("model_reference") != evidence.get("model_reference")
            or not probability.get("reference_id")
            or probability.get("reference_id") != evidence.get("error_reference_id")):
        return False
    for side in ("more", "less", "push"):
        if (type(counts.get(side)) is not int or not 0 <= counts[side] <= n
                or not finite(probability.get(side)) or not 0 <= probability[side] <= 1
                or abs(probability[side]-counts[side]/n) > 1e-10):
            return False
    return sum(counts[side] for side in ("more", "less", "push")) == n


def valid_comparison(quote, frozen_at):
    """Validate the original producer proof; first durable save must be pretip."""
    if not isinstance(quote, dict):
        return False
    x = quote.get("model_attachment")
    if not isinstance(x, dict):
        return False
    tip, seen, captured = (moment(quote.get(k)) for k in ("event_start", "observed_at", "captured_at"))
    attached, forecast, forecast_start = (moment(x.get(k)) for k in (
        "attached_at", "forecast_captured_at", "forecast_start"))
    if (x.get("schema") != "NBA_EXACT_LINE_MODEL_COMPARISON_V1"
            or x.get("kind") != "FROZEN_PRETIP_COMPARISON"
            or x.get("calibrated") is not False or x.get("research_only") is not True
            or x.get("eligible_for_top_picks") is not False
            or quote.get("league") != "NBA" or not valid_provider(quote)
            or quote.get("bookmaker") != "prizepicks" or quote.get("is_standard") is not True
            or quote.get("market_key") not in MARKETS
            or not re.fullmatch(r"(?:401\d{6}|002\d{7})", str(quote.get("canonical_game_id", "")))
            or not re.fullmatch(r"\d+", str(x.get("player_id", "")))
            or not finite(quote.get("line")) or not 0 <= quote["line"] < 200
            or not finite(x.get("projection")) or not 0 <= x["projection"] < 200
            or not all((tip, seen, captured, attached, forecast, forecast_start))
            or not seen <= captured <= attached <= frozen_at < tip
            or not forecast <= captured or captured-forecast > dt.timedelta(hours=12)
            or captured-seen > dt.timedelta(minutes=30)
            or not tip <= forecast_start <= tip+dt.timedelta(minutes=15)):
        return False
    if "standard_model_receipt" in x:
        receipt=x.get("standard_model_receipt")
        cutoff=forecast.astimezone(ZoneInfo("America/New_York")).date().isoformat()
        if (not nba_standard_minutes.selected_candidate({
                "stat":x.get("stat"), "nba_standard_candidate":receipt},cutoff)
                or receipt["projection"]!=x["projection"]
                or not finite(receipt.get("previous_projection"))
                or x.get("model_reference")!=nba_standard_minutes.REFERENCE
                or x.get("error_reference_id") is not None or x.get("probability") is not None):
            return False
    if any(x.get(k) != quote.get(k) for k in (
            "event_id", "canonical_game_id", "event_start", "matchup", "player", "market_key", "line")):
        return False
    if (x.get("stat") != MARKETS[quote["market_key"]]
            or moment(x.get("quote_observed_at")) != seen or moment(x.get("quote_captured_at")) != captured):
        return False
    pairs = [[TEAM_ABBREVIATIONS.get(part.strip()) for part in str(value).split(" @ ")]
             for value in (x.get("matchup"), x.get("forecast_game"))]
    if (pairs[0] != pairs[1] or len(pairs[0]) != 2 or None in pairs[0]
            or pairs[0][0] == pairs[0][1] or pairs[0] != [x.get("away_team"), x.get("home_team")]
            or x.get("team") not in pairs[0]
            or (quote.get("source") == PARTNER and (quote["provider_team"] != x.get("team")
                or quote["provider_opponent"] not in pairs[0] or forecast_start != tip))):
        return False
    if x.get("identity_method") == "UNIQUE_EXACT_FULL_NAME_TEAM_FIXTURE_STAT":
        if not strict_player_name(quote["player"]) or strict_player_name(quote["player"]) != strict_player_name(x.get("forecast_player")):
            return False
    elif x.get("identity_method") == "EXPLICIT_OFFICIAL_PLAYER_ALIAS":
        a = x.get("identity_alias") or {}
        if not isinstance(a, dict):
            return False
        observed = moment(a.get("observed_at"))
        from iphone_bot.nba_market_projection_join import verified_alias, reviewed_match
        label = strict_player_name(quote["player"])
        verified = verified_alias(quote, label)
        if (not verified or not observed or observed > attached
                or observed != moment(verified["observed_at"])
                or (observed > captured and (x.get("probability") is not None
                    or (label != "derrickjones" and not reviewed_match(quote))))
                or strict_player_name(x.get("forecast_player")) != strict_player_name(verified["player"])
                or any(a.get(k) != verified[k] for k in ("player_id", "team", "player", "sources"))
                or any(x.get(k) != verified[k] for k in ("player_id", "team"))):
            return False
    else:
        return False
    availability = x.get("availability") or {}
    if not isinstance(availability, dict):
        return False
    if availability.get("status") == "OUT":
        return False
    if x.get("probability") is not None:
        injury_time = moment(availability.get("observed_at"))
        if (availability.get("status") not in ("not_listed", "PROBABLE", "AVAILABLE")
                or not injury_time or not injury_time <= captured
                or captured-injury_time > dt.timedelta(hours=8)
                or not re.fullmatch(r"https://ak-static\.cms\.nba\.com/referee/injury/Injury-Report_[A-Za-z0-9_.-]+\.pdf",
                                    str(availability.get("source", "")))):
            return False
    return probability_valid(x)


def identity(quote):
    x = quote["model_attachment"]
    return digest([str(quote["canonical_game_id"]), moment(quote["event_start"]).isoformat(),
                   x["player_id"], x["team"], x["stat"], float(quote["line"])])


def validate_archive(archive):
    if not isinstance(archive, dict) or archive.get("schema") != SCHEMA or not isinstance(archive.get("records"), list):
        raise ValueError("Invalid prospective archive; refusing overwrite")
    records = {}
    for record in archive["records"]:
        if not isinstance(record, dict):
            raise ValueError("Malformed frozen comparison")
        stamp = moment(record.get("frozen_at"))
        quote = record.get("quote")
        if (not stamp or not valid_comparison(quote, stamp)
                or record.get("comparison_id") != identity(quote)
                or record.get("source_sha256") != digest(quote)
                or record.get("side") != lean(quote["line"], quote["model_attachment"]["projection"])):
            raise ValueError("Invalid or modified frozen comparison")
        if record["comparison_id"] in records:
            raise ValueError("Duplicate frozen comparison")
        records[record["comparison_id"]] = record
    return records


def freeze(rows, previous=None, now=None):
    now = now or dt.datetime.now(UTC)
    if previous is None:
        previous = {"schema": SCHEMA, "records": []}
    records = validate_archive(previous)
    pending = defaultdict(list)
    for quote in rows:
        if valid_comparison(quote, now):
            pending[identity(quote)].append(quote)
    for key, quotes in pending.items():
        if key in records or len({digest(q) for q in quotes}) != 1:
            continue
        quote = copy.deepcopy(quotes[0])
        records[key] = {"comparison_id": key, "frozen_at": now.isoformat(),
                        "source_sha256": digest(quote), "side": lean(quote["line"], quote["model_attachment"]["projection"]),
                        "quote": quote}
    if len(records) == len(previous["records"]):
        return previous
    return {"schema": SCHEMA, "records": sorted(records.values(), key=lambda r: (
        r["quote"]["event_start"], r["comparison_id"]))}


def read_json(path, default=None):
    if not path.exists() and default is not None:
        return copy.deepcopy(default)
    return json.loads(path.read_text())


def freeze_board(rows, now=None, root=ROOT):
    """Collector hook; caller stages this path atomically with its board."""
    path = root/ARCHIVE
    previous = read_json(path, {"schema": SCHEMA, "records": []})
    result = freeze(rows, previous, now)
    if not path.exists() or result != previous:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False)+"\n")
        temporary.replace(path)
    return path


def resolve_final(record, rows, game_ids, now, departure_evidence=None):
    quote = record["quote"]
    x = quote["model_attachment"]
    result = {"comparison_id": record["comparison_id"], "status": "PENDING_VERIFIED_FINAL"}
    if now <= moment(quote["event_start"]):
        return result
    day = moment(x["forecast_start"]).astimezone(ET).date().isoformat()
    opponent = x["home_team"] if x["team"] == x["away_team"] else x["away_team"]
    nba_ids = {g["game_id"] for g in merge_entries([], game_ids)
               if (g["date"], g["away"], g["home"]) == (day, x["away_team"], x["home_team"])}
    canonical = str(quote["canonical_game_id"])
    if canonical.startswith("002"):
        nba_ids.add(canonical)
    matches = []
    for row in rows:
        if not isinstance(row, dict) or (row.get("date"), row.get("team"), row.get("opponent")) != (day, x["team"], opponent):
            continue
        named = strict_player_name(row.get("player")) == strict_player_name(x["forecast_player"])
        by_id = row.get("source") == "NBA_CDN_FINAL" and str(row.get("nba_person_id", "")) == x["player_id"]
        if not named and not by_id:
            continue
        if row.get("source") == "NBA_CDN_FINAL" and named and row.get("nba_person_id") and str(row["nba_person_id"]) != x["player_id"]:
            return {**result, "status": "CONFLICTING_FINAL_EVIDENCE"}
        if not verified_row(row):
            continue
        source_game = str(row["source_game_id"])
        if row["source"] == "NBA_CDN_FINAL":
            if len(nba_ids) != 1 or source_game not in nba_ids:
                continue
        elif row["source"] == "ESPN_FINAL":
            # ESPN IDs are fixture IDs only, never NBA player IDs.
            if not named or not re.fullmatch(r"401\d{6}", canonical) or source_game != canonical:
                continue
        else:
            continue
        matches.append(row)
    if not matches:
        if departure_evidence:
            from iphone_bot.verified_pretip_trade import verified_roster_departure_rows
            # Adapt the immutable model's original forecast identity to the
            # established departure verifier. The actual quote/line remains
            # unchanged; this never manufactures a no-line archive record.
            forecast = dict(player_id=x["player_id"], player=x["forecast_player"], team=x["team"],
                            game=quote["matchup"], start=quote["event_start"],
                            captured_at=x["forecast_captured_at"], is_pregame_prediction=True, line=None)
            same_fixture = [r for r in rows if isinstance(r,dict) and r.get("date") == day
                            and (r.get("team"),r.get("opponent")) in ((x["team"],opponent),(opponent,x["team"]))]
            exact = [r for r in same_fixture
                     if ((r.get("source") == "NBA_CDN_FINAL" and len(nba_ids) == 1
                           and str(r.get("source_game_id")) in nba_ids)
                          or (r.get("source") == "ESPN_FINAL" and re.fullmatch(r"401\d{6}",canonical)
                              and str(r.get("source_game_id")) == canonical))]
            # Retain conflicting former-team person presence even when its
            # stat parse or provider game ID is unsuitable for grading. The
            # established absence verifier must not lose that contradiction.
            departures = verified_roster_departure_rows([forecast],same_fixture,departure_evidence,now=now)
            if len(departures) == 1:
                transfer = departures[0]
                proof = transfer["verified_nonparticipation_evidence"]
                if not any(r.get("source") == proof["final_source"]
                           and str(r.get("source_game_id")) == str(proof["source_game_id"])
                           and verified_row(r) for r in exact):
                    return result
                supporting = {digest(r):r for r in exact if verified_row(r)
                              and r["source"] == proof["final_source"]
                              and str(r["source_game_id"]) == str(proof["source_game_id"])}
                evidence = [{"source":r["source"],"source_game_id":str(r["source_game_id"]),
                             "source_row_sha256":key} for key,r in sorted(supporting.items())]
                return {**result,"status":"EXCLUDED_VERIFIED_TRANSFER","actual":None,
                        "grade_excluded":True,"reason":transfer["reason"],
                        "verified_nonparticipation_evidence":proof,
                        "transfer_evidence_sha256":digest(transfer),"final_evidence":evidence}
        return result
    signatures = {("DNP",) if r.get("dnp_final_verified") is True else
                  ("PLAYED", *(float(r[k]) for k in ("PTS", "REB", "AST", "PRA", "MIN"))) for r in matches}
    if len(signatures) != 1:
        return {**result, "status": "CONFLICTING_FINAL_EVIDENCE"}
    evidence = sorted(({"source": r["source"], "source_game_id": str(r["source_game_id"]),
                        "source_row_sha256": digest(r)} for r in matches), key=lambda r: (r["source"], r["source_row_sha256"]))
    if matches[0].get("dnp_final_verified") is True:
        return {**result, "status": "VOID_VERIFIED_DNP", "actual": None,
                "reason": matches[0]["dnp_reason"], "final_evidence": evidence}
    actual = float(matches[0][x["stat"]])
    outcome = "more" if actual > quote["line"] else "less" if actual < quote["line"] else "push"
    side = record["side"]
    graded = {**result, "status": "GRADED_RESEARCH", "actual": actual,
              "projection_error": x["projection"]-actual, "absolute_error": abs(x["projection"]-actual),
              "outcome": outcome, "side": side,
              "direction_result": "PASS" if side == "PASS" else "PUSH" if outcome == "push" else
                  "HIT" if side.lower() == outcome else "MISS", "final_evidence": evidence}
    p = x.get("probability")
    if p is not None:
        graded["brier_more"] = (p["more"]-int(outcome == "more"))**2
        # Explicit compensated summation is stable across Python 3.11/3.12;
        # built-in sum changed its float accumulation algorithm in 3.12.
        graded["brier_multiclass"] = math.fsum((p[k]-int(outcome == k))**2 for k in ("more", "less", "push"))
        if side != "PASS":
            graded.update(selected_probability=p[side.lower()], selected_won=int(side.lower() == outcome),
                          selected_brier=(p[side.lower()]-int(side.lower() == outcome))**2)
    return graded


def summarize(outcomes):
    played = [r for r in outcomes if r["status"] == "GRADED_RESEARCH"]
    probability = [r for r in played if "brier_more" in r]
    selected = [r for r in probability if "selected_brier" in r]
    directions = Counter(r["direction_result"] for r in played)
    directional_sample = directions["HIT"]+directions["MISS"]
    avg = lambda rows, field: round(mean(r[field] for r in rows), 7) if rows else None
    statuses = Counter(r["status"] for r in outcomes)
    return {"records": len(outcomes), "statuses": dict(sorted(statuses.items())),
            "verified_transfer_exclusions":statuses["EXCLUDED_VERIFIED_TRANSFER"],
            "verified_dnp_voids":statuses["VOID_VERIFIED_DNP"],
            "projection_samples": len(played), "mae": avg(played, "absolute_error"),
            "mean_error": avg(played, "projection_error"), "probability_samples": len(probability),
            "brier_more": avg(probability, "brier_more"), "brier_multiclass": avg(probability, "brier_multiclass"),
            "selected_side_samples": len(selected), "selected_side_brier": avg(selected, "selected_brier"),
            "mean_selected_probability": avg(selected, "selected_probability"),
            "selected_win_rate_including_push_as_nonwin": avg(selected, "selected_won"),
            "direction_results": dict(sorted(directions.items())),
            "directional_sample_excluding_push": directional_sample,
            "directional_hit_rate_excluding_push": round(directions["HIT"]/directional_sample, 7) if directional_sample else None}


def audit(archive, final_rows, game_ids, now=None, previous=None, departure_evidence=None):
    now = now or dt.datetime.now(UTC)
    records = validate_archive(archive)
    outcomes = [resolve_final(r, final_rows, game_ids, now, departure_evidence) for r in archive["records"]]
    by_stat, by_model = defaultdict(list), defaultdict(list)
    decisions_by_day_stat = Counter()
    decision_names = {"HIT": "win", "MISS": "loss"}
    for result in outcomes:
        quote = records[result["comparison_id"]]["quote"]
        x = quote["model_attachment"]
        decision = decision_names.get(result.get("direction_result"))
        if result["status"] == "GRADED_RESEARCH" and decision:
            day = moment(x["forecast_start"]).astimezone(ET).date().isoformat()
            decisions_by_day_stat[(day, x["stat"], decision)] += 1
        by_stat[x["stat"]].append(result)
        by_model[x.get("model_reference") or "unversioned_projection_only"].append(result)
    result = {"schema": "NBA_PROSPECTIVE_EXACT_LINE_AUDIT_V1", "research_only": True,
              "calibrated": False, "archive_sha256": digest(archive),
              "sampling_policy": "One first-durable-pretip comparison per game/player/team/stat/line; repeated captures never replace it",
              "probability_policy": "More/Less/Push probabilities are not conditioned on a non-push outcome; evaluation population is verified appearances. Selected-side Brier counts push as a nonwin; verified DNP is void and verified former-team transfers are separately excluded",
              "multiclass_brier_summation":"MATH_FSUM_V1",
              "limitations": ["Descriptive prospective evidence, not proof of calibrated accuracy or a wagering edge",
                              "Different lines and stats from the same game are correlated, not independent samples",
                              "No historical backfill, model refitting, official pick grades, or Top5 promotion"],
              "distinct_games": len({r["quote"]["canonical_game_id"] for r in records.values()}),
              "recent_decision_rows": [{"day": day, "stat": stat, "result": decision, "count": count}
                                       for (day, stat, decision), count in sorted(decisions_by_day_stat.items())],
              "summary": summarize(outcomes), "by_stat": {k: summarize(v) for k, v in sorted(by_stat.items())},
              "by_model_reference": {k: summarize(v) for k, v in sorted(by_model.items())}, "outcomes": outcomes}
    if previous and {k: v for k, v in previous.items() if k != "generated_at"} == result:
        return previous
    return {**result, "generated_at": now.isoformat()}


def recent_results_report(audit_report, previous=None):
    """Keep the small public research feed stable when decision counts do not change."""
    if (audit_report.get("schema") != "NBA_PROSPECTIVE_EXACT_LINE_AUDIT_V1"
            or audit_report.get("research_only") is not True
            or not moment(audit_report.get("generated_at"))):
        raise ValueError("Verified research audit required")
    result = {"schema": "NBA_PROSPECTIVE_RESEARCH_DAY_STAT_V1", "research_only": True,
              "rows": audit_report["recent_decision_rows"]}
    if (previous and moment(previous.get("generated_at"))
            and {k: v for k, v in previous.items() if k != "generated_at"} == result):
        return previous
    return {**result, "generated_at": audit_report["generated_at"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", action="store_true", required=True)
    args = parser.parse_args()
    archive = read_json(ROOT/ARCHIVE)
    cache = read_json(ROOT/"docs/verified_final_player_cache.json")
    index = read_json(ROOT/"docs/official_nba_game_ids.json")
    if cache.get("version") != 1 or index.get("version") != 1:
        raise ValueError("Verified cache/index version unavailable")
    path = ROOT/REPORT
    result = audit(archive, cache["rows"], index["games"], previous=read_json(path, {}),
                   departure_evidence=read_json(ROOT/"docs/verified_nba_roster_departures.json", {}))
    recent_path = ROOT/RECENT_REPORT
    recent = recent_results_report(result, previous=read_json(recent_path, {}))
    path.write_text(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False)+"\n")
    recent_path.write_text(json.dumps(recent, indent=2, ensure_ascii=False, allow_nan=False)+"\n")
    print(json.dumps(result["summary"], sort_keys=True))


if __name__ == "__main__":
    main()
