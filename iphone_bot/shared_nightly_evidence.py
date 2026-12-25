"""Reconcile the actual standard collector against its pregame receipts and verified finals."""
from collections import Counter
import datetime as dt
from . import nba_prospective_comparisons as models
from . import nba_standard_quote_archive as archive
from .nba_market_projection_join import reviewed_match
from .historical_start_revision import historical_revision


def verify_no_game(files, day, now, receipt):
    """A genuinely empty scheduled slate has no grades, not a perfect record.

    Require a contemporaneous verified schedule receipt and independent current
    calendar, coverage, and zero-settlement evidence. Missing data alone is not
    evidence of a no-game date; any later fixture or original pick wins.
    """
    health = files["nightly_grade_health.json"]
    report = files["production_grading_reconciliation.json"]
    coverage = files["automatic_line_coverage.json"]
    season = files["nba_season_schedule_2026_27.json"]
    official = files["official_nba_game_ids.json"]
    reference = files["verified_official_nba_fixtures.json"]
    observed = models.moment(receipt["checked_at"])
    checked = models.moment(report["checked_at"])
    received = models.moment(coverage["generated_at"])
    def zeros(obj, keys):
        return all(type(obj.get(k)) is int and obj[k] == 0 for k in keys)
    games = season["games"]
    if (receipt["date_eastern"] != day or receipt["verified_no_game_day"] is not True
            or not observed or observed > now
            or observed.astimezone(models.ET).date().isoformat() != day
            or not zeros(receipt, ("known_games", "daily_games"))
            or receipt["season"] != season["season"]
            or season["status"] != "VERIFIED_PUBLISHED_NBA_2026_27_SEASON_BASELINE"
            or season["coverage"] != "PUBLISHED_FIXED_REGULAR_SEASON_GAMES_ONLY"
            or not season["first_day"] <= day <= season["last_day"]
            or not isinstance(games, list) or len(games) < 900
            or len(games) != season["total_games"]
            or len(games) != receipt["season_fixed_games"]
            or len({g["id"] for g in games}) != len(games)
            or any(not isinstance(g["date_eastern"], str) or
                   not season["first_day"] <= g["date_eastern"] <= season["last_day"]
                   or g["date_eastern"] == day or not isinstance(g["id"], str)
                   or not g["id"].isascii() or not g["id"].isdecimal() for g in games)
            or season["daily_counts"].get(day, 0) != 0
            or official["version"] != 1 or not isinstance(official["games"], list)
            or any(g["date"] == day for g in official["games"])
            or reference.get("official_expected_daily_counts", {}).get(day, 0) != 0
            or any(g["date_eastern"] == day for g in reference.get("fixtures", []))):
        raise ValueError("unverified or contradicted no-game schedule")
    if (health["game_date_eastern"] != day or health["capture_missing"] is not True
            or health["status"] != "NO_LOCKED_RECORDS_FOR_TARGET_DATE"
            or not zeros(health, ("prizepicks_saved", "prizepicks_settled", "prizepicks_void",
                                  "prizepicks_pending", "prizepicks_overdue", "paper_saved",
                                  "paper_pending", "paper_overdue", "ai_forecasts_recorded",
                                  "ai_forecasts_graded", "ai_forecasts_ungraded",
                                  "ai_forecasts_verified_dnp_excluded", "ai_forecasts_accounted_for"))
            or report["status"] != "READY" or report["game_date_eastern"] != day
            or report["blockers"] or report["uses_real_verified_final_sources_only"] is not True
            or report["no_fabricated_dnp_or_final"] is not True
            or not checked or not dt.timedelta() <= now-checked <= dt.timedelta(minutes=150)
            or not received or not dt.timedelta() <= now-received <= dt.timedelta(minutes=90)
            or coverage["schema"] != "AUTOMATIC_STANDARD_LINE_COVERAGE_V1" or coverage["input_errors"]
            or not isinstance(coverage["games"], list)
            or any(g["sport"] == "NBA" and g["date_eastern"] == day for g in coverage["games"])
            or not zeros(report["ai_only"], ("frozen", "graded", "verified_exclusion", "unresolved", "overdue"))
            or not zeros(report["standard_line"], ("frozen", "graded", "verified_exclusion", "unresolved", "overdue", "push"))
            or report["unresolved_ai_only"] or report["unresolved_standard"]
            or any(report["published_report_reconciliation"].values())):
        raise ValueError("unverified empty-night settlement")
    quote_doc = files.get(f"nba/standard-quotes/{day}.json", {})
    if quote_doc and archive.validate_archive(quote_doc, day):
        raise ValueError("unexpected original quotes on no-game date")
    comparisons = models.validate_archive(files["comparison_archive"])
    if any(models.moment(r["quote"]["event_start"]).astimezone(models.ET).date().isoformat() == day
           for r in comparisons.values()):
        raise ValueError("unexpected frozen comparisons on no-game date")
    return dict(date_eastern=day, games=0, original_quotes=0, source_observations=0,
                comparisons=0, graded=0, verified_dnp=0, ai_graded=0, ai_excluded=0,
                verified_no_game_day=True, schedule_receipt=receipt, research_only=True,
                provider_board_complete=False, legacy_capture_missing=True)


def verify(files, day, now):
    """Research comparisons never count as official paper picks or missing player forecasts."""
    health = files["nightly_grade_health.json"]
    report = files["production_grading_reconciliation.json"]
    coverage = files["automatic_line_coverage.json"]
    checked = models.moment(report["checked_at"])
    received = models.moment(coverage["generated_at"])
    ai = report["ai_only"]
    if (report["status"] != "READY" or report["game_date_eastern"] != day
            or report["blockers"] or not report["uses_real_verified_final_sources_only"]
            or not checked or not dt.timedelta() <= now-checked <= dt.timedelta(minutes=150)
            or not received or not dt.timedelta() <= now-received <= dt.timedelta(minutes=90)
            or coverage["schema"] != "AUTOMATIC_STANDARD_LINE_COVERAGE_V1" or coverage["input_errors"]
            or health["game_date_eastern"] != day or health["ai_forecasts_fully_accounted_for"] is not True
            or ai["unresolved"] or ai["overdue"] or not ai["frozen"]
            or ai["frozen"] != ai["graded"] + ai["verified_exclusion"]
            or ai["frozen"] != health["ai_forecasts_recorded"] or ai["graded"] != health["ai_forecasts_graded"]):
        raise ValueError("unverified nightly reports")

    games = files["official_nba_game_ids.json"]["games"]
    expected = Counter((g["away"], g["home"]) for g in games if g["date"] == day)
    observed = {}
    for row in coverage["games"]:
        if row["sport"] != "NBA" or row["date_eastern"] != day:
            continue
        gid = str(row["game_id"])
        if (gid in observed or row["game_has_capture_proof"] is not True
                or row["originally_saved_pretip_quotes"] <= 0 or set(row["missing_reasons"])-{"MODEL_MISSING_FOR_SOME_SOURCE_QUOTES"}):
            raise ValueError("missing scheduled game evidence")
        observed[gid] = row
    pairs = Counter((models.TEAM_ABBREVIATIONS[r["away"]],models.TEAM_ABBREVIATIONS[r["home"]])
                    for r in observed.values())
    if not expected or expected != pairs or max(expected.values()) != 1:
        raise ValueError("schedule mismatch")
    quotes = archive.validate_archive(files[f"nba/standard-quotes/{day}.json"],day)
    frozen = files["comparison_archive"]
    comparisons = models.validate_archive(frozen)
    audit = files["nba_prospective_comparison_audit.json"]
    audited_at = models.moment(audit["generated_at"])
    if (audit["schema"] != "NBA_PROSPECTIVE_EXACT_LINE_AUDIT_V1"
            or audit["research_only"] is not True or not audited_at or audited_at > now):
        raise ValueError("stale comparison report")
    outcomes = {o["comparison_id"]:o for o in audit["outcomes"]}
    if len(outcomes) != len(audit["outcomes"]) or not outcomes.keys() <= comparisons.keys():
        raise ValueError("missing or duplicate comparison outcome")
    # The current collector can append new, later-day pretip comparisons between
    # the final-cache audit and this readiness check. Reconstruct the precise
    # previously audited archive and verify its hash rather than treating every
    # append as a failed previous-night settlement. Missing target/older-day
    # evidence, modified records, deleted records and non-append edits still fail.
    unaudited = comparisons.keys() - outcomes.keys()
    for k in unaudited:
        record = comparisons[k]
        record_day = models.moment(record["quote"]["event_start"]).astimezone(models.ET).date().isoformat()
        saved_at = models.moment(record["frozen_at"])
        if record_day <= day or not saved_at or not audited_at < saved_at <= now:
            raise ValueError("missing or duplicate comparison outcome")
    audited_archive = {**frozen, "records": [r for r in frozen["records"]
                                           if r["comparison_id"] in outcomes]}
    if audit["archive_sha256"] != models.digest(audited_archive):
        raise ValueError("stale comparison report")
    # Coverage counts distinct offers. The archive keeps every observation,
    # including a second receipt at the same price.
    offers, modeled, matched = set(), set(), set()
    for item in quotes.values():
        q = item["quote"]
        gid = str(q["canonical_game_id"])
        game = observed[gid]
        lag = models.moment(game["start"])-models.moment(q["event_start"])
        revision = historical_revision(q, game, files.get("nba/verified_historical_start_revisions.json", {}),
                                       files["official_nba_game_ids.json"], now)
        # Provider labels can spell the same verified franchise differently
        # (e.g. Los Angeles Clippers / LA Clippers). The canonical game ID,
        # ordered teams and exact original pretip timestamps remain mandatory.
        quote_teams=tuple(models.TEAM_ABBREVIATIONS.get(t.strip())
                          for t in q["matchup"].split(" @ "))
        game_teams=(models.TEAM_ABBREVIATIONS[game["away"]],
                    models.TEAM_ABBREVIATIONS[game["home"]])
        if (len(quote_teams)!=2 or None in quote_teams or quote_teams[0]==quote_teams[1]
                or quote_teams!=game_teams
                or (not dt.timedelta() <= lag <= dt.timedelta(minutes=15)
                    and (revision is None or revision != game.get("verified_historical_start_revision")))
                or models.moment(game["start"]) >= now):
            raise ValueError("quote fixture mismatch")
        from iphone_bot.nba_market_projection_join import player_key
        offer=(gid,player_key(q),q["market_key"],float(q["line"]))
        offers.add(offer)
        if q.get("model_attachment") is None:
            # A separately frozen identity review may add a pre-existing
            # forecast before tip. Never amend the original price receipt.
            additions = [row for row in comparisons.values()
                         if archive.identity(row["quote"]) == item["quote_id"]]
            if additions:
                if len(additions) != 1 or not reviewed_match(additions[0]["quote"]):
                    raise ValueError("unverified late attachment")
                saved = additions[0]
                if models.moment(saved["quote"]["model_attachment"]["attached_at"]) < models.moment(item["archived_at"]):
                    raise ValueError("review predates archive")
                matched.add(saved["comparison_id"])
                modeled.add(offer)
            continue
        if not models.valid_comparison(q,models.moment(item["archived_at"])):
            raise ValueError("invalid dated comparison")
        matched.add(models.identity(q))
        modeled.add(offer)
    counts = Counter(key[0] for key in offers)
    if counts != Counter({gid:g["originally_saved_pretip_quotes"] for gid,g in observed.items()}):
        raise ValueError("incomplete pregame archive")
    scoped = {k for k,r in comparisons.items() if models.moment(r["quote"]["event_start"]).astimezone(models.ET).date().isoformat()==day}
    if matched != scoped or {comparisons[k]["quote"]["canonical_game_id"] for k in scoped} != set(observed):
        raise ValueError("missing game comparisons")
    verified = files["verified_final_player_cache.json"]["rows"]
    statuses = Counter()
    for k in scoped:
        saved = comparisons[k]
        original = quotes.get(archive.identity(saved["quote"]), {}).get("quote")
        if not original or (original != saved["quote"] and not (
                reviewed_match(saved["quote"]) and
                original == {k:v for k,v in saved["quote"].items() if k != "model_attachment"})):
            raise ValueError("comparison lacks original receipt")
        result = models.resolve_final(saved,verified,games,now,
                                      files.get("verified_nba_roster_departures.json"))
        if result != outcomes[k] or result["status"] not in ("GRADED_RESEARCH","VOID_VERIFIED_DNP","EXCLUDED_VERIFIED_TRANSFER"):
            raise ValueError("unverified result")
        statuses[result["status"]] += 1
    return dict(date_eastern=day, games=len(observed), original_quotes=len(offers), source_observations=len(quotes),
                quotes_without_forecast=len(offers-modeled),
                comparisons=len(scoped), graded=statuses["GRADED_RESEARCH"], verified_dnp=statuses["VOID_VERIFIED_DNP"],
                verified_transfer_exclusions=statuses["EXCLUDED_VERIFIED_TRANSFER"],
                ai_graded=ai["graded"], ai_excluded=ai["verified_exclusion"], research_only=True,
                provider_board_complete=False, legacy_capture_missing=health["capture_missing"])
