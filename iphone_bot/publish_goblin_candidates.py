"""Offline Goblin candidates and separate immutable pregame/settlement evidence.

Reads already captured provider responses and existing local model/final inputs.
Never fetches, places wagers, changes a standard trial, or backdates a forecast.
"""
import argparse
import copy
import datetime as dt
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from zoneinfo import ZoneInfo

from iphone_bot import goblin_ledger_storage
from iphone_bot import nba_market_projection_join as model
from iphone_bot import prizepicks_goblin_scope as scope
from iphone_bot.nba_prospective_comparisons import resolve_final, probability_valid, moment, ET
from iphone_bot.nba_standard_quote_archive import digest, valid_quote as standard_valid
from iphone_bot.verified_roster_departures import departed_before

ROOT = Path(__file__).resolve().parents[1]
REPORT = Path("docs/goblin_candidates.json")
BROWSER_REPORT = Path("docs/goblin_browser.json")
BROWSER_SCHEMA = "DAMES_GOBLIN_BROWSER_VIEW_V1"
LEDGER = Path("data/goblin/frozen_evidence.json")
SCHEMA = "DAME_GOBLIN_CANDIDATES_V1"
LEDGER_SCHEMA = "DAME_GOBLIN_FROZEN_EVIDENCE_V1"
FRESHNESS = dt.timedelta(minutes=30)
AVAILABILITY_FRESHNESS = dt.timedelta(minutes=90)
CLEAR = {"not_listed", "PROBABLE", "AVAILABLE"}


def empty_ledger():
    return dict(schema=LEDGER_SCHEMA, observations=[], predictions=[], display_versions=[], settlements=[], outcome_history=[])


def record_digest(record):
    return digest({k: v for k, v in record.items() if k != "sha256"})


def display_version_id(offer_id, evidence):
    return digest([offer_id, evidence.get("model_reference"), evidence.get("forecast_captured_at")])


def forecast_signature(evidence):
    # Availability is checked anew on every display. All forecast evidence,
    # including the original clock and probability reference, stays immutable.
    return digest({k: v for k, v in evidence.items() if k != "availability"})


def valid_forecast_receipt(row, observations):
    if not isinstance(row, dict):
        return False
    c, x = row.get("candidate"), row.get("model_evidence")
    saved = model.when(row.get("frozen_at"))
    original = observations.get(row.get("observation_id"))
    if not isinstance(c, dict) or not isinstance(x, dict) or not original or not saved:
        return False
    forecast = model.when(x.get("forecast_captured_at"))
    chance = c.get("probability")
    return (scope.valid_quote(original["quote"], saved) and row.get("sha256") == record_digest(row)
        and c.get("id") == original["quote"]["id"] and c.get("status") == "eligible"
        and probability_valid(x) and isinstance(x.get("probability"), dict) and isinstance(chance, dict)
        and chance.get("value") == x["probability"].get(c.get("side", "").lower())
        and c.get("line") == original["quote"]["line"] and c.get("side") == original["quote"]["side"]
        and all(c.get(k) == x.get(k) for k in ("player_id", "projection", "model_reference"))
        and c.get("forecast_captured_at") == x.get("forecast_captured_at")
        and forecast is not None and forecast <= model.when(original["quote"]["captured_at"]))


def validate_ledger(ledger):
    if not isinstance(ledger, dict) or ledger.get("schema") != LEDGER_SCHEMA:
        raise ValueError("Invalid Goblin ledger; refusing to replace frozen evidence")
    for field in ("observations", "predictions", "settlements", "outcome_history"):
        if not isinstance(ledger.get(field), list):
            raise ValueError("Malformed Goblin ledger")
    observations = {}
    for row in ledger["observations"]:
        if (not isinstance(row, dict) or not scope.valid_quote(row.get("quote"), model.when(row.get("archived_at")))
                or row.get("id") != digest(row["quote"]) or row.get("id") in observations
                or row.get("sha256") != record_digest(row)):
            raise ValueError("Modified or duplicate original Goblin observation")
        observations[row["id"]] = row
    seen = set()
    for row in ledger["predictions"]:
        if (not valid_forecast_receipt(row, observations) or row.get("id") != row["candidate"].get("id")
                or row.get("id") in seen):
            raise ValueError("Modified or invalid frozen Goblin forecast")
        seen.add(row["id"])
    # Older V1 ledgers have only first evaluation samples. Do not reconstruct
    # historical displays; append receipts only for actual current pretip use.
    versions = ledger.get("display_versions", [])
    if not isinstance(versions, list):
        raise ValueError("Malformed Goblin display version ledger")
    version_ids = set()
    for row in versions:
        if (not valid_forecast_receipt(row, observations) or row.get("evaluation_sample_id") not in seen
                or row.get("evaluation_sample_id") != row["candidate"].get("id")
                or row["candidate"].get("evaluation_sample_id") != row["evaluation_sample_id"]
                or row["candidate"].get("forecast_observation_id") != row["observation_id"]
                or row.get("id") != display_version_id(row["candidate"]["id"], row["model_evidence"])
                or row["candidate"].get("display_version_id") != row["id"] or row["id"] in version_ids):
            raise ValueError("Modified or invalid Goblin display version")
        version_ids.add(row["id"])
    for row in ledger["predictions"]:
        linked = row["candidate"].get("display_version_id")
        if linked is not None and linked not in version_ids:
            raise ValueError("Missing original Goblin display version")
    if any(not isinstance(row, dict) or row.get("id") not in seen for row in ledger["settlements"]):
        raise ValueError("Orphaned Goblin settlement")
    return observations, {r["id"]: r for r in ledger["predictions"]}


def current_availability(injuries, prediction, tip, now):
    """Match DS5OfficialAvailability.fresh/permits before offering or freezing.

    A player's absence only clears that player when the fresh official report
    explicitly contains the same team on the game's Eastern date.
    """
    issued = model.when(injuries.get("report_issued_at"))
    players = injuries.get("players")
    unavailable = {"status": "unavailable", "observed_at": None}
    if (injuries.get("status") != "OFFICIAL_NBA_REPORT_VERIFIED"
            or injuries.get("injury_data_verified") is not True
            or not isinstance(players, list) or not players or not all(isinstance(p, dict) for p in players)
            or not issued or not issued <= now < tip
            or not re.fullmatch(r"https://ak-static\.cms\.nba\.com/referee/injury/Injury-Report_[A-Za-z0-9_.-]+\.pdf",
                                str(injuries.get("source_pdf", "")))):
        return unavailable
    evidence = dict(observed_at=issued.isoformat(), source=injuries["source_pdf"],
                    team_day_coverage_verified=False)
    if now-issued > AVAILABILITY_FRESHNESS:
        return {**evidence, "status": "stale"}
    day = tip.astimezone(ZoneInfo("America/New_York")).date().isoformat()
    team_rows = [p for p in players if p.get("team") == prediction["team"] and p.get("game_date") == day]
    if not team_rows:
        return {**evidence, "status": "team_day_unverified"}
    evidence["team_day_coverage_verified"] = True
    states = {str(p.get("status", "")).strip().upper() for p in team_rows
              if str(p.get("player_id")) == str(prediction["player_id"])}
    if not states:
        status = "not_listed"
    elif states <= {"AVAILABLE", "PROBABLE"}:
        status = "PROBABLE" if "PROBABLE" in states else "AVAILABLE"
    else:
        status = "OUT" if "OUT" in states else next(iter(states)) if len(states) == 1 else "conflicting"
        status = status or "unavailable"
    return {**evidence, "status": status}


def exact_model(quote, schedule, reports, injuries, now, index):
    tip, captured = model.when(quote["start"]), model.when(quote["captured_at"])
    fixtures = [g for g in schedule.get("games", []) if isinstance(g, dict)
        and str(g.get("id")) == quote["game_id"] and model.when(g.get("start")) == tip
        and model.pair(g.get("away", "")+" @ "+g.get("home", "")) == model.pair(quote["fixture"])
        and (g.get("away_abbreviation"), g.get("home_abbreviation")) == (quote["away_team"], quote["home_team"])]
    generated = model.when(schedule.get("generated_at"))
    if (schedule.get("coverage_complete") is not True or len(fixtures) != 1
            or not generated or not generated <= now <= generated+dt.timedelta(hours=12)
            or fixtures[0].get("game_state") != "pre"):
        return None, "UNVERIFIED_CURRENT_FIXTURE"
    label = model.name(quote["player"])
    alias = model.verified_alias({"source": quote["source"], "provider_player_id": quote["provider_player_id"],
        "provider_team": quote["team"]}, label)
    if alias and (model.when(alias["observed_at"]) > captured or alias["team"] != quote["team"]):
        alias = None
    labels = {label, model.name(alias["player"])} if alias else {label}
    matches = []
    for key in labels:
        for p, stamp, ref in index.get((key, quote["stat"]), []):
            prior = model.when(p.get("latest_prior_game"))
            identity = model.name(p.get("player")) == label or (alias
                and str(p.get("player_id")) == alias["player_id"] and p.get("team") == alias["team"]
                and model.name(p.get("player")) == model.name(alias["player"]))
            if (not identity or p.get("is_pregame_prediction") is not True or not stamp
                    or not stamp <= captured < tip or now-stamp > dt.timedelta(hours=12)
                    or any(p.get(k) is not None for k in ("line", "direction", "calibrated_probability"))
                    or p.get("team") != quote["team"] or model.when(p.get("start")) != tip
                    or model.pair(p.get("game")) != model.pair(quote["fixture"])
                    or p.get("stat") != quote["stat"] or not re.fullmatch(r"\d+", str(p.get("player_id", "")))
                    or not re.fullmatch(r"[a-f0-9]{64}", str(p.get("model_reference", "")))
                    or not model.finite(p.get("projection")) or not 0 <= p["projection"] < 200
                    or type(p.get("source_recent_games")) is not int or p["source_recent_games"] < 5
                    or not prior or prior.date() >= stamp.date()
                    or departed_before(p["player_id"], p["team"], p["start"], reports, now)):
                continue
            matches.append((p, stamp, ref))
    if not matches:
        return None, "NO_EXACT_PREQUOTE_FORECAST"
    if len({str(p["player_id"]) for p, _, _ in matches}) != 1:
        return None, "AMBIGUOUS_PLAYER_IDENTITY"
    latest = max(stamp for _, stamp, _ in matches)
    matches = [r for r in matches if r[1] == latest]
    if len({(p["projection"], p["model_reference"], p.get("error_reference_id")) for p, _, _ in matches}) != 1:
        return None, "CONFLICTING_FORECAST_VERSIONS"
    p, stamp, reference = matches[0]
    injury = current_availability(injuries, p, tip, now)
    chance = model.probability(p, reference, quote["line"], stamp)
    evidence = dict(player_id=str(p["player_id"]), forecast_player=p["player"], team=p["team"], stat=p["stat"],
        projection=p["projection"], model_reference=p["model_reference"], error_reference_id=p.get("error_reference_id"),
        forecast_captured_at=stamp.isoformat(), forecast_start=p["start"], forecast_game=p["game"],
        away_team=quote["away_team"], home_team=quote["home_team"], probability=chance, availability=injury,
        identity_method="EXPLICIT_VERIFIED_ALIAS" if model.name(p["player"]) != label else "EXACT_NAME_TEAM_FIXTURE_STAT",
        conditional_on_playing=True)
    if injury["status"] not in CLEAR:
        return evidence, "PLAYER_AVAILABILITY_"+injury["status"].upper()
    if not chance:
        return evidence, "NO_EXACT_LINE_PROBABILITY_EVIDENCE"
    if chance[quote["side"].lower()] <= .5:
        return evidence, "MODEL_DOES_NOT_FAVOR_GOBLIN_SIDE"
    return evidence, None


def carried_display(quote, versions, observations, reports, injuries, now):
    """Reuse original evidence only while the exact unchanged offer is live."""
    tip = model.when(quote["start"])
    captured = model.when(quote["captured_at"])
    # A model-only refresh can displace the as-of row while the offer is
    # still current. Never borrow from a later forecast or different offer.
    refreshed = any(isinstance(r, dict) and r.get("status") == "PREGAME_PROJECTIONS_NO_LINES"
                    and (t := model.when(r.get("generated_at"))) and captured < t <= now
                    for r in reports)
    if not refreshed:
        return None, None
    def contract(row):
        return {k: v for k, v in row.items() if k not in {"observed_at", "captured_at", "provider_updated_at"}}
    current = contract(quote)
    usable = []
    for row in versions:
        original = observations[row["observation_id"]]["quote"]
        evidence = row["model_evidence"]
        stamp = model.when(evidence["forecast_captured_at"])
        if (contract(original) == current
                and model.when(original["provider_updated_at"]) <= model.when(quote["provider_updated_at"])
                and model.when(original["captured_at"]) <= captured
                and model.when(row["frozen_at"]) <= now and stamp <= captured < tip
                and now-stamp <= dt.timedelta(hours=12)
                and not departed_before(evidence["player_id"], quote["team"], quote["start"], reports, now)):
            usable.append((stamp, row))
    if not usable:
        return None, None
    latest = max(stamp for stamp, _ in usable)
    rows = [row for stamp, row in usable if stamp == latest]
    if len(rows) != 1:
        return None, None
    evidence = rows[0]["model_evidence"]
    injury = current_availability(injuries, evidence, tip, now)
    return {**evidence, "availability": injury}, (
        None if injury["status"] in CLEAR else "PLAYER_AVAILABILITY_"+injury["status"].upper())

def public_candidate(quote, evidence, reason, standard_line=None):
    candidate = copy.deepcopy(quote)
    candidate.update(player_id=None, status="withheld" if reason else "eligible", reason=reason,
        projection=None, model_reference=None, probability=None, standard_line=standard_line,
        validated=False, payout=None, payout_status="EXACT_LINEUP_PAYOUT_REQUIRED")
    if evidence:
        candidate.update(player_id=evidence["player_id"], projection=evidence["projection"],
            model_reference=evidence["model_reference"], forecast_captured_at=evidence["forecast_captured_at"],
            availability=evidence["availability"])
        p = evidence.get("probability")
        if p:
            candidate["probability"] = dict(value=p[quote["side"].lower()], method=p["method"], calibrated=False,
                line=quote["line"], side=quote["side"], model_reference=evidence["model_reference"],
                conditional_on_playing=True, push=p["push"], sample_size=p["sample_size"],
                reference_id=p["reference_id"], reference_sha256=p["reference_sha256"])
    return candidate


def standard_line(quote, rows, now):
    values = {r["line"] for r in rows if isinstance(r, dict) and standard_valid(r, now)
        and r.get("source") == quote["source"] and r.get("provider_player_id") == quote["provider_player_id"]
        and r.get("provider_team") == quote["team"] and r.get("canonical_game_id") == quote["game_id"]
        and model.when(r.get("event_start")) == model.when(quote["start"])
        and r.get("market_key") == quote["market_key"] and now-model.when(r["captured_at"]) <= FRESHNESS}
    return next(iter(values)) if len(values) == 1 else None


def settle(record, finals, game_ids, now, departures):
    c, x = record["candidate"], record["model_evidence"]
    # This existing verifier checks actual identity and official final evidence.
    # The adapter contains no standard marker and writes no standard ledger.
    adapter = dict(comparison_id=record["id"], side=c["side"].upper(), quote=dict(
        event_start=c["start"], canonical_game_id=c["game_id"], matchup=c["fixture"],
        line=c["line"], model_attachment=x))
    result = resolve_final(adapter, finals, game_ids, now, departures)
    status = result["status"]
    if status == "GRADED_RESEARCH":
        outcome = {"HIT": "win", "MISS": "loss", "PUSH": "push"}[result["direction_result"]]
    elif status in ("VOID_VERIFIED_DNP", "EXCLUDED_VERIFIED_TRANSFER"):
        outcome = "void"
    elif status == "CONFLICTING_FINAL_EVIDENCE":
        outcome = "conflicting"
    else:
        outcome = "overdue" if now-model.when(c["start"]) > dt.timedelta(hours=12) else "pending"
    out = dict(id=record["id"], sport=c["sport"], game_id=c["game_id"], player_id=c["player_id"],
        player=c["player"], stat=c["stat"], line=c["line"], side=c["side"], start=c["start"],
        status=outcome, source_status=status, actual=result.get("actual"), reason=result.get("reason"),
        final_evidence=result.get("final_evidence", []), frozen_at=record["frozen_at"],
        model_reference=c["model_reference"], probability=c["probability"]["value"], calibrated=False)
    if status == "GRADED_RESEARCH":
        # The frozen distribution retains push mass. Score every played
        # outcome, including pushes, against that original distribution.
        for key in ("selected_brier", "brier_multiclass"):
            if key in result:
                out[key] = result[key]
        if "selected_brier" in out:
            out["brier"] = out["selected_brier"]
    return out


def _batch_settler(finals, game_ids):
    """Index one immutable build's inputs, never its verdicts.

    resolve_final compares the Eastern forecast date before player/fixture
    matching. Keep *all* rows on that day, in order, including both teams,
    duplicates, DNPs and contradictory evidence. Official ID conflicts are
    still resolved by merge_entries. Never share the index across builds.
    """
    if not isinstance(finals, list) or not isinstance(game_ids, list):
        return settle

    def by_date(rows):
        result = defaultdict(list)
        for row in rows:
            if isinstance(row, dict) and isinstance(row.get("date"), str):
                result[row["date"]].append(row)
        return result

    # Let the ordinary resolver handle malformed non-scalar team fields.
    if any(isinstance(g, dict) and any(isinstance(g.get(k), (list, dict))
                                       for k in ("home", "away")) for g in game_ids):
        return settle
    rows_by_day, ids_by_day = by_date(finals), by_date(game_ids)

    def indexed(record, rows, ids, now, departures):
        if rows is not finals or ids is not game_ids:
            return settle(record, rows, ids, now, departures)
        start = moment(record["model_evidence"].get("forecast_start"))
        if start is None:
            return settle(record, rows, ids, now, departures)
        day = start.astimezone(ET).date().isoformat()
        return settle(record, rows_by_day.get(day, []), ids_by_day.get(day, []), now, departures)

    return indexed


def summary(rows):
    counts = Counter(r["status"] for r in rows)
    decided = counts["win"]+counts["loss"]
    scored = [r["selected_brier"] for r in rows if "selected_brier" in r]
    multiclass = [r["brier_multiclass"] for r in rows if "brier_multiclass" in r]
    return dict(records=len(rows), distinct_games=len({(r["sport"], r["game_id"], r["start"]) for r in rows}),
        wins=counts["win"], losses=counts["loss"], pushes=counts["push"], voids=counts["void"],
        pending=counts["pending"], overdue=counts["overdue"], conflicting=counts["conflicting"],
        win_rate=counts["win"]/decided if decided else None, decided_predictions=decided,
        brier=sum(scored)/len(scored) if scored else None,
        selected_brier=sum(scored)/len(scored) if scored else None, scored_predictions=len(scored),
        brier_multiclass=sum(multiclass)/len(multiclass) if multiclass else None,
        multiclass_scored_predictions=len(multiclass), validated=False, roi=None)


def build(board, schedule, reports, injuries, finals, game_ids, previous=None, *, now=None, departures=None,
          standard_learning_profile=None, learning_report=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    ledger = copy.deepcopy(previous if previous is not None else empty_ledger())
    observations, predictions = validate_ledger(ledger)
    display_versions = {r["id"]: r for r in ledger.get("display_versions", [])}
    versions_by_offer = defaultdict(list)
    for version in display_versions.values():
        versions_by_offer[version["evaluation_sample_id"]].append(version)
    coverage = board.get("partner_coverage", {})
    coverage = coverage if isinstance(coverage, dict) else {}
    receipt = coverage.get("goblin_scope_receipt", {})
    receipt = receipt if isinstance(receipt, dict) else {}
    checked = model.when(receipt.get("checked_at"))
    source_ok = (coverage.get("status") == "observed" and receipt.get("schema") == scope.SCHEMA
        and receipt.get("status") == "observed" and receipt.get("source") == scope.PARTNER
        and receipt.get("sport") == "NBA" and isinstance(receipt.get("candidates"), list)
        and checked and checked == model.when(coverage.get("checked_at")) and checked <= now)
    fresh = source_ok and now-checked <= FRESHNESS
    raw = receipt["candidates"] if source_ok else []
    index = model.forecast_index(reports)
    candidates, rejected = [], Counter()
    duplicates = Counter((q.get("game_id"), q.get("start"), q.get("provider_player_id"),
        q.get("stat"), q.get("line"), q.get("side")) for q in raw if isinstance(q, dict)
        and model.finite(q.get("line")))
    for q in raw:
        if not scope.valid_quote(q, now) or model.when(q["observed_at"]) > checked:
            rejected["INVALID_OR_STARTED_QUOTE"] += 1
            continue
        reason = None
        if not fresh or now-model.when(q["captured_at"]) > FRESHNESS:
            reason = "STALE_PROVIDER_OBSERVATION"
        elif model.when(q["start"])-now < dt.timedelta(minutes=2):
            reason = "GAME_LOCK_APPROACHING"
        elif duplicates[(q["game_id"], q["start"], q["provider_player_id"], q["stat"], q["line"], q["side"])] > 1:
            reason = "DUPLICATE_OR_CONFLICTING_GOBLIN_OFFERS"
        evidence = None
        if not reason:
            try:
                evidence, reason = exact_model(q, schedule, reports, injuries, now, index)
            except (AttributeError, TypeError, KeyError, ValueError, IndexError, OverflowError):
                evidence, reason = None, "MODEL_EVIDENCE_UNAVAILABLE"
            if reason is None:
                version_id = display_version_id(q["id"], evidence)
                existing = display_versions.get(version_id)
                if existing and forecast_signature(existing["model_evidence"]) != forecast_signature(evidence):
                    reason = "CONFLICTING_DISPLAY_FORECAST_VERSION"
            # A changed projection under an existing clock is a genuine
            # conflict. A rederived distribution cannot replace frozen bytes.
            if (reason == "NO_EXACT_PREQUOTE_FORECAST" or
                    (reason == "CONFLICTING_DISPLAY_FORECAST_VERSION"
                     and evidence["projection"] == existing["model_evidence"]["projection"])):
                carried, carry_reason = carried_display(q, versions_by_offer.get(q["id"], ()),
                    observations, reports, injuries, now)
                if carried:
                    evidence, reason = carried, carry_reason
                    version_id = display_version_id(q["id"], evidence)
        candidate = public_candidate(q, evidence, reason, standard_line(q, board.get("quotes", []), now))
        candidates.append(candidate)
        if candidate["status"] == "eligible":
            # Fresh source clocks stay on the public card. An unchanged model
            # version reuses its saved proof instead of archiving every poll.
            existing = display_versions.get(version_id)
            observation_id = existing["observation_id"] if existing else digest(q)
            candidate.update(display_version_id=version_id, evaluation_sample_id=q["id"],
                             forecast_observation_id=observation_id)
            if existing is None:
                if observation_id not in observations:
                    observation = dict(id=observation_id, archived_at=now.isoformat(), quote=copy.deepcopy(q))
                    observation["sha256"] = record_digest(observation)
                    observations[observation_id] = observation
                version = dict(id=version_id, evaluation_sample_id=q["id"], frozen_at=now.isoformat(),
                    observation_id=observation_id, candidate=copy.deepcopy(candidate), model_evidence=copy.deepcopy(evidence))
                version["sha256"] = record_digest(version)
                display_versions[version_id] = version
        if candidate["status"] == "eligible" and q["id"] not in predictions:
            record = dict(id=q["id"], frozen_at=now.isoformat(), observation_id=observation_id,
                candidate=copy.deepcopy(candidate), model_evidence=copy.deepcopy(evidence))
            record["sha256"] = record_digest(record)
            predictions[record["id"]] = record
    settle_batch = _batch_settler(finals, game_ids)
    old_settlements = {r["id"]: r for r in ledger["settlements"]}
    outcomes = []
    for record in predictions.values():
        outcome = settle_batch(record, finals, game_ids, now, departures or {})
        old = old_settlements.get(record["id"])
        if old and {k: v for k, v in old.items() if k != "observed_at"} == outcome:
            outcome = old
        else:
            outcome["observed_at"] = now.isoformat()
            ledger["outcome_history"].append(copy.deepcopy(outcome))
        outcomes.append(outcome)
    ledger.update(observations=sorted(observations.values(), key=lambda r: r["id"]),
        predictions=sorted(predictions.values(), key=lambda r: r["id"]),
        display_versions=sorted(display_versions.values(), key=lambda r: r["id"]),
        settlements=sorted(outcomes, key=lambda r: r["id"]))
    validate_ledger(ledger)
    if not source_ok:
        status = "provider_unavailable" if coverage.get("status") == "unavailable" else "awaiting_existing_capture"
    elif not fresh:
        status = "stale"
    elif not raw:
        status = "no_verified_goblin_sides"
    else:
        status = "observed"
    eligible = sum(c["status"] == "eligible" for c in candidates)
    grouped = defaultdict(list)
    for outcome in outcomes:
        grouped[outcome["sport"]+":"+outcome["stat"]].append(outcome)
    result = dict(schema=SCHEMA, generated_at=now.isoformat(), validated=False,
        coverage=dict(NBA=dict(status=status, source=scope.PARTNER,
            checked_at=checked.isoformat() if checked else None,
            source_rows=receipt.get("returned_rows") if source_ok else None,
            verified_sides=len(raw), eligible=eligible, withheld=len(candidates)-eligible,
            provider_board_complete=False, parser_rejections=receipt.get("rejected", {}) if source_ok else {},
            publication_rejections=dict(rejected)),
            NFL=dict(status="no_verified_goblin_source", eligible=0, verified_sides=0,
                reason="No existing NFL capture supplies verified per-side Goblin metadata"),
            freshness_minutes=30, additional_provider_requests=0),
        candidates=sorted(candidates, key=lambda c: (c["status"] != "eligible",
            -(c["probability"]["value"] if c["probability"] else 0), c["start"], c["id"])),
        results={**summary(outcomes), "evaluation_policy": "FIRST_ELIGIBLE_FORECAST_PER_OFFER",
            "displayed_forecast_versions": len(display_versions),
            "by_market": {k: summary(v) for k, v in sorted(grouped.items())},
            "outcomes": sorted(outcomes, key=lambda r: (r["start"], r["id"])),
            "note": "Results score the first eligible forecast per offer. Current cards may use newer, separately archived forecast versions. "
                "Pushes and voids are separate; repeated observations and display versions do not add evaluation predictions. "
                "Brier scores include every played result, including pushes. "
                "Games and player markets are correlated. No profitability claim without the exact lineup payout."})
    from iphone_bot import hit_rate_selection
    from learning import hit_rate_learning
    outcome_by_id={r["id"]:r for r in outcomes}
    samples=[]
    for record in predictions.values():
        c=record["candidate"]
        samples.append(hit_rate_learning.sample("goblin", record["id"], c["game_id"], c["start"],
            c["side"], c["line"], record["model_evidence"], record["frozen_at"],
            outcome_by_id[record["id"]], now))
    result["hit_rate_learning"]=hit_rate_learning.analyze(samples, "goblin", now)
    profiles={"goblin":result["hit_rate_learning"]["profile"]}
    if standard_learning_profile is not None:
        profiles["standard"]=standard_learning_profile
    result["hit_rate_selection"] = hit_rate_selection.build(
        board, schedule, reports, injuries, finals, game_ids, departures or {}, now,
        index, candidates, ledger, exact_model, settle_batch, profiles=profiles,
        learning_report=learning_report)
    return result, ledger


def read(path, default=None):
    if not path.exists():
        return copy.deepcopy(default if default is not None else {})
    return json.loads(path.read_text())


def write(path, value, *, compact=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    options = {"separators": (",", ":")} if compact else {"indent": 2}
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, allow_nan=False, **options)
        handle.write("\n")
    temporary.replace(path)


def browser_report(report):
    """Exact current browser inputs from the same immutable report generation.

    Historical outcomes, trials, and all-model ledgers remain in the canonical
    artifact; none are needed by the live card/Top Picks renderer. Never
    rewrite offer IDs, timestamps, probabilities, or current forecast vectors.
    """
    selection = report["hit_rate_selection"]
    daily = selection["daily_ranks"]
    current = {key: copy.deepcopy(selection[key]) for key in
               ("schema", "validated", "research_only", "sport", "current",
                "trials", "passes", "paired_baseline", "paired_selected")}
    current["daily_ranks"] = {key: copy.deepcopy(daily[key]) for key in
                              ("schema", "research_only", "validated", "frozen_days", "top")}
    current["model_council"] = {"prediction_view": copy.deepcopy(selection["model_council"]["prediction_view"])}
    return dict(schema=report["schema"], browser_view=BROWSER_SCHEMA,
                source_report=REPORT.name, generated_at=report["generated_at"],
                validated=report["validated"], coverage=copy.deepcopy(report["coverage"]),
                candidates=copy.deepcopy(report["candidates"]), hit_rate_selection=current)


def publish(root=ROOT, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    documents = root/"docs"
    from learning.hit_rate_learning import standard_profile
    learning_report=read(documents/"model_learning.json")
    profile=standard_profile(learning_report, now)
    report, ledger = build(read(documents/"nba_odds_github_board.json"), read(documents/"nba_schedule.json"),
        [read(documents/name) for name in ("ai_projection_fallback.json", "ai_no_line_pregame_archive.json",
                                        "verified_nba_roster_departures.json")],
        read(documents/"injury_context.json"), read(documents/"verified_final_player_cache.json").get("rows", []),
        read(documents/"official_nba_game_ids.json").get("games", []), goblin_ledger_storage.load(root),
        now=now, departures=read(documents/"verified_nba_roster_departures.json"),
        standard_learning_profile=profile, learning_report=learning_report)
    from learning import nba_combined_goblin_archive
    council=report["hit_rate_selection"]["model_council"]
    council["all_published_goblin"]=nba_combined_goblin_archive.publish(root,write,council,ledger,now)
    from iphone_bot import nfl_goblin_evaluation
    report["coverage"]["NFL"],report["nfl_evaluation"]=nfl_goblin_evaluation.build(root,now,ledger)
    # Persist immutable inputs before the public view that cites them.
    # Only storage formatting changes; each saved record and receipt stays exact.
    goblin_ledger_storage.save(root, ledger)
    write(root/REPORT, report)
    write(root/BROWSER_REPORT, browser_report(report), compact=True)
    write(documents/"nba_goblin_results.json",
          nba_combined_goblin_archive.results_snapshot(council["all_published_goblin"], now))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--publish", action="store_true", required=True, help="Write offline report and separate Goblin ledger")
    parser.parse_args()
    report = publish()
    print(json.dumps({"coverage": report["coverage"], "results": {k: v for k, v in report["results"].items()
        if k not in ("outcomes", "by_market", "note")}}, sort_keys=True))


if __name__ == "__main__":
    main()
