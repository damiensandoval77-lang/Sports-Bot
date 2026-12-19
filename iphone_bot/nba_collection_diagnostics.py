"""Bounded, timestamped per-game collector decisions, not model or odds data.

Diagnostic receipts never authorize spending or substitute for original pretip
quote archives. They explain why a scheduled game did or did not get a request.
"""
from datetime import timedelta
import re

SCHEMA="NBA_COLLECTION_DECISIONS_V1"
LIMIT=12


def record_decisions(state,schedule,now,events=None,selected=None,restricted=False):
    # Import here so the live collector retains one canonical matching policy.
    from iphone_bot.nba_odds_github_collector import (
        when, team_name, claim_blocks, previous_claims, MIN_REQUEST_LEAD,
        COLLECTION_LOOKAHEAD, GAP_LOOKAHEAD, MIN, authorized_extra_games, match, early_gaps,
        STANDARD_MARKETS, early_market_gaps, partner_markets)
    from iphone_bot.nba_standard_quote_archive import valid_quote
    status=str(state.get("status","unknown"))
    # This is an intermediate checkpoint, not a claim or terminal outcome.
    if status=="worker_handoff_verified" and selected is None:
        return
    if not isinstance(schedule,dict) or not isinstance(schedule.get("games"),list):
        return
    existing=state.get("capture_diagnostics",{})
    prior=existing.get("games",{}) if existing.get("schema")==SCHEMA else {}
    games={k:v for k,v in prior.items() if isinstance(v,dict) and
           (stamp:=when(v.get("start"))) and stamp>=now-timedelta(days=10)}
    attempts=state.get("attempts",[])
    quotes=state.get("quotes",[])
    sched_at=when(schedule.get("generated_at"))
    schedule_ok=bool(sched_at and sched_at<=now<=sched_at+12*60*MIN and
                     schedule.get("coverage_complete") is True)
    early=early_gaps(state,schedule,now) if schedule_ok else set()
    targets=early_market_gaps(state,schedule,now,partner_markets(state,schedule,now)) if schedule_ok else {}
    early.update(targets)
    accepted={gid for _,gid,_ in match(events,schedule,now,attempts,early)} if isinstance(events,list) else set()
    for game in schedule["games"]:
        if not isinstance(game,dict):continue
        gid=str(game.get("id",""))
        start=when(game.get("start"))
        if not re.fullmatch(r"(?:401\d{6}|002\d{7})",gid) or not start:
            continue
        if not now-timedelta(hours=24)<=start<=now+GAP_LOOKAHEAD:
            continue
        old=games.get(gid,{})
        # Rescheduled fixture is a different decision history.
        if when(old.get("start"))!=start:old={}
        same=previous_claims(attempts,None,gid)
        saved=[q for q in quotes if isinstance(q,dict) and q.get("canonical_game_id")==gid
               and when(q.get("event_start")) and abs(when(q["event_start"])-start)<=15*MIN
               and valid_quote(q,when(q.get("captured_at")))]
        latest=same[-1] if same else {}
        due=start<=now+timedelta(minutes=30)
        matching=[]
        if isinstance(events,list):
            matching=[e for e in events if isinstance(e,dict)
                      and e.get("sport_key")=="basketball_nba"
                      and team_name(e.get("home_team"))==team_name(game.get("home"))
                      and team_name(e.get("away_team"))==team_name(game.get("away"))]
        if saved:
            reason="VERIFIED_SOURCE_QUOTE_PRESENT"
        elif latest.get("outcome")=="verified" and not saved:
            reason="CLAIM_VERIFIED_BUT_QUOTE_NOT_IN_CURRENT_BOARD"
        elif gid==selected:
            reason="SELECTED_"+status.upper()
        elif game.get("game_state") in ("cancelled","postponed"):
            reason="CANCELLED_OR_POSTPONED"
        elif now>=start:
            reason="CUTOFF_PASSED_WITHOUT_CURRENT_QUOTE"
        elif not schedule_ok:
            reason="SCHEDULE_STALE_OR_UNVERIFIED"
        elif game.get("game_state")!="pre":
            reason="SCHEDULE_NOT_PREGAME"
        elif start-now>COLLECTION_LOOKAHEAD+15*MIN and latest.get("early_gap"):
            reason="EARLY_BACKUP_EMPTY_RECHECK_AT_SIX_HOURS" if (latest.get("outcome")=="no_verified_rows"
                and latest.get("credits")==0) else "EARLY_BACKUP_"+str(latest.get("outcome","unknown")).upper()
        elif start-now>COLLECTION_LOOKAHEAD+15*MIN and gid not in early:
            reason="WINDOW_NOT_OPEN"
        elif claim_blocks(same,now,start):
            reason="EXISTING_CLAIM_OR_RETRY_COOLDOWN"
        elif status in ("internal_budget_blocked","legacy_budget_not_verified") or state.get("budget_halt"):
            reason="BUDGET_OR_ACCOUNTING_GUARD"
        elif status=="workflow_deadline_reserve":
            reason="RUNNER_DEADLINE_PUBLICATION_GUARD"
        elif status.startswith("worker_"):
            reason="HANDOFF_OR_HEALTH_GUARD"
        elif status.startswith("event_discovery_"):
            reason="EVENT_DISCOVERY_FAILED"
        elif restricted and gid not in authorized_extra_games(state,now):
            reason="BUDGET_EXTENSION_NOT_AUTHORIZED_FOR_GAME"
        elif events is None:
            reason="DISCOVERY_NOT_REACHED"
        elif not isinstance(events,list):
            reason="PROVIDER_EVENT_PAYLOAD_INVALID"
        elif not matching:
            reason="PROVIDER_EVENT_NOT_FOUND"
        elif gid not in accepted:
            reason="EVENT_IDENTITY_TIME_OR_ELIGIBILITY_MISMATCH"
        else:
            reason="ELIGIBLE_NOT_SELECTED_THIS_ITERATION"
        entry={"observed_at":now.isoformat(),"reason":reason,
               "collector_status":status,"within_30m_deadline":due,
               "claim_count":len(same),"source_quote_count":len(saved),
               "event_discovery_observed":isinstance(events,list),
               "matching_provider_events":len(matching) if isinstance(events,list) else None,
               "last_claim_outcome":latest.get("outcome"),
               "last_claim_at":latest.get("claimed_at"),
               "requested_markets":latest.get("requested_markets",[])}
        if saved:
            models=[q["model_attachment"] for q in saved if isinstance(q.get("model_attachment"),dict)]
            entry["comparison_count"]=len(models)
            entry["probability_count"]=sum(isinstance(x.get("probability"),dict) for x in models)
            entry["unavailable_injury_count"]=sum((x.get("availability") or {}).get("status")=="unavailable" for x in models)
            entry["newest_quote_at"]=max(when(q["observed_at"]) for q in saved).isoformat()
            entry["captured_markets"]=sorted({q["market_key"] for q in saved})
        # A game with points can still have no assists. Keep source and
        # fallback evidence distinct for every standard market.
        if now<start:
            entry["market_coverage"]={}
            for market in STANDARD_MARKETS:
                lines=sum(q["market_key"]==market for q in saved)
                claim=next((a for a in reversed(same) if market in a.get("requested_markets",[])
                            and (t:=when(a.get("cutoff"))) and t<=start<=t+15*MIN),{})
                state_code="not_requested"
                if claim:
                    state_code=claim.get("market_outcomes",{}).get(market,claim.get("outcome","unconfirmed"))
                elif not lines and (status in ("internal_budget_blocked","legacy_budget_not_verified") or state.get("budget_halt")):
                    state_code="budget_blocked"
                elif not lines and status=="workflow_deadline_reserve":
                    state_code="runner_deadline_blocked"
                elif market in targets.get(gid,()):
                    state_code=("event_missing" if isinstance(events,list) and not matching else "targeted_retry_due")
                entry["market_coverage"][market]={"saved":lines,"backup":state_code}
        history=list(old.get("history",[]))
        # Preserve transitions and first/last observed timestamps; do not fill
        # the history with identical heartbeat writes or erase the failure cause.
        comparable=lambda x:{k:v for k,v in x.items() if k not in ("observed_at","first_observed_at")}
        if history and comparable(history[-1])==comparable(entry):
            entry["first_observed_at"]=history[-1].get("first_observed_at",history[-1]["observed_at"])
            history[-1]=entry
        else:
            entry["first_observed_at"]=entry["observed_at"]
            history.append(entry)
        games[gid]={"start":start.isoformat(),"game":str(game.get("away",""))+" @ "+str(game.get("home","")),
                    "history":history[-LIMIT:]}
    state["capture_diagnostics"]={"schema":SCHEMA,"games":games,
        "note":"Observed collection decisions only. No quote, prediction, or grade is created by this report."}
