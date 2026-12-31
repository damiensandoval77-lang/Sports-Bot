"""Read-only per-game pretip delivery and freeze coverage watchdog.

Uses saved GitHub artifacts, never calls paid provider APIs. Forecasts and
posted lines are independently checked; a partial provider board is not
misreported as proof that absent player markets do not exist.
"""
import datetime as dt
import json
import sys
from collections import defaultdict
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT=Path(__file__).resolve().parents[1]
ET=ZoneInfo("America/New_York")
UTC=dt.timezone.utc
COMPARISON_RECEIPT_MAX_AGE=dt.timedelta(minutes=30)
WATCHDOG_SNAPSHOT_MAX_AGE=dt.timedelta(minutes=30)

def parsed(value):
    try:
        t=dt.datetime.fromisoformat(str(value).replace("Z","+00:00"))
        return t.astimezone(UTC) if t.tzinfo else None
    except (ValueError,TypeError,OverflowError):
        return None

def saved_standard_comparisons(now, start, game, readiness):
    checked=parsed(readiness.get("checked_at"))
    if not checked or checked>=start or not dt.timedelta(0)<=now-checked<=COMPARISON_RECEIPT_MAX_AGE:
        return 0
    game_id=game.get("id")
    if not game_id:
        return 0
    source=readiness.get("active_standard_source",{})
    if not isinstance(source,dict):
        return 0
    rows=source.get("games",[])
    if not isinstance(rows,list):
        return 0
    matches=[r for r in rows if isinstance(r,dict) and str(r.get("game_id"))==str(game_id)
             and parsed(r.get("start"))==start]
    if len(matches)!=1:
        return 0
    row=matches[0]
    count=row.get("frozen_research_comparisons")
    if row.get("original_pretip_archive_proof") is True and type(count) is int and count>0:
        return count
    return 0


def published_standard_locks(ledger, now):
    """Index original gradeable Standard locks separately from forecasts and quotes."""
    if (not isinstance(ledger, dict)
            or ledger.get("status") != "FROZEN_NEW_AI_ALL_MARKET"
            or not isinstance(ledger.get("records"), list)):
        return None
    fixtures = defaultdict(set)
    for row in ledger["records"]:
        if not isinstance(row, dict):
            continue
        start, captured, observed = (parsed(row.get(field)) for field in
                                     ("start", "captured_at", "market_updated"))
        game, player_id, team, stat, line = (row.get(field) for field in
                                           ("game", "player_id", "team", "stat", "line"))
        if (row.get("pickem_tier") != "standard" or row.get("standard_line_two_sided_verified") is not True
                or row.get("research_only") is not True or stat not in ("PTS", "REB", "AST", "PRA")
                or not isinstance(game, str) or not game or not str(player_id or "").isdigit()
                or not isinstance(team, str) or not team
                or type(line) not in (int, float) or not 0 <= line < 10_000
                or not all((start, captured, observed)) or not observed <= captured <= now
                or captured >= start):
            continue
        fixtures[(game, start)].add((str(player_id), team, stat, line))
    return fixtures


def official_lock_status(seconds_to_tip, count):
    if count is None:
        return "LOCK_LEDGER_UNVERIFIED"
    if count > 0:
        return "PUBLISHED_STANDARD_LOCKS_PRESENT"
    if seconds_to_tip <= 0:
        return "TIP_PASSED_WITHOUT_OFFICIAL_LOCKS"
    if seconds_to_tip <= 1800:
        return "NO_OFFICIAL_LOCKS_BEFORE_TIP"
    return "WAITING_FOR_OFFICIAL_LOCK_WINDOW"


def check(now,schedule,forecast,archive,quick,readiness=None,locked=None):
    if now.tzinfo is None:
        raise ValueError("Aware time required")
    now=now.astimezone(UTC)
    day=now.astimezone(ET).date().isoformat()
    games=[g for g in schedule.get("games",[]) if isinstance(g,dict) and
           g.get("date_eastern")==day and parsed(g.get("start"))]
    f=[p for p in forecast.get("predictions",[]) if isinstance(p,dict)]
    frozen=[p for p in archive.get("predictions",[]) if isinstance(p,dict)]
    counts=quick.get("matched_by_game",{}) if isinstance(quick.get("matched_by_game"),dict) else {}
    readiness=readiness if isinstance(readiness,dict) else {}
    lock_index=published_standard_locks(locked,now)
    primary_certification=(readiness.get("primary_pick_certification")
                           if readiness.get("game_date_eastern")==day else None)
    official_lock_attention=[]
    research_only_lock_observations=[]
    rows=[]
    for g in games:
        name=g.get("game")
        start=parsed(g["start"])
        secs=(start-now).total_seconds()
        upcoming=secs>0
        model=[p for p in f if p.get("game")==name and p.get("is_pregame_prediction") is True
               and parsed(p.get("start"))==start]
        saved=[p for p in frozen if p.get("game")==name and
               parsed(p.get("start"))==start and
               p.get("is_pregame_prediction") is True and
               p.get("line") is None and p.get("direction") is None and
               (captured:=parsed(p.get("captured_at"))) is not None and captured<start]
        statuses=[]
        if upcoming and not model:
            statuses.append("NO_CURRENT_PREGAME_FORECAST")
        if not saved:
            statuses.append("NO_IMMUTABLE_PRETIP_FORECAST_CAPTURE")
        saved_count=saved_standard_comparisons(now,start,g,readiness) if upcoming else 0
        if upcoming and counts.get(name,0)<=0 and not saved_count:
            statuses.append("NO_PUBLISHED_PRIZEPICKS_AI_COMPARISON")
        # Current comparisons may disappear after tipoff. This watchdog reads
        # only the no-line forecast archive, not immutable provider quotes.
        # Never promote that narrower evidence to complete delivery coverage.
        if not upcoming and saved:
            statuses.append("POST_TIP_QUOTE_CAPTURE_NOT_ASSESSED")
        # All three should be observable before imminent tipoff.
        imminent=0<secs<=1800
        if upcoming and imminent and not saved:
            statuses.append("IMMINENT_TIPOFF_WITHOUT_FROZEN_AI")
        if secs<=0 and not saved:
            statuses.append("TIPOFF_WITHOUT_FROZEN_AI")
        critical=(imminent and bool(statuses)) or (secs<=0 and not saved)
        if upcoming and counts.get(name,0)<=0 and saved_count:
            statuses.append("SAVED_STANDARD_COMPARISONS_PRESENT_PUBLICATION_NOT_VERIFIED")
        lock_count=None if lock_index is None else len(lock_index.get((name,start), ()))
        lock_status=official_lock_status(secs,lock_count)
        if imminent and lock_status in ("LOCK_LEDGER_UNVERIFIED","NO_OFFICIAL_LOCKS_BEFORE_TIP"):
            observation={"game":name,"start":start.isoformat(),
                         "status":lock_status,"count":lock_count,
                         "primary_certification":primary_certification}
            if lock_status=="NO_OFFICIAL_LOCKS_BEFORE_TIP" and primary_certification=="NOT_CERTIFIED_SHARED_RESEARCH":
                research_only_lock_observations.append(observation)
            else:
                official_lock_attention.append(observation)
        rows.append({"game":name,"start":start.isoformat(),
                     "official_standard_locks":lock_count,
                     "official_lock_status":lock_status,
                     "minutes_to_tipoff":round(secs/60,1),
                     "current_forecasts":len(model),"frozen_forecasts":len(saved),
                     "published_prizepicks_matches":counts.get(name,0),
                     "saved_standard_comparisons":saved_count,
                     "state":"AT_RISK" if critical
                        else "FORECAST_ONLY" if not upcoming and saved
                        else "WATCH" if statuses else "COVERED",
                     "reasons":statuses})
    critical=[r["game"] for r in rows if r["state"]=="AT_RISK"]
    full=bool(games) and schedule.get("coverage_complete") is True and          schedule.get("official_fixture_reconciliation",{}).get("verified_daily_counts",{}).get(day,{}).get("complete") is True
    return {"checked_at":now.isoformat(),"date_eastern":day,
            "status":"AT_RISK" if critical else "MONITORING" if not full or any(r["state"] in ("WATCH", "FORECAST_ONLY") for r in rows) else "COVERED",
            "official_slate_complete":full,"scheduled_games":len(games),
            "games_with_forecasts":sum(x["current_forecasts"]>0 for x in rows),
            "games_with_frozen_forecasts":sum(x["frozen_forecasts"]>0 for x in rows),
            "games_with_published_comparisons":sum(x["published_prizepicks_matches"]>0 for x in rows),
            "critical_games":critical,"games":rows,
            "official_lock_ledger_verified":lock_index is not None,
            "primary_pick_certification":primary_certification,
            "games_with_official_standard_locks":(sum((r["official_standard_locks"] or 0)>0 for r in rows)
                                                  if lock_index is not None else None),
            "official_lock_attention":official_lock_attention,
            "research_only_lock_observations":research_only_lock_observations,
            "provider_board_partial":quick.get("partial_provider_board") is True,
            "note":"A snapshot coverage audit, not proof of live browser rendering or of quote completeness. FORECAST_ONLY verifies no-line pretip forecasts, not saved provider quotes or gradeable picks. Current comparison counts cannot establish historical quote capture. Missing offers on a partial board are not assumed unavailable. Official lock coverage is separate; zero never promotes a research comparison."}

def snapshot_refresh_needed(now, previous):
    """Bound the age of the entire evidence report, even outside tipoff.

    Scheduled Actions may arrive hours late. The already-running trusted
    collector follow-up can refresh this read-only snapshot without any
    extra provider requests or polling workflow.
    """
    checked=parsed(previous.get("checked_at"))
    day=now.astimezone(ET).date().isoformat()
    return (not checked or not dt.timedelta(0)<=now-checked<WATCHDOG_SNAPSHOT_MAX_AGE
            or previous.get("date_eastern")!=day
            or not isinstance(previous.get("goblin_coverage"),dict)
            or not isinstance(previous.get("full_game_model_coverage"),dict))


def collector_followup_needed(now, schedule, previous):
    """Only repeat a read-only check for unchecked imminent fixtures."""
    today=now.astimezone(ET).date().isoformat()
    checked=parsed(previous.get("checked_at"))
    covered=set()
    if checked and dt.timedelta(0)<=now-checked<dt.timedelta(minutes=10):
        for row in previous.get("games",[]):
            if isinstance(row,dict) and (start:=parsed(row.get("start"))) and 0<(start-checked).total_seconds()<=1800:
                covered.add((row.get("game"),start))
    for row in schedule.get("games",[]):
        if not isinstance(row,dict) or row.get("date_eastern")!=today:
            continue
        start=parsed(row.get("start"))
        if start and 0<(start-now).total_seconds()<=1800 and (row.get("game"),start) not in covered:
            return True
    return False

def goblin_watch(now, nba_schedule, nfl_schedule, report):
    """Audit published evidence against fixtures, including games with zero rows."""
    report_time = parsed(report.get("generated_at"))
    fresh_report = report_time is not None and dt.timedelta(0) <= now - report_time <= dt.timedelta(minutes=15)
    coverage = report.get("coverage") or {}
    today = now.astimezone(ET).date()
    sports = {}
    for sport, schedule, result, current, id_key, start_key in (
        ("NBA", nba_schedule, report.get("results") or {}, report.get("candidates"), "id", "start"),
        ("NFL", nfl_schedule, report.get("nfl_evaluation") or {}, (report.get("nfl_evaluation") or {}).get("predictions"), "game_id", "kickoff_utc"),
    ):
        source = coverage.get(sport) or {}
        source_stamp = parsed(source.get("checked_at"))
        source_fresh = source_stamp is not None and dt.timedelta(0) <= now - source_stamp <= COMPARISON_RECEIPT_MAX_AGE
        evidence = result.get("outcomes")
        readable = report_time is not None and report_time <= now and isinstance(evidence, list)
        records, visible = defaultdict(dict), defaultdict(set)
        for row in evidence if readable else ():
            if not isinstance(row, dict):
                continue
            fixture, start, freeze, offer_id = (row.get("game_id"), parsed(row.get("start")), parsed(row.get("frozen_at")), row.get("id"))
            if isinstance(fixture, str) and start and freeze and freeze < start and freeze <= report_time and isinstance(offer_id, str) and offer_id:
                records[(fixture, start)][offer_id] = row
        for row in current if fresh_report and source_fresh and isinstance(current, list) else ():
            if not isinstance(row, dict) or not isinstance(row.get("game_id"), str):
                continue
            if sport == "NBA" and row.get("status") != "eligible":
                continue
            start, observed, offer_id = parsed(row.get("start")), parsed(row.get("observed_at")), row.get("id")
            if start and observed and observed <= report_time and observed <= now < start and now - observed <= COMPARISON_RECEIPT_MAX_AGE and isinstance(offer_id, str) and offer_id:
                visible[(row["game_id"], start)].add(offer_id)
        games, attention = [], []
        for game in schedule.get("games", []):
            if not isinstance(game, dict) or not game.get(id_key):
                continue
            start = parsed(game.get(start_key))
            if start is None or not today - dt.timedelta(days=1) <= start.astimezone(ET).date() <= today:
                continue
            if str(game.get("status", "")).lower() in {"postponed", "canceled", "cancelled"}:
                continue
            gid = str(game[id_key])
            frozen = list(records[(gid, start)].values())
            current_count = len(visible[(gid, start)])
            decided = sum(row.get("status") in {"win", "loss"} for row in frozen)
            voids = sum(row.get("status") == "void" for row in frozen)
            pushes = sum(row.get("status") == "push" for row in frozen)
            unresolved = sum(row.get("status") in {"overdue", "conflicting"} for row in frozen)
            settled = decided + voids + pushes
            pending = len(frozen) - settled - unresolved
            seconds = (start - now).total_seconds()
            if seconds <= 0:
                state = ("PREGAME_EVIDENCE_UNVERIFIED" if not readable or (not frozen and report_time < start) else
                         "MISSED_PREGAME_FREEZE" if not frozen else
                         "GRADING_NEEDS_REVIEW" if unresolved else
                         "PARTIALLY_GRADED" if pending and settled else
                         "FROZEN_NO_WIN_LOSS_YET" if pending else
                         "GRADED" if decided else "SETTLED_NO_WIN_LOSS")
            elif seconds > 1800:
                state = "FROZEN" if frozen else "WAITING_FOR_KICKOFF_WINDOW"
            elif not fresh_report or not readable:
                state = "PREGAME_EVIDENCE_UNVERIFIED"
            elif not frozen:
                state = "NO_FROZEN_GOBLIN_BEFORE_START"
            else:
                state = ("FROZEN_AND_CURRENT_LINES" if current_count else
                         "FROZEN_BUT_NO_CURRENT_LINES")
            item = dict(game_id=gid, start=start.isoformat(),
                        game=game.get("game") or f"{game.get('away')} @ {game.get('home')}",
                        status=state, frozen=len(frozen) if readable else None,
                        current=current_count, decided=decided, unresolved=unresolved,
                        settled=settled if readable else None, pending=pending if readable else None,
                        voids=voids if readable else None, pushes=pushes if readable else None)
            games.append(item)
            if 0 < seconds <= 1800 and state != "FROZEN_AND_CURRENT_LINES":
                attention.append(item)
        sports[sport] = dict(source_status=source.get("status", "unverified"), source_fresh=source_fresh,
                            outcomes_readable=readable, checked_games=len(games), games=games,
                            games_with_frozen=sum(bool(g["frozen"]) for g in games),
                            games_with_decisions=sum(g["decided"] > 0 for g in games),
                            imminent_attention=attention)
    return dict(research_only=True, publisher_report_fresh=fresh_report, sports=sports,
                note="Missed freeze means no verified pregame research record; it does not prove the provider offered no line. Past records cannot be backfilled as forecasts.")

def full_game_model_watch(now, nba_schedule, nfl_schedule, report):
    """Check each scheduled fixture against original full-game model versions."""
    evidence = report.get("evidence") or {}
    generated = parsed(evidence.get("generated"))
    readable = (evidence.get("schema") == "DAMES_GAME_EVIDENCE_REPORT_V1"
                and evidence.get("research_only") is True and generated is not None and generated <= now
                and all(isinstance(evidence.get(k), list) for k in ("current", "results")))
    active = {"NBA": "NBA_GAME_V1", "NFL": "NFL_GAME_V2"}
    saved_by_fixture = defaultdict(lambda: defaultdict(list))
    if readable:
        for row in evidence["current"] + evidence["results"]:
            if not isinstance(row, dict) or row.get("sport") not in active:
                continue
            start, capture, recorded = (parsed(row.get(k)) for k in ("start", "captured_at", "first_recorded_at"))
            sport, gid, model = (row.get(k) for k in ("sport", "game_id", "model"))
            if (not all((start, capture, recorded)) or not capture <= recorded < start or recorded > generated
                    or not isinstance(gid, str) or not isinstance(model, str) or not model
                    or not row.get("id") or row.get("invalidated") is not False):
                continue
            saved_by_fixture[(sport, gid, start)][model].append(row)
    today = now.astimezone(ET).date()
    attention, output = [], {}
    market_names = {"moneyline", "spread", "total"}
    for sport, schedule, id_key, time_key in (("NBA", nba_schedule, "id", "start"),
                                                   ("NFL", nfl_schedule, "game_id", "kickoff_utc")):
        rows = []
        for game in schedule.get("games", []):
            if not isinstance(game, dict) or not game.get(id_key):
                continue
            start = parsed(game.get(time_key))
            if not start or not today - dt.timedelta(days=1) <= start.astimezone(ET).date() <= today:
                continue
            status = str(game.get("game_state") or game.get("status") or "").lower()
            if status in {"postponed", "canceled", "cancelled"}:
                continue
            final = status in {"final", "post", "completed"}
            gid = str(game[id_key])
            seconds = (start - now).total_seconds()
            saved = saved_by_fixture[(sport, gid, start)]
            home = game.get("home_abbreviation") if sport == "NBA" else game.get("home")
            away = game.get("away_abbreviation") if sport == "NBA" else game.get("away")
            for model in sorted(set(saved) | {active[sport]}):
                matches = [r for r in saved[model] if r.get("home") == home and r.get("away") == away]
                immutable = matches[0] if len(matches) == 1 else None
                markets = set(immutable.get("markets") or {}) & market_names if immutable else set()
                outcomes = {"win", "loss", "push"}
                price_grades = sorted(m for m in markets if
                    ((immutable.get("grades") or {}).get(m) or {}).get("first", {}).get("outcome") in outcomes)
                score_grade = bool(immutable and immutable.get("status") == "settled"
                                   and (immutable.get("winner_grade") or {}).get("outcome") in outcomes)
                void = bool(immutable and immutable.get("status") == "void")
                if not readable or (not immutable and generated < start <= now):
                    state = "EVIDENCE_UNVERIFIED"
                elif len(matches) > 1:
                    state = "CONFLICTING_FROZEN_RECORDS"
                elif not immutable:
                    state = ("MISSED_PREGAME_MODEL_FREEZE" if seconds <= 0 else
                             "NO_FROZEN_MODEL_BEFORE_START" if seconds <= 1800 else "WAITING_FOR_FREEZE_WINDOW")
                elif void:
                    state = "VERIFIED_VOID"
                elif score_grade and len(price_grades) == len(markets):
                    state = "GRADED"
                elif final and now - start >= dt.timedelta(hours=6):
                    state = "UNRESOLVED_FINAL_GRADES"
                else:
                    state = "FROZEN_AWAITING_FINAL" if seconds <= 0 else "FROZEN"
                row = dict(sport=sport, game_id=gid, start=start.isoformat(), model=model,
                           status=state, frozen=bool(immutable) if readable else None,
                           score_graded=score_grade, quoted_markets=sorted(markets),
                           graded_markets=price_grades, expected_active_model=model == active[sport])
                rows.append(row)
                if ((0 < seconds <= 1800 and model == active[sport] and not immutable)
                        or state in {"CONFLICTING_FROZEN_RECORDS", "UNRESOLVED_FINAL_GRADES"}):
                    attention.append(row)
        output[sport] = rows
    return dict(research_only=True, source_verified=readable, source_at=generated.isoformat() if generated else None,
                by_sport=output, attention=attention,
                note="Forecast-only grades need no odds. Price settlement requires original pregame markets. Inactive model versions are tracked only if saved.")


def publisher_followup_needed(now, previous, current):
    """Recheck a pending alert only when a newer publication exists before tip."""
    checked = parsed(previous.get("checked_at"))
    stamp = parsed(current.get("generated_at"))
    if not checked or not stamp or not checked < stamp <= now or now - stamp > dt.timedelta(minutes=15):
        return False
    old = (previous.get("goblin_coverage") or {}).get("sports") or {}
    for sport, group in old.items():
        if sport not in ("NBA", "NFL") or not isinstance(group, dict):
            continue
        for row in group.get("imminent_attention") or []:
            if not isinstance(row, dict) or not row.get("game_id"):
                continue
            start = parsed(row.get("start"))
            if start and now < start <= now + dt.timedelta(minutes=30):
                return True
    return False


def main():
    def read(filename):
        try:
            data=json.loads((ROOT/"docs"/filename).read_text())
            return data if isinstance(data,dict) else {}
        except (OSError,ValueError):
            return {}
    now=dt.datetime.now(UTC)
    schedule=read("nba_schedule.json")
    if sys.argv[1:]==["--publisher-followup"]:
        # Collector and scheduled runs can be delayed for hours. Apply the same
        # age bound here without weakening the early Goblin follow-up checks.
        previous = read("pregame_coverage_watchdog.json")
        if not (snapshot_refresh_needed(now, previous) or
                publisher_followup_needed(now, previous, read("goblin_candidates.json"))):
            print("Fresh watchdog snapshot; no imminent Goblin alert with a newer publication.")
            return
    if sys.argv[1:]==["--collector-followup"]:
        previous=read("pregame_coverage_watchdog.json")
        if not (snapshot_refresh_needed(now,previous) or collector_followup_needed(now,schedule,previous)):
            print("Fresh watchdog snapshot; no unchecked imminent fixtures.")
            return
    result=check(now,schedule,
                 read("ai_projection_fallback.json"),
                 read("ai_no_line_pregame_archive.json"),
                 read("ai_prizepicks_quick_join_health.json"),
                 read("production_readiness.json"),
                 read("lagged_matchup_all_market_ledger.json"))
    nfl_schedule = read("nfl/data/schedule_2026.json")
    result["full_game_model_coverage"] = full_game_model_watch(now, schedule, nfl_schedule, read("game_predictions.json"))
    result["goblin_coverage"] = goblin_watch(now, schedule, nfl_schedule,
                                              read("goblin_candidates.json"))
    (ROOT/"docs/pregame_coverage_watchdog.json").write_text(json.dumps(result,indent=2)+"\n")
    print("PREGAME COVERAGE:",json.dumps({k:result[k] for k in
          ("status","scheduled_games","games_with_forecasts",
           "games_with_frozen_forecasts","games_with_published_comparisons","critical_games",
           "games_with_official_standard_locks","official_lock_attention")}))
    for sport, summary in result["goblin_coverage"]["sports"].items():
        for game in summary["imminent_attention"]:
            print(f"::warning::{sport} Goblin {game['game_id']}: {game['status']}")
    for gap in result["full_game_model_coverage"]["attention"]:
        print(f"::warning::{gap['model']} {gap['game_id']}: {gap['status']}")
    attention = result["official_lock_attention"]
    if any(row["status"]=="LOCK_LEDGER_UNVERIFIED" for row in attention):
        print("::warning::NBA official lock ledger unavailable for imminent games; counts are unverified.")
    if any(row["status"]=="NO_OFFICIAL_LOCKS_BEFORE_TIP" for row in attention):
        print("::warning::NBA imminent games have zero official locks outside confirmed research-only mode; "
              "check primary certification and official_lock_attention.")
    if result["research_only_lock_observations"]:
        print("NBA research-only mode: zero official locks for "
              f"{len(result['research_only_lock_observations'])} imminent game(s); original research evidence is separate.")
    if result["status"]=="AT_RISK":
        raise SystemExit(2)

if __name__=="__main__":
    main()


