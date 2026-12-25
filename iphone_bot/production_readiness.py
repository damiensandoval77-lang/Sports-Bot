"""Strict, free, read-only NBA production readiness gate.

Distinguish healthy, degraded, and unavailable feeds. Never infer uptime,
game observations, paid API credits, provider completeness, or picks.
"""
try:
    from .prizepicks_provenance import SOURCES as PP_SOURCES, STATUSES as PP_STATUSES, board_source
except ImportError:
    from prizepicks_provenance import SOURCES as PP_SOURCES, STATUSES as PP_STATUSES, board_source
import datetime as dt
import json
from pathlib import Path
from zoneinfo import ZoneInfo
try:
    from .current_standard_source_health import check as check_shared_source, CAPTURE_WINDOW
except ImportError:
    from current_standard_source_health import check as check_shared_source, CAPTURE_WINDOW

ROOT=Path(__file__).resolve().parents[1]
OUTPUT=ROOT/"docs/production_readiness.json"
ET=ZoneInfo("America/New_York")
MAX_AGE_MIN={"schedule":120,"ai_forecasts":120,"scoreboard":50,
             "prizepicks_lines":60,"nightly_grades":150}
FINAL_STATES={"post","final"}
PRE_STATES={"pre","scheduled"}
# A just-before-tip observation is valid for at most 90 seconds, not a betting or capture extension.
TIP_TRANSITION_SECONDS=90

def parse_time(raw):
    try:
        t=dt.datetime.fromisoformat(str(raw).replace("Z","+00:00"))
        return t.astimezone(dt.timezone.utc) if t.tzinfo else None
    except (TypeError,ValueError,OverflowError):
        return None

def current_capture(quote, now):
    """Match the source gate's inclusive horizon without changing archive checks."""
    captured = parse_time(quote.get("captured_at"))
    if not captured or captured > now:
        raise ValueError("Invalid comparison capture clock")
    return now - captured <= CAPTURE_WINDOW


def provider_confirms_pregame(game, scoreboard, now, player_feeds=(), official_ids=()):
    """Fresh, exact provider observation can confirm delayed tip, not a schedule."""
    if game.get("game_state") in ("in", "live", "post", "final"):
        return False
    if (scoreboard.get("is_live_score_source") is not True or
        scoreboard.get("status") not in ("OBSERVED_THIRD_PARTY_SCHEDULE_AND_SCORES",
                                          "OBSERVED_NBA_LIVE_SCOREBOARD") or
        scoreboard.get("error")):
        return False
    seen = parse_time(scoreboard.get("generated_at"))
    tip = parse_time(game.get("start"))
    if seen is None or tip is None or not 0 <= (now-seen).total_seconds() <= 300:
        return False
    for feed in player_feeds:
        if (feed.get("status") not in ("OBSERVED_NBA_LIVEDATA_PLAYER_BOXSCORES",
                "PARTIAL_NBA_PLAYER_BOXSCORES", "OBSERVED_ESPN_LIVE_BOX_SCORES_SERVER_FALLBACK")
                or feed.get("date_eastern") != game.get("date_eastern")):
            continue
        for prior in feed.get("games", []):
            if not isinstance(prior, dict):
                continue
            observed = parse_time(prior.get("observed_at") or feed.get("captured_at"))
            if (prior.get("game") == game.get("game") and prior.get("state") in ("in", "post")
                    and observed is not None and tip <= observed <= now):
                return False
    rows = [r for r in scoreboard.get("games", []) if isinstance(r, dict)
            and r.get("game") == game.get("game")
            and r.get("date_eastern") == game.get("date_eastern")]
    if len(rows) != 1:
        return False
    row = rows[0]
    if not str(row.get("id", "")).isdecimal() or row.get("game_state") not in PRE_STATES:
        return False
    for key in ("away_score", "home_score", "period"):
        if row.get(key) not in (None, 0, "0", ""):
            return False
    for key in ("away_abbreviation", "home_abbreviation"):
        if game.get(key) and row.get(key) != game.get(key):
            return False
    if seen < tip:
        # No clock-only exemptions. A fresh exact official observation from just
        # before tip may bridge the brief handoff to the first live boxscore.
        if (scoreboard.get("status")!="OBSERVED_NBA_LIVE_SCOREBOARD"
                or game.get("game_state") not in PRE_STATES
                or not 0 <= (now-tip).total_seconds() <= TIP_TRANSITION_SECONDS
                or not 0 <= (now-seen).total_seconds() <= TIP_TRANSITION_SECONDS
                or parse_time(row.get("start")) != tip):
            return False
        gid=str(row.get("id",""))
        if len(gid)!=10 or not gid.isascii() or not gid.isdecimal():
            return False
        row_seen=parse_time(row.get("observed_at")) if row.get("observed_at") else seen
        if not row_seen or row_seen>seen or not 0 <= (now-row_seen).total_seconds() <= TIP_TRANSITION_SECONDS:
            return False
        away,home=game.get("away_abbreviation"),game.get("home_abbreviation")
        if not away or not home or not isinstance(official_ids,list):
            return False
        identities=[x for x in official_ids if isinstance(x,dict)
                    and x.get("date")==game.get("date_eastern")
                    and x.get("away")==away and x.get("home")==home]
        if len(identities)!=1 or identities[0].get("game_id")!=gid:
            return False
    return True

def forecast_evidence(predictions, upcoming, now):
    """Use the original per-row timestamp, including for retained projections."""
    fixtures = {(g.get("game"),parse_time(g.get("start"))): g for g in upcoming}
    stats = ("PTS","REB","AST","PRA")
    seen, covered, errors = set(), set(), set()
    oldest = None
    for p in predictions:
        if not isinstance(p,dict) or not isinstance(p.get("game"),str):
            errors.add("INVALID_FORECAST_ROW")
            continue
        key = (p["game"],parse_time(p.get("start")))
        if key not in fixtures:
            # The board also contains tomorrow's forecasts and games already started.
            if any(p["game"]==name for name,_ in fixtures):
                errors.add("FORECAST_FIXTURE_TIME_MISMATCH")
            continue
        game, tip = fixtures[key], key[1]
        captured = parse_time(p.get("captured_at"))
        if not captured or captured>now or captured>=tip:
            errors.add("INVALID_FORECAST_CAPTURE")
            continue
        oldest = min(oldest or captured,captured)
        if now-captured>dt.timedelta(minutes=MAX_AGE_MIN["ai_forecasts"]):
            errors.add("STALE_FORECAST_ROWS")
            continue
        if (p.get("is_pregame_prediction") is not True or p.get("line") is not None
                or p.get("direction") is not None or p.get("calibrated_probability") is not None
                or not str(p.get("player_id","")).isdecimal()
                or not p.get("team") or p["team"] not in (game.get("away_abbreviation"),game.get("home_abbreviation"))
                or p.get("stat") not in stats or type(p.get("projection")) not in (int,float)
                or not 0<=p["projection"]<200):
            errors.add("INVALID_FORECAST_ROW")
            continue
        identity = (key,str(p["player_id"]),p["stat"])
        if identity in seen:
            errors.add("DUPLICATE_FORECAST_IDENTITY")
            continue
        seen.add(identity)
        covered.add((key,p["team"],p["stat"]))
    expected = {(key,g.get(side),stat) for key,g in fixtures.items()
                for side in ("away_abbreviation","home_abbreviation") for stat in stats}
    if expected-covered:
        errors.add("UPCOMING_TEAM_OR_STAT_MISSING_AI")
    if set(fixtures)-{key for key,_,_ in covered}:
        errors.add("UPCOMING_MATCHUPS_MISSING_AI")
    return sorted(errors), oldest, len(seen)


def player_line_coverage(board,games,forecasts,archive,injuries,now):
    """Report coverage in both directions. A projection does not prove an offer."""
    from iphone_bot.nba_market_projection_join import MARKETS, pair, availability, player_key
    from iphone_bot.nba_standard_quote_archive import valid_quote, identity, validate_archive
    from iphone_bot.nba_prospective_comparisons import valid_comparison
    issues=set()
    output=[]
    day=now.astimezone(ET).date().isoformat()
    try:
        history=validate_archive(archive,day) if archive else {}
    except (ValueError,TypeError,KeyError):
        issues.add("INVALID_STANDARD_LINE_ARCHIVE")
        history={}
    for g in games:
        gid=str(g.get("id") or "")
        tip=parse_time(g.get("start"))
        if not gid or not tip or tip>now+dt.timedelta(hours=6) or g.get("game_state") in ("postponed","cancelled"):
            continue
        fixture=pair(g.get("game"))
        attempts=[a for a in board.get("attempts",[]) if isinstance(a,dict) and a.get("canonical_id")==gid
                  and parse_time(a.get("cutoff")) and dt.timedelta()<=tip-parse_time(a["cutoff"])<=dt.timedelta(minutes=15)]
        requested={k for a in attempts for k in a.get("requested_markets",[]) if k in MARKETS
                   and a.get("outcome") not in ("claimed","cutoff_or_handoff_changed_before_request")}
        partner=board.get("partner_coverage",{})
        receipt=partner.get("games",{}).get(gid,{})
        checked=parse_time(partner.get("checked_at"))
        queried=(partner.get("status")=="observed" and checked and checked<=now and
                 checked<tip and parse_time(receipt.get("start"))==tip)
        if queried:requested.update(MARKETS)
        by_market={m:set() for m in MARKETS}
        latest={}
        matched=set()
        for q in board.get("quotes",[]):
            if not isinstance(q,dict) or q.get("canonical_game_id")!=gid:continue
            capture=parse_time(q.get("captured_at"))
            if (not capture or capture>now or not valid_quote(q,capture) or pair(q["matchup"])!=fixture
                or not dt.timedelta()<=tip-parse_time(q["event_start"])<=dt.timedelta(minutes=15)):
                issues.add("INVALID_SLATE_QUOTE")
                continue
            if identity(q) not in history or parse_time(history[identity(q)]["archived_at"])>now:
                issues.add("BOARD_LINE_MISSING_ORIGINAL_RECEIPT")
            m=q["market_key"]
            label=player_key(q)
            if label in by_market[m]:issues.add("DUPLICATE_PLAYER_MARKET")
            by_market[m].add(label)
            latest[m]=max(capture,latest.get(m,capture))
            x=q.get("model_attachment")
            if isinstance(x,dict) and (stamp:=parse_time(x.get("attached_at"))) and stamp<=now and valid_comparison(q,stamp):
                matched.add((x["player_id"],x["team"],x["stat"]))
        for item in history.values():
            saved=item["quote"]
            if (saved["canonical_game_id"]==gid and parse_time(saved["event_start"])==tip
                    and player_key(saved) not in by_market[saved["market_key"]]):
                issues.add("ARCHIVED_PLAYER_MARKET_MISSING_FROM_BOARD")
        projected=set()
        for p in forecasts:
            if (not isinstance(p,dict) or p.get("is_pregame_prediction") is not True or p.get("line") is not None
                    or parse_time(p.get("start"))!=tip or not fixture or pair(p.get("game"))!=fixture
                    or p.get("team") not in (g.get("away_abbreviation"),g.get("home_abbreviation"))
                    or not p.get("player_id") or p.get("stat") not in MARKETS.values()
                    or not (stamp:=parse_time(p.get("captured_at"))) or stamp>now or stamp>=tip):
                continue
            if availability(injuries,p,tip,now)["status"]!="OUT":
                projected.add((str(p["player_id"]),p["team"],p["stat"]))
        due=tip-now<=dt.timedelta(minutes=30)
        settled=any(a.get("outcome")=="verified" for a in attempts)
        if (settled or due) and not projected:issues.add("PLAYER_FORECAST_DENOMINATOR_MISSING")
        markets={}
        for m,stat in MARKETS.items():
            count=len(by_market[m])
            receipts=[a for a in attempts if m in a.get("requested_markets",[]) and
                      a.get("outcome") in ("verified","no_verified_rows")]
            for a in receipts:
                saved=a.get("verified_rows_by_market",{}).get(m,0)
                returned=a.get("source_pairs_by_market",{}).get(m)
                if returned is not None and returned>saved:issues.add("STANDARD_PAIRS_WITHHELD_FOR_REVIEW")
                if saved>count:issues.add("SAVED_PLAYER_LINES_MISSING_FROM_BOARD")
            state=("saved" if count else "not_requested" if m not in requested else
                   "no_verified_lines" if receipts or queried else "request_unconfirmed")
            if (due or settled) and not count:issues.add("MISSING_STANDARD_MARKET_"+stat)
            if tip-now<=dt.timedelta(minutes=10) and count and tip-latest[m]>dt.timedelta(minutes=90):
                issues.add("NO_LATE_MARKET_CAPTURE_"+stat)
            markets[stat]=dict(state=state,lines=count,latest_capture=latest[m].isoformat() if count else None,
                projections_without_verified_match=sum(k[2]==stat for k in projected-matched))
        players={k[:2] for k in projected}
        output.append(dict(game_id=gid,game=g.get("game"),markets=markets,
            projected_players=len(players),players_without_verified_match=len(players-{k[:2] for k in matched}),
            players_with_saved_lines=len(set().union(*by_market.values())),
            late_refresh_attempted=any(a.get("late_refresh") for a in attempts) or
                any(tip-capture<=dt.timedelta(minutes=45) for capture in latest.values())))
    return dict(games=output,issues=sorted(issues),provider_board_complete=False,
                scope="Observed standard lines and verified player matches only. Missing projections or lines do not prove a provider omission.")


def deferred_standard_comparisons(games, unresolved, now):
    """Keep early quotes visible without calling them overdue before capture opens."""
    counts = [g.get("unresolved_quotes") for g in games]
    if type(unresolved) is not int or unresolved <= 0 or any(type(n) is not int or n < 0 for n in counts) or sum(counts) != unresolved:
        return 0
    deferred = 0
    for g, count in zip(games, counts):
        opening = parse_time(g.get("capture_window_opens_at"))
        if (count and g.get("status") == "WAITING_FOR_CAPTURE_WINDOW"
                and g.get("capture_window_open") is False and g.get("capture_due") is False
                and opening is not None and now < opening):
            deferred += count
    return deferred


def check(now,files):
    if now.tzinfo is None:raise ValueError("Timezone-aware current time required")
    now=now.astimezone(dt.timezone.utc)
    day=now.astimezone(ET).date().isoformat()
    def load(name):
        data=files.get(name)
        return data if isinstance(data,dict) else {}
    schedule=load("nba_schedule.json")
    games=[g for g in schedule.get("games",[]) if isinstance(g,dict)]
    todays=[g for g in games if g.get("date_eastern")==day]
    upcoming=[g for g in todays if (t:=parse_time(g.get("start"))) and t>=now]
    started=[g for g in todays if (t:=parse_time(g.get("start"))) and t<now]
    # During NBA tipoff, scoreboard/boxscore cannot be treated as just optional.
    raw_scoreboard_for_state=load("nba_scoreboard_independent.json")
    official_ids=load("official_nba_game_ids.json").get("games",[])
    player_feeds=(load("nba_player_tracking_independent.json"),load("live_player_tracking.json"))
    confirmed_pregame=[g for g in started if g.get("game_state") not in FINAL_STATES
                       and provider_confirms_pregame(g,raw_scoreboard_for_state,now,player_feeds,official_ids)]
    in_progress=[g for g in started if g.get("game_state") not in FINAL_STATES and g not in confirmed_pregame]
    scoreboard_seen=parse_time(raw_scoreboard_for_state.get("generated_at"))
    transition_games=[g["game"] for g in confirmed_pregame if scoreboard_seen and
                      (tip:=parse_time(g.get("start"))) and scoreboard_seen<tip]
    next_tip=min((parse_time(g.get("start")) for g in upcoming),default=None)
    inputs={
        "schedule":(schedule,"generated_at"),
        "ai_forecasts":(load("ai_projection_fallback.json"),"generated_at"),
        "scoreboard":(load("nba_scoreboard_independent.json"),"generated_at"),
        "prizepicks_lines":(load("prizepicks_site.json"),"generated_at"),
        "nightly_grades":(load("nightly_grade_health.json"),"checked_at")
    }
    components={}
    def add(name,state,reasons,age=None,required=True):
        components[name]={"state":state,"required":required,
                          "reasons":reasons,"age_minutes":age}
    def age_of(obj,stamp):
        t=parse_time(obj.get(stamp))
        if t is None:return None
        return round((now-t).total_seconds()/60,1)
    def common(name):
        obj,stamp=inputs[name]
        age=age_of(obj,stamp)
        if age is None:return age,["MISSING_OR_INVALID_TIMESTAMP"]
        if age< -5:return age,["FUTURE_TIMESTAMP_INVALID"]
        if age>MAX_AGE_MIN[name]:return age,["STALE_SOURCE"]
        return age,[]
    age,issues=common("schedule")
    if schedule.get("coverage_complete") is not True:
        issues.append("SCHEDULE_NOT_COMPLETE")
    if schedule.get("total_games")!=len(games):
        issues.append("SCHEDULE_COUNT_MISMATCH")
    reference=load("verified_official_nba_fixtures.json")
    expected=(reference.get("official_expected_daily_counts") or {}).get(day)
    if isinstance(expected,int) and len(todays)!=expected:
        issues.append("OFFICIAL_NBA_SLATE_COUNT_MISMATCH")
    if isinstance(expected,int):
        official_keys={(g.get("away_abbreviation"),g.get("home_abbreviation"))
                       for g in reference.get("fixtures",[])
                       if g.get("date_eastern")==day}
        known_keys={(g.get("away_abbreviation"),g.get("home_abbreviation"))
                    for g in todays}
        if not official_keys.issubset(known_keys):
            issues.append("OFFICIAL_NBA_MATCHUP_MISSING")
    # The verified season evidence below is also required before a zero-game
    # day may be accepted. Empty daily source data alone is never proof.
    # Published season is known long before betting lines appear. A missing
    # known fixture must fail production even if the provider lists no props.
    calendar=load("nba_schedule_horizon_audit.json")
    calendar_age=age_of(calendar,"checked_at")
    calendar_issues=[]
    if calendar.get("status")!="READY":
        calendar_issues.append("FULL_SEASON_CALENDAR_NOT_VERIFIED")
    if calendar_age is None or calendar_age< -5 or calendar_age>480:
        calendar_issues.append("SEASON_HORIZON_AUDIT_STALE")
    if calendar.get("season_fixed_games",0)<900:
        calendar_issues.append("SEASON_ARCHIVE_INCOMPLETE")
    horizon=calendar.get("next_14_days")
    if not isinstance(horizon,list) or len(horizon)!=14 or not horizon or horizon[0].get("date_eastern")!=day:
        calendar_issues.append("SEASON_HORIZON_WRONG_DATE_OR_LENGTH")
    current=calendar.get("next_two_days_reconciliation")
    if not isinstance(current,dict) or day not in current:
        calendar_issues.append("SEASON_DAILY_RECONCILIATION_UNAVAILABLE")
    elif current[day].get("missing"):
        calendar_issues.append("KNOWN_TODAY_GAMES_MISSING")
    add("season_calendar","READY" if not calendar_issues else "BLOCKED",
        calendar_issues,calendar_age,required=True)
    empty_day_verified=False
    if not todays:
        season=load("nba_season_schedule_2026_27.json")
        season_games=season.get("games")
        reconciliation=current.get(day,{}) if isinstance(current,dict) else {}
        calendar_today=horizon[0] if isinstance(horizon,list) and horizon and isinstance(horizon[0],dict) else {}
        daily_counts=season.get("daily_counts")
        dates=schedule.get("dates_eastern")
        empty_day_verified=bool(
            not issues and not calendar_issues
            and isinstance(dates,list) and day in dates
            and calendar_today.get("date_eastern")==day
            and type(calendar_today.get("known_games")) is int and calendar_today["known_games"]==0
            and calendar_today.get("games")==[]
            and isinstance(reconciliation,dict)
            and type(reconciliation.get("season_fixed_games")) is int and reconciliation["season_fixed_games"]==0
            and type(reconciliation.get("daily_games")) is int and reconciliation["daily_games"]==0
            and reconciliation.get("missing")==[]
            and season.get("status")=="VERIFIED_PUBLISHED_NBA_2026_27_SEASON_BASELINE"
            and season.get("coverage")=="PUBLISHED_FIXED_REGULAR_SEASON_GAMES_ONLY"
            and season.get("season")==calendar.get("season")
            and isinstance(season.get("first_day"),str) and isinstance(season.get("last_day"),str)
            and season["first_day"]<=day<=season["last_day"]
            and isinstance(season_games,list) and len(season_games)>=900
            and len(season_games)==season.get("total_games")==calendar.get("season_fixed_games")
            and all(isinstance(g,dict) and isinstance(g.get("date_eastern"),str)
                    and season["first_day"]<=g["date_eastern"]<=season["last_day"]
                    and g.get("date_eastern")!=day and isinstance(g.get("id"),str)
                    and g["id"].isascii() and g["id"].isdecimal() for g in season_games)
            and len({g["id"] for g in season_games})==len(season_games)
            and isinstance(daily_counts,dict) and daily_counts.get(day,0)==0)
        if not empty_day_verified:
            issues.append("NO_TODAY_GAMES_IN_SCHEDULE")
    add("schedule","READY" if not issues else "BLOCKED",issues,age)
    components["schedule"]["verified_no_game_day"]=empty_day_verified

    # Retain the already verified, date-specific empty-slate proof across the
    # Eastern midnight rollover. Never interpret a missing feed as no games.
    yesterday=(now.astimezone(ET).date()-dt.timedelta(days=1)).isoformat()
    no_game_dates={}
    for source in (load("nba/verified_historical_no_game_days.json"),
                   load("previous_readiness")):
        receipts=source.get("verified_no_game_dates", {})
        if isinstance(receipts,dict):
            for key, value in receipts.items():
                if key==yesterday and isinstance(value,dict):
                    no_game_dates[key]=value
    if empty_day_verified:
        no_game_dates[day]=dict(date_eastern=day,checked_at=now.isoformat(),
                               season=season["season"],season_fixed_games=len(season_games),
                               known_games=0,daily_games=0,verified_no_game_day=True)

    ai=inputs["ai_forecasts"][0]
    age,issues=common("ai_forecasts")
    preds=ai.get("predictions",[])
    if ai.get("status")!="PREGAME_PROJECTIONS_NO_LINES" or not isinstance(preds,list) or not preds:
        issues.append("NO_VALID_AI_FORECAST_BOARD")
        preds=[]
    row_errors,oldest,verified=forecast_evidence(preds,upcoming,now)
    issues.extend(row_errors)
    oldest_age=round((now-oldest).total_seconds()/60,1) if oldest else None
    artifact_age=age
    if oldest_age is not None and age is not None:
        age=max(age,oldest_age)
    if schedule.get("coverage_complete") is not True:issues.append("SCHEDULE_DEPENDENCY_NOT_READY")
    add("ai_forecasts","READY" if not issues else "BLOCKED",issues,age,
        required=bool(upcoming))
    components["ai_forecasts"].update(artifact_generated_at=ai.get("generated_at"),
        artifact_age_minutes=artifact_age, oldest_upcoming_capture=oldest.isoformat() if oldest else None,
        oldest_row_age_minutes=oldest_age, verified_upcoming_rows=verified)

    pp=inputs["prizepicks_lines"][0]
    age,issues=common("prizepicks_lines")
    if pp.get("status") not in PP_STATUSES:
        issues.append("NO_VALID_PRIZEPICKS_PROVIDER_DATA")
    offers=pp.get("board_offers")
    if not isinstance(offers,list) or not offers:
        issues.append("NO_OBSERVED_PRIZEPICKS_LINES")
        offers=[]
    if pp.get("complete_provider_board") is not True or pp.get("partial_board") is True:
        issues.append("PARTIAL_PRIZEPICKS_PROVIDER_COVERAGE")
    if pp.get("complete_provider_board") is True and pp.get("board_coverage_scope")!="NBA_ACTIVE_STANDARD_TIER_ONLY":
        issues.append("STANDARD_ONLY_PROVIDER_SCOPE_UNVERIFIED")
    live_offers=[p for p in offers if isinstance(p,dict) and not p.get("is_demo") and
                 (t:=parse_time(p.get("starts_at"))) and t>now]
    if upcoming and not live_offers:issues.append("NO_UPCOMING_REAL_PROVIDER_LINES")
    # A board can be fresh and nonempty while an entire scheduled matchup has
    # zero actual standard lines. Never let one game's offers mask another.
    live_games={p.get("game") for p in live_offers if
                p.get("more_tier") in (None,"standard") and
                p.get("less_tier") in (None,"standard")}
    missing_provider_games=sorted({g.get("game") for g in upcoming
                                   if g.get("game") not in live_games})
    if missing_provider_games:
        issues.append("UPCOMING_MATCHUPS_WITHOUT_STANDARD_PROVIDER_LINES")
    add("prizepicks_lines","READY" if not issues else "DEGRADED",issues,age,
        required=bool(upcoming))

    # Gradeability is defined by what the unified app ACTUALLY publishes:
    # authentic, immutable pretip standard-line picks. Raw sportsbook quotes
    # without safe models remain diagnostic only and never become picks.
    capture=load("tonight_capture_gradeability.json")
    capture_age=age_of(capture,"checked_at")
    capture_issues=[]
    coverage_issues=[]
    summary=capture.get("summary") if isinstance(capture.get("summary"),dict) else {}
    if capture.get("game_date_eastern")!=day:
        capture_issues.append("CAPTURE_REPORT_WRONG_SLATE_DATE")
    if capture_age is None or capture_age< -5 or capture_age>90:
        capture_issues.append("CAPTURE_REPORT_STALE")
    if upcoming:
        if capture.get("status") not in ("CAPTURE_VERIFIED","CAPTURE_INCOMPLETE"):
            capture_issues.append("CAPTURE_INPUTS_NOT_VERIFIED")
        # Incomplete source-to-model coverage is different from invalid or
        # missing grades for already published model picks.
        allowed_raw_gap="STANDARD_MARKETS_WITHOUT_FROZEN_MODEL"
        rows=capture.get("games")
        if not isinstance(rows,list) or len(rows)!=len(todays):
            capture_issues.append("CAPTURE_PER_GAME_RECONCILIATION_UNAVAILABLE")
        else:
            expected_games={g.get("game") for g in todays}
            reported_games=[r.get("game") for r in rows if isinstance(r,dict)]
            if set(reported_games)!=expected_games or len(reported_games)!=len(rows):
                capture_issues.append("CAPTURE_GAME_IDENTITY_MISMATCH")
            for row in rows:
                if not isinstance(row,dict) or not isinstance(row.get("issues"),list):
                    capture_issues.append("CAPTURE_GAME_RECORD_INVALID")
                    continue
                if any(issue!=allowed_raw_gap for issue in row["issues"]):
                    capture_issues.append("REQUIRED_PREGAME_PICK_ARTIFACT_MISSING")
        if summary.get("schedule_games")!=len(todays):
            capture_issues.append("CAPTURE_SCHEDULE_COUNT_MISMATCH")
        if summary.get("games_with_saved_source_quotes",0)<len(upcoming):
            capture_issues.append("UPCOMING_GAMES_WITHOUT_FROZEN_QUOTES")
        if summary.get("games_with_frozen_ai",0)<len(upcoming):
            capture_issues.append("UPCOMING_GAMES_WITHOUT_FROZEN_AI")
        if summary.get("games_with_line_backed_models",0)<len(upcoming):
            capture_issues.append("UPCOMING_GAMES_WITHOUT_GRADEABLE_SAVED_PICKS")
        missing=summary.get("total_standard_markets_without_frozen_model")
        fallback=summary.get("total_missing_primary_with_separate_research_receipt")
        no_ai=summary.get("total_missing_primary_without_any_ai_receipt")
        if any(type(x) is not int or x<0 for x in (missing,fallback,no_ai)) or missing!=fallback+no_ai:
            capture_issues.append("CAPTURE_RECONCILIATION_INCONSISTENT")
        elif missing>0:
            coverage_issues.append("STANDARD_QUOTES_WITHOUT_PRIMARY_FROZEN_MODEL")
        if summary.get("total_standard_source_quotes",0)==0:
            capture_issues.append("NO_ARCHIVED_STANDARD_QUOTES")
        if summary.get("total_line_backed",0)<len(upcoming):
            capture_issues.append("NO_GRADEABLE_FROZEN_PICKS_FOR_EVERY_UPCOMING_GAME")
    add("pregame_capture","READY" if not capture_issues else "DEGRADED",
        list(dict.fromkeys(capture_issues)),capture_age,required=bool(upcoming))
    add("unmodeled_provider_market_coverage",
        "READY" if not coverage_issues else "DEGRADED",
        coverage_issues,capture_age,required=False)
    current=capture.get("current_upcoming_coverage")
    current_issues=[]
    if upcoming:
        if not isinstance(current,dict) or current.get("status") not in ("COMPLETE","INCOMPLETE"):
            current_issues.append("CURRENT_STANDARD_MODEL_COVERAGE_UNVERIFIED")
        else:
            missing=current.get("missing_primary_offers")
            rows=current.get("games")
            # Report timestamps may use equivalent +00:00 versus Z syntax.
            def identity(game):
                return (game.get("game"),parse_time(game.get("start")))
            expected={identity(g) for g in upcoming}
            actual={identity(g) for g in rows if isinstance(g,dict)} if isinstance(rows,list) else set()
            valid_counts=isinstance(rows,list) and all(isinstance(g,dict) and all(
                type(g.get(k)) is int and g[k]>=0 for k in
                ("verified_current_offers","matched_primary_offers","missing_primary_offers")) and
                g["verified_current_offers"]==g["matched_primary_offers"]+g["missing_primary_offers"]
                for g in rows)
            if (type(missing) is not int or missing<0 or actual!=expected or not valid_counts or
                missing!=sum(g["missing_primary_offers"] for g in rows)):
                current_issues.append("CURRENT_STANDARD_MODEL_COVERAGE_INVALID")
            elif missing>0:
                current_issues.append("CURRENT_STANDARD_OFFERS_WITHOUT_PRIMARY_MODEL")
            if current.get("issues") or current.get("status")!="COMPLETE":
                current_issues.append("CURRENT_STANDARD_MODEL_COVERAGE_INCOMPLETE")
        if capture_age is None or capture_age< -5 or capture_age>90:
            current_issues.append("CURRENT_STANDARD_MODEL_COVERAGE_STALE")
    add("current_primary_model_coverage","DEGRADED" if current_issues else "READY",
        current_issues,capture_age,required=bool(upcoming))
    # This is the actual grade/void pipeline health of EVERY advertised pick.
    settled=load("dames-picks/published_pick_settlement.json")
    settlement_age=age_of(settled,"checked_at")
    settlement_issues=[]
    if settlement_age is None or settlement_age< -5 or settlement_age>65:
        settlement_issues.append("PUBLISHED_GRADEABILITY_AUDIT_STALE")
    if settled.get("status")!="READY":
        settlement_issues.append("PUBLISHED_FROZEN_PICKS_NOT_GRADEABLE")
    counts=settled.get("counts") if isinstance(settled.get("counts"),dict) else {}
    if not isinstance(counts.get("frozen_picks"),int) or counts["frozen_picks"]<1:
        settlement_issues.append("NO_VERIFIED_PUBLISHED_FROZEN_PICKS")
    add("published_pick_settlement","READY" if not settlement_issues else "DEGRADED",
        settlement_issues,settlement_age,required=True)

    # A fresh raw provider board and AI-only projections do NOT mean that
    # actual live prop cards were published. No recommendations may be inferred.
    published=load("data.json")
    comparisons=load("ai_comparisons.json")
    published_picks=published.get("picks")
    paired=comparisons.get("comparisons")
    picks_count=len(published_picks) if isinstance(published_picks,list) else 0
    pairs_count=len(paired) if isinstance(paired,list) else 0
    pick_latest=max((t for t in (
        parse_time(published.get("updated_at")),
        parse_time(comparisons.get("generated_at"))) if t is not None),default=None)
    pick_age=round((now-pick_latest).total_seconds()/60,1) if pick_latest else None
    pick_issues=[]
    if picks_count+pairs_count==0:
        pick_issues.append("NO_PUBLISHED_PROJECTION_VS_LINE_CARDS")
    if pick_age is None or pick_age>120 or pick_age< -5:
        pick_issues.append("PUBLISHED_PICK_BOARD_STALE")
    if published.get("slate_events_checked")==0 and upcoming:
        pick_issues.append("NO_PROVIDER_EVENTS_CHECKED")
    if published.get("market_coverage_limited") is True:
        pick_issues.append("SAVED_SPORTSBOOK_MARKET_COVERAGE_LIMITED")
    # Legacy American-odds sportsbook cards are optional for the
    # PrizePicks-first dashboard. They remain separately audited and visibly
    # degraded, but must not be confused with the authenticated pick'em board.
    # The actual PrizePicks cards are independently required and verified by
    # the public_browser gate, including real standard lines and model chances.
    add("published_pick_cards","READY" if not pick_issues else "DEGRADED",
        pick_issues,pick_age,required=False)

    # Distinguish the newly published PrizePicks research-only dashboard fallback
    # from the legacy paid sportsbook market card readiness above.
    # Snapshot existence is NOT proof a browser deployed or rendered the cards.
    quick=load("ai_prizepicks_quick_join_health.json")
    quick_age=age_of(quick,"generated_at")
    quick_issues=[]
    if quick.get("status")!="FRESH_RESEARCH_ONLY_PRIZEPICKS_AI_COMPARISONS" or quick.get("research_only") is not True:
        quick_issues.append("NO_PUBLISHED_VERIFIED_PP_RESEARCH_JOIN")
    if quick_age is None or quick_age< -5 or quick_age>90:
        quick_issues.append("PP_RESEARCH_JOIN_STALE")
    if (t:=parse_time(quick.get("provider_generated_at"))) is None or not 0<=(now-t).total_seconds()<=90*60:
        quick_issues.append("PP_RESEARCH_PROVIDER_SOURCE_STALE")
    if not isinstance(quick.get("offers_matched"),int) or quick.get("offers_matched",0)<=0:
        quick_issues.append("NO_MATCHED_PP_RESEARCH_OFFERS")
    match_counts=quick.get("matched_by_game") or {}
    if not isinstance(match_counts,dict):
        match_counts={}
    if upcoming and any(match_counts.get(g.get("game"),0)<=0 for g in upcoming):
        quick_issues.append("UPCOMING_GAMES_WITHOUT_PP_RESEARCH_MATCHES")
    html=files.get("dashboard_html", "")
    if not isinstance(html,str) or 'fetchJSON("ai_prizepicks_quick_join.json")' not in html or "verifiedPublishedPrizePicksJoins(" not in html:
        quick_issues.append("DASHBOARD_PP_JOIN_HANDOFF_NOT_PRESENT")
    if quick.get("partial_provider_board") is True or quick.get("source_coverage_complete") is not True:
        quick_issues.append("PP_RESEARCH_SOURCE_PARTIAL")
    add("prizepicks_research_cards","READY" if not quick_issues else "DEGRADED",
        quick_issues,quick_age,required=False)

    # The only user-facing app is /dames-picks/. Legacy docs/index.html
    # redirects and its old #ai-board probe cannot certify that NBA+NFL
    # renders successfully. Keep current slate quote/freeze checks separate.
    browser=load("dames-picks/browser_readiness.json")
    browser_age=age_of(browser,"checked_at")
    browser_issues=[]
    if browser.get("status")!="READY" or browser.get("browser_render_verified") is not True:
        browser_issues.append("UNIFIED_BROWSER_NOT_VERIFIED")
    if browser_age is None or browser_age< -5 or browser_age>90:
        browser_issues.append("UNIFIED_BROWSER_PROBE_STALE")
    if not str(browser.get("site_url","")).rstrip("/").endswith("/Sports-Bot/dames-picks"):
        browser_issues.append("PUBLIC_SITE_NOT_UNIFIED_APP")
    if "NBA + NFL" not in str(browser.get("app_title","")):
        browser_issues.append("UNIFIED_APP_TITLE_MISSING")
    for sport in ("NBA","NFL"):
        observation=browser.get(sport)
        if not isinstance(observation,dict):
            browser_issues.append(sport+"_PUBLIC_FEED_UNVERIFIED")
            continue
        if observation.get("selected")!=sport or observation.get("loaded") is not True:
            browser_issues.append(sport+"_PUBLIC_FEED_NOT_LOADED")
        if not isinstance(observation.get("rows"),int) or observation["rows"]<1:
            browser_issues.append(sport+"_NO_SAVED_PROPS_RENDERED")
        if not isinstance(observation.get("rendered"),int) or observation["rendered"]<1:
            browser_issues.append(sport+"_PUBLIC_CARDS_NOT_RENDERED")
        if sport=="NFL" and any("NFL feed partially loaded" in str(err) or
                              "NFL export unavailable" in str(err) for err in observation.get("errors",[])):
            browser_issues.append("NFL_PUBLIC_EXPORT_PARTIAL")
    add("public_browser","READY" if not browser_issues else "DEGRADED",
        browser_issues,browser_age,required=bool(todays))

    raw_scoreboard=inputs["scoreboard"][0]
    from iphone_bot.refresh_independent_scoreboard import supplement_partial_scoreboard
    sb=supplement_partial_scoreboard(raw_scoreboard,load("nba_player_tracking_independent.json"),now)
    age,issues=common("scoreboard")
    if not isinstance(sb.get("games"),list) or not sb.get("games"):
        issues.append("NO_SCOREBOARD_GAMES")
    def canonical_team(value):
        return {"WSH":"WAS", "GS":"GSW", "NY":"NYK", "NO":"NOP", "SA":"SAS", "UTAH":"UTA"}.get(value,value)
    scoreboard_keys={(g.get("date_eastern"),canonical_team(g.get("away_abbreviation")),canonical_team(g.get("home_abbreviation")))
                     for g in (sb.get("games") or []) if isinstance(g,dict)}
    scheduled_keys={(g.get("date_eastern"),canonical_team(g.get("away_abbreviation")),canonical_team(g.get("home_abbreviation")))
                    for g in todays}
    from iphone_bot.refresh_independent_scoreboard import observation_day
    observed_day = observation_day(sb, now).isoformat()
    carried_games = [g for g in (sb.get("games") or []) if isinstance(g, dict)
                     and observed_day != day and g.get("date_eastern") == observed_day
                     and g.get("game_state") == "in" and g.get("game")]
    scoreboard_waiting = bool(
        scheduled_keys-scoreboard_keys and carried_games and not issues
        and sb.get("is_live_score_source") is True
        and components["schedule"]["state"] == "READY"
        and len(upcoming) == len(todays)
        and next_tip and next_tip - now > CAPTURE_WINDOW
        and sb.get("dates_eastern") == [observed_day])
    if scheduled_keys-scoreboard_keys and not scoreboard_waiting:
        issues.append("SCOREBOARD_MISSING_SCHEDULED_MATCHUPS")
    score_live_games = in_progress + carried_games
    if score_live_games and sb.get("is_live_score_source") is not True:
        issues.append("SCHEDULE_FALLBACK_NOT_LIVE_SCORES")
    if score_live_games:
        observed={(g.get("date_eastern"),g.get("game")):g for g in sb.get("games",[]) if isinstance(g,dict)}
        for g in score_live_games:
            v=observed.get((g.get("date_eastern"),g.get("game")),{})
            if v.get("home_score") is None or v.get("away_score") is None:
                issues.append("IN_PROGRESS_GAME_MISSING_LIVE_SCORE")
                break
    add("scoreboard","BLOCKED" if issues else "WAITING" if scoreboard_waiting else "READY",
        list(dict.fromkeys(issues)) or (["WAITING_FOR_NEW_SLATE_AFTER_LIVE_CARRYOVER"] if scoreboard_waiting else []),age,
        required=bool(todays or score_live_games))
    components["scoreboard"].update(upstream_error=raw_scoreboard.get("error"),
                                   supplemental_official_scores=sb.get("supplemented_score_count",0),
                                   verified_tip_transition_games=transition_games)

    live=load("nba_player_tracking_independent.json")
    fallback=load("live_player_tracking.json")
    live_age=age_of(live,"captured_at")
    active=bool(score_live_games)
    live_issues=[]
    if active:
        tracked=set()
        valid_source=False
        fresh_source=False
        if live.get("status") in ("OBSERVED_NBA_LIVEDATA_PLAYER_BOXSCORES",
                                  "PARTIAL_NBA_PLAYER_BOXSCORES"):
            valid_source=True
            if live_age is not None and -5<=live_age<=30:
                fresh_source=True
                tracked.update(g.get("game") for g in live.get("games",[]) if isinstance(g,dict))
        fallback_age=age_of(fallback,"captured_at")
        if (fallback.get("status")=="OBSERVED_ESPN_LIVE_BOX_SCORES_SERVER_FALLBACK"
                and fallback.get("date_eastern")==day
                and fallback.get("player_totals_are_observations") is True):
            valid_source=True
            if fallback_age is not None and 0<=fallback_age<=5:
                fresh_source=True
                for game in fallback.get("games",[]):
                    if not isinstance(game,dict):continue
                    observed=parse_time(game.get("observed_at"))
                    seconds=(now-observed).total_seconds() if observed else None
                    if (game.get("state") in ("in","post") and game.get("stale") is False
                            and str(game.get("event_id","")).isdecimal()
                            and isinstance(game.get("player_rows"),list) and game["player_rows"]
                            and seconds is not None and 0<=seconds<=300):
                        tracked.add(game.get("game"))
                live_age=min(live_age,fallback_age) if live_age is not None else fallback_age
        if not valid_source:live_issues.append("NO_VERIFIED_LIVE_PLAYER_FEED")
        if not fresh_source:live_issues.append("LIVE_PLAYER_DATA_STALE_OR_MISSING")
        if {g.get("game") for g in score_live_games}-tracked:
            live_issues.append("ACTIVE_GAMES_MISSING_PLAYER_TOTALS")
    add("live_player_stats","READY" if not live_issues else "BLOCKED",live_issues,live_age,
        required=active)

    health=inputs["nightly_grades"][0]
    age,issues=common("nightly_grades")
    yesterday=(now.astimezone(ET).date()-dt.timedelta(days=1)).isoformat()
    if health.get("game_date_eastern")!=yesterday:
        issues.append("WRONG_GRADING_DATE")
    if health.get("prizepicks_overdue",0)>0 or health.get("paper_overdue",0)>0:
        issues.append("OVERDUE_GRADING")
    evidence = None
    if "nba_odds_github_board.json" in files and health.get("capture_missing") is True:
        from iphone_bot.shared_nightly_evidence import verify, verify_no_game
        try:
            if yesterday in no_game_dates:
                try:
                    evidence = verify_no_game(files, yesterday, now, no_game_dates[yesterday])
                except (KeyError, ValueError, TypeError, AttributeError, IndexError, OverflowError):
                    # A later verified fixture may contradict an earlier empty
                    # schedule. Require normal complete game evidence instead.
                    evidence = None
            if evidence is None:
                evidence = verify(files, yesterday, now)
        except (KeyError, ValueError, TypeError, AttributeError, IndexError, OverflowError):
            issues.append("SHARED_NIGHTLY_EVIDENCE_UNVERIFIED")
    elif health.get("capture_missing") is True:
        issues.append("PREVIOUS_DAY_MISSING_PAPER_AND_PRIZEPICKS_CAPTURES")
    if health.get("ai_forecasts_ungraded") not in (None,0):
        issues.append("PREVIOUS_DAY_AI_GRADING_INCOMPLETE")
    if health.get("ai_forecast_accuracy_status")=="AI_FORECAST_GRADE_REPORT_NOT_PUBLISHED_FOR_DAY":
        issues.append("MISSING_PREVIOUS_DAY_AI_GRADE_REPORT")
    add("nightly_grades","READY" if not issues else "DEGRADED",issues,age)
    if evidence:
        components["nightly_grades"]["shared_evidence"] = evidence
    shared = None
    legacy_source_diagnostics = {}
    if "nba_odds_github_board.json" in files:
        # The app and automatic collector use this published board. Preserve
        # historical-provider diagnostics without treating their retired feed
        # timestamps as evidence that the current collection path is broken.
        shared = check_shared_source(load("nba_odds_github_board.json"), {**schedule, "games": todays},
                                     load("automatic_line_coverage.json"), now, inputs=files)
        for name in ("prizepicks_lines", "pregame_capture", "current_primary_model_coverage",
                     "unmodeled_provider_market_coverage", "published_pick_cards", "prizepicks_research_cards"):
            legacy_source_diagnostics[name] = components.pop(name)
        source_state = ("BLOCKED" if shared["errors"] else "DEGRADED" if shared["missing_due_games"]
                        else "WAITING" if shared["waiting_games"] else "READY")
        source_issues = shared["errors"] + (["DUE_SHARED_STANDARD_CAPTURES_MISSING"] if shared["missing_due_games"] else [])
        if shared["waiting_games"]:
            source_issues.append("SCHEDULED_CAPTURE_NOT_YET_DUE")
        add("prizepicks_lines", source_state, source_issues,
            age_of({"at": shared.get("observed_at")}, "at"), required=bool(upcoming))
        components["prizepicks_lines"]["source"] = "nba_odds_github_board.json"
        components["prizepicks_lines"]["provider_board_complete"] = False
        try:
            archive=load("ai_no_line_pregame_archive.json")
            coverage=player_line_coverage(load("nba_odds_github_board.json"),todays,
                preds+archive.get("predictions",[])+archive.get("prediction_versions",[]),
                load(f"nba/standard-quotes/{day}.json"),load("injury_context.json"),now)
        except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
            coverage={"games":[],"issues":["PLAYER_COVERAGE_UNVERIFIED"],"provider_board_complete":False}
        faults=coverage["issues"]
        add("player_market_capture","DEGRADED" if faults else "WAITING" if shared["waiting_games"] else "READY",
            faults,None,required=bool(coverage["games"] or faults))
        components["player_market_capture"].update(coverage)
        partial=any(m["projections_without_verified_match"] for g in coverage["games"] for m in g["markets"].values())
        components["player_market_capture"]["projection_coverage"]=(
            "PARTIAL" if partial else "OBSERVED_MATCHES_ONLY" if coverage["games"] else "UNVERIFIED")
        archive_missing = [g for g in shared["games"] if g["source_quotes"] and not g["original_pretip_archive_proof"]]
        capture_state = "BLOCKED" if shared["errors"] else "DEGRADED" if archive_missing else source_state
        add("pregame_capture", capture_state,
            shared["errors"] + (["CURRENT_SOURCE_ARCHIVE_PROOF_MISSING"] if archive_missing else source_issues),
            capture_age, required=bool(upcoming))
        count, modeled = shared["source_quotes"], shared["frozen_research_comparisons"]
        excluded = shared.get("verified_history_exclusions", 0)
        unresolved = count - modeled - excluded
        proof_errors = []
        older_verified = 0
        saved_only_verified = 0
        if modeled and "comparison_archive" in files:
            from iphone_bot import nba_prospective_comparisons as models
            from iphone_bot import nba_standard_quote_archive as source
            from iphone_bot.nba_market_projection_join import reviewed_match
            try:
                frozen = models.validate_archive(files["comparison_archive"])
                originals = source.validate_archive(load(f"nba/standard-quotes/{day}.json"),day)
                ids = {g["game_id"] for g in shared["games"]}
                saved_only_ids = {uid for g in shared["games"] for uid in g.get("saved_only_quote_ids", [])}
                checked = set()
                for q in load("nba_odds_github_board.json")["quotes"]:
                    if q["canonical_game_id"] not in ids or not q.get("model_attachment"):
                        continue
                    key = models.identity(q)
                    saved = frozen[key]
                    first=saved["quote"]
                    # A later observation of the exact same threshold is distinct
                    # evidence. Grading still uses only the first frozen comparison.
                    if (key in checked or parse_time(saved["frozen_at"]) > now or
                            (first != q and ((first["source"]==q["source"] and first["event_id"]!=q["event_id"]) or
                             parse_time(first["captured_at"])>=parse_time(q["captured_at"])))):
                        raise ValueError("conflicting or unverified pregame archive")
                    for receipt in (first,q):
                        original=originals[source.identity(receipt)]
                        if (parse_time(original["archived_at"]) > now or (original["quote"] != receipt and
                                not (reviewed_match(receipt) and original["quote"] ==
                                     {k:v for k,v in receipt.items() if k != "model_attachment"}))):
                            raise ValueError("unverified pregame observation")
                    # Validate all retained receipts above, including older ones.
                    # Only current captures contribute to the modeled denominator.
                    checked.add(key)
                    if not current_capture(q, now):
                        older_verified += 1
                    elif source.identity(q) in saved_only_ids:
                        saved_only_verified += 1
                if len(checked) - older_verified - saved_only_verified != modeled:
                    raise ValueError("missing frozen evidence")
            except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
                proof_errors.append("CURRENT_COMPARISON_ARCHIVE_UNVERIFIED")
        # Verify a real frozen model for each covered fixture even when
        # every remaining quote has a documented minimum-history exclusion.
        deferred_unresolved = deferred_standard_comparisons(shared["games"], unresolved, now)
        gap = unresolved != deferred_unresolved or any(
            g["source_quotes"] and not g["frozen_research_comparisons"] for g in shared["games"])
        model_state = ("BLOCKED" if shared["errors"] or proof_errors else "DEGRADED" if gap
                       else "WAITING" if deferred_unresolved or (not count and shared["waiting_games"]) else "READY")
        add("current_standard_model_comparisons", model_state,
            shared["errors"] + proof_errors + (["STANDARD_QUOTES_WITHOUT_FROZEN_MODEL_COMPARISON"] if gap else
                                ["WAITING_FOR_COMPARISON_CAPTURE_WINDOW"] if deferred_unresolved else
                                ["WAITING_FOR_SOURCE_QUOTES"] if model_state == "WAITING" else []),
            required=bool(upcoming))
        components["current_standard_model_comparisons"].update(
            source_quotes=count, frozen_research_comparisons=modeled,
            older_verified_comparisons=older_verified if not proof_errors else None,
            saved_only_verified_comparisons=saved_only_verified if not proof_errors else None,
            retained_saved_only_quotes=shared.get("retained_saved_only_quotes", 0),
            reviewed_after_capture=shared.get("reviewed_after_capture",0),
            quotes_without_forecast=count-modeled, verified_history_exclusions=excluded,
            eligible_quotes=count-excluded, unresolved_quotes=unresolved,
            deferred_unresolved_quotes=deferred_unresolved,
            calibrated_probability_verified=False, scope="Exact saved research comparisons; not certified primary picks.")
    blocked=[name for name,x in components.items() if x["required"] and x["state"]=="BLOCKED"]
    degraded=[name for name,x in components.items() if x["required"] and x["state"]=="DEGRADED"]
    waiting=[name for name,x in components.items() if x["required"] and x["state"]=="WAITING"]
    overall="BLOCKED" if blocked else "DEGRADED" if degraded else "WAITING_FOR_CAPTURE" if waiting else "READY"
    return {
       "checked_at":now.isoformat(),"game_date_eastern":day,
       "status":overall,
       "operationally_ready":overall=="READY",
       "ready_for_trustworthy_picks":overall=="READY" and shared is None,
       "primary_pick_certification":("NOT_CERTIFIED_SHARED_RESEARCH" if shared is not None
                                      else "LEGACY_PRIMARY_GATES_APPLY"),
       "readiness_is_not_model_accuracy":True,
       "today_schedule_games":len(todays),"upcoming_games":len(upcoming),
       "verified_no_game_dates":no_game_dates,
       "started_not_marked_final":len(in_progress),
       "next_tip_at":next_tip.isoformat() if next_tip else None,
       "components":components,"blocking_components":blocked,
       "degraded_components":degraded,
       "waiting_components":waiting,
       "active_standard_source":shared,
       "legacy_source_diagnostics":legacy_source_diagnostics,
       "required_checks":sum(x["required"] for x in components.values()),
       "passing_required_checks":sum(x["required"] and x["state"]=="READY" for x in components.values()),
       "note":"Provider completeness, projection freshness, live score freshness, and grading health are independently checked. No guarantee of zero downtime, sportsbook coverage, predictive win rate, or actual API credit balance."
    }

def main():
    names=["nba_schedule.json","ai_projection_fallback.json",
           "nba_scoreboard_independent.json","prizepicks_site.json",
           "nightly_grade_health.json","nba_player_tracking_independent.json","live_player_tracking.json",
           "data.json","ai_comparisons.json","verified_official_nba_fixtures.json",
           "ai_prizepicks_quick_join_health.json",
           "tonight_capture_gradeability.json","dames-picks/browser_readiness.json",
           "dames-picks/published_pick_settlement.json",
           "nba_schedule_horizon_audit.json"]
    names.extend(["nba_odds_github_board.json", "automatic_line_coverage.json", "injury_context.json"])
    now = dt.datetime.now(dt.timezone.utc)
    names.extend(["current_form.json","ai_projection_form_evidence.json","ai_no_line_pregame_archive.json",
                  "verified_nba_roster_departures.json",f"nba/standard-quotes/{now.astimezone(ET).date()}.json"])
    yesterday = (now.astimezone(ET).date()-dt.timedelta(days=1)).isoformat()
    names.extend(["production_grading_reconciliation.json","official_nba_game_ids.json",
                  "nba_season_schedule_2026_27.json",
                  "nba/verified_historical_no_game_days.json",
                  "nba/verified_historical_start_revisions.json",
                  "nba_prospective_comparison_audit.json","verified_final_player_cache.json",
                  f"nba/standard-quotes/{yesterday}.json"])
    inputs={}
    try:
        inputs["comparison_archive"]=json.loads((ROOT/"data/nba/research/exact_line_model_comparisons.json").read_text())
    except (OSError, ValueError):
        inputs["comparison_archive"]={}
    for name in names:
        path=ROOT/"docs"/name
        try:
            inputs[name]=json.loads(path.read_text()) if path.exists() else {}
        except (OSError,ValueError):
            inputs[name]={}
    try:
        inputs["dashboard_html"]=(ROOT/"docs/dames-picks/index.html").read_text()
    except OSError:
        inputs["dashboard_html"]=""
    try:
        previous=json.loads(OUTPUT.read_text())
    except (OSError, ValueError):
        previous={}
    inputs["previous_readiness"]=previous
    result=check(now,inputs)
    from research.intelligence_comparison_history import recent_receipts
    result["comparison_resolution_receipts"]=recent_receipts(previous,result,now)
    OUTPUT.write_text(json.dumps(result,indent=2)+"\n")
    print("PRODUCTION READINESS:",json.dumps({"status":result["status"],
         "passing":result["passing_required_checks"],"required":result["required_checks"],
         "blocked":result["blocking_components"],
         "degraded":result["degraded_components"]},sort_keys=True))
    if result["status"] not in ("READY", "WAITING_FOR_CAPTURE"):
        raise SystemExit(2)

if __name__=="__main__":
    main()
