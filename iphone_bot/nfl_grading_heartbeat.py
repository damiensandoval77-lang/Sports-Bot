"""Independent deployed NFL settlement accountability and safe free recovery.

A final game is not a final player ledger. Use separate published sources for
game completeness and recorded modeled pregame captures, and never retry paid
line collection here. Historical unavailable results remain visibly unresolved.
"""
import datetime as dt

HEALTH="nfl/data/grading_health_2026.json"
SCHEDULE="nfl/data/schedule_2026.json"
BOX="nfl/data/boxscores/health.json"
FILES=(HEALTH,SCHEDULE,BOX)
GRADER="nfl-pick-grading.yml"
BOX_REFRESH="nfl-boxscores-publish.yml"

def stamp(value):
    try:
        t=dt.datetime.fromisoformat(str(value).replace("Z","+00:00"))
        return t if t.tzinfo else None
    except (ValueError,TypeError):return None

def count(value):
    return type(value) is int and value>=0

def check(stage,status,detail,recovery=None,**evidence):
    return dict(stage=stage,status=status,detail=detail,recovery_workflow=recovery,evidence=evidence)

def evaluate(now,site):
    health=site.get(HEALTH); schedule=site.get(SCHEDULE); box=site.get(BOX)
    capture=site.get("automatic_line_coverage.json")
    output=[]
    if not isinstance(schedule,dict) or schedule.get("season")!=2026 or not isinstance(schedule.get("games"),list):
        return [check("nfl_final_sources","FAIL","NFL final schedule missing or invalid",BOX_REFRESH)]
    games=schedule["games"]
    if len(games)!=272 or not all(isinstance(g,dict) and g.get("game_id") and stamp(g.get("kickoff_utc")) for g in games) or len({g["game_id"] for g in games})!=272:
        return [check("nfl_final_sources","FAIL","NFL full-season schedule invalid",BOX_REFRESH)]
    finals={g["game_id"] for g in games if g.get("status")=="final" and g.get("home_score") is not None and g.get("away_score") is not None}
    box_ok=(isinstance(box,dict) and count(box.get("verified_games")) and count(box.get("pending_games")) and
            box.get("final_games")==len(finals) and box["verified_games"]+box["pending_games"]==len(finals))
    overdue=(box.get("overdue_games",0) if box_ok else None)
    pending_games=(box["pending_games"] if box_ok else None)
    if not box_ok or not count(overdue) or overdue:
        output.append(check("nfl_final_sources","FAIL","Final NFL games are not completely reconciled to published boxscores",BOX_REFRESH,
                            final_games=len(finals),verified_games=box.get("verified_games") if isinstance(box,dict) else None,overdue_games=overdue))
    else:
        output.append(check("nfl_final_sources","WARN" if pending_games else "OK","NFL final game source coverage",
                            final_games=len(finals),verified_games=box["verified_games"],pending_games=pending_games))
    fields=("expected_final_picks","graded_picks","void_picks","pending_picks","standard_expected_final_picks",
            "standard_graded_picks_including_pushes","standard_void_picks","standard_pending_picks","standard_overdue_pending_picks")
    valid=(isinstance(health,dict) and health.get("official_grading_scope")=="FROZEN_STANDARD_LINE_ONLY"
           and all(count(health.get(f)) for f in fields))
    if valid:
        ids=health.get("standard_final_pick_game_ids")
        valid=(health["expected_final_picks"]==health["graded_picks"]+health["void_picks"]+health["pending_picks"]
               and health["standard_expected_final_picks"]==health["standard_graded_picks_including_pushes"]+health["standard_void_picks"]+health["standard_pending_picks"]
               and health["standard_overdue_pending_picks"]<=health["standard_pending_picks"]
               and isinstance(ids,list) and all(isinstance(x,str) for x in ids) and len(ids)==len(set(ids)) and set(ids)<=finals
               and health.get("source_snapshot_status")=="verified" and not health.get("invalid_boxscore_games"))
    if not valid:
        output.append(check("nfl_grade_accountability","FAIL","Missing or inconsistent standard grade accounting",GRADER))
        return output
    # Independent archived capture report identifies current/recent final games
    # with actual model-backed standard observations, not mere scheduled games.
    capture_ok=(isinstance(capture,dict) and capture.get("schema")=="AUTOMATIC_STANDARD_LINE_COVERAGE_V1"
                and not capture.get("input_errors") and isinstance(capture.get("games"),list) and
                stamp(capture.get("generated_at")) is not None and dt.timedelta()<=now-stamp(capture["generated_at"])<=dt.timedelta(minutes=90))
    expected_games=set()
    if capture_ok:
        for row in capture["games"]:
            if not isinstance(row,dict) or row.get("sport")!="NFL":continue
            if row.get("game_id") in finals and row.get("game_has_capture_proof") is True and count(row.get("quotes_with_model_projection")) and row["quotes_with_model_projection"]>0:
                expected_games.add(row["game_id"])
    missing=sorted(expected_games-set(ids))
    output.append(check("nfl_grade_accountability","FAIL" if missing else "OK" if capture_ok else "WARN",
                        "Every independently observed final modeled game must appear in the standard grading ledger",
                        GRADER if missing else None,missing_final_modeled_games=missing,independent_capture_available=capture_ok,
                        frozen_final_standard=health["standard_expected_final_picks"],standard_games=len(ids)))
    pending=health["standard_pending_picks"]; overdue=health["standard_overdue_pending_picks"]
    exclusions=health.get("standard_invalid_fixture_records",[])
    verified=health.get("standard_invalid_fixtures",0)
    held=health.get("standard_quarantined_team_conflicts",0)
    games_by_id={g["game_id"]:g for g in games}
    try:
        distinct=set()
        if (not count(verified) or not count(held) or not verified<=held<=pending
                or not isinstance(exclusions,list) or len(exclusions)!=verified
                or health.get("standard_unresolved_excluding_invalid",pending)!=pending-verified
                or overdue>pending-verified):
            raise ValueError("conflict counts")
        for r in exclusions:
            gid,other=r["game_id"],r["verified_game_id"]
            orig,alt=games_by_id[gid],games_by_id[other]
            key=(gid,r["player_id"],r["target"])
            if (r["decision"]!="EXCLUDE_INVALID_FIXTURE" or key in distinct or not all(key)
                    or gid not in ids or other not in finals or gid==other or not r["player"]
                    or not orig["week"]==alt["week"]==r["week"]
                    or r["team"] not in (orig["home"],orig["away"])
                    or r["weekly_team"] in (orig["home"],orig["away"])
                    or r["weekly_team"] not in (alt["home"],alt["away"])
                    or not stamp(r["captured_at"])<stamp(orig["kickoff_utc"])):
                raise ValueError("conflict fixture")
            distinct.add(key)
    except (TypeError,ValueError,KeyError,AttributeError):
        output.append(check("nfl_unresolved_player_grades","FAIL","Invalid conflict evidence",GRADER))
        return output
    left=pending-verified
    breakdown={}
    for category,field in (("game","game_id"),("market","target")):
        original=health.get("standard_pending_by_"+category,{})
        if not isinstance(original,dict) or any(not count(v) for v in original.values()):
            output.append(check("nfl_unresolved_player_grades","FAIL","Invalid grade counts",GRADER))
            return output
        counts=original.copy()
        for r in exclusions:
            counts[r[field]]=counts.get(r[field],0)-1
        if any(v<0 for v in counts.values()) or (verified and sum(counts.values())!=left):
            output.append(check("nfl_unresolved_player_grades","FAIL","Conflict count mismatch",GRADER))
            return output
        breakdown[category]={k:v for k,v in counts.items() if v}
    if verified:
        output.append(check("nfl_invalid_fixtures","WARN","Wrong-game entries remain quarantined outside hit rates",
                            None,confirmed_invalid=verified,player_games=len({k[:2] for k in distinct})))
    output.append(check("nfl_unresolved_player_grades","FAIL" if overdue else "WARN" if left else "OK",
                        "Count unresolved grades separately from confirmed wrong-game entries",
                        GRADER if overdue else None,pending_standard=left,overdue_standard=overdue,
                        retained_without_grades=pending,confirmed_invalid=verified,
                        pending_by_market=breakdown["market"],pending_by_game=breakdown["game"]))
    return output
