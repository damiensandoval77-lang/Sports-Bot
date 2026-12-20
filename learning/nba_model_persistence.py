"""Summarize immutable NBA candidate forecasts and exact-line results.

The existing learner already freezes candidate vectors A–E and verifies the
final identity. This report makes each candidate's coverage observable. It
never modifies a forecast, qualifies an official pick, or promotes an arm.
"""
from collections import Counter
from math import isfinite

from .feeds import dt, stamp
from .policy import CANDIDATES

SCHEMA = "DAMES_NBA_MODEL_PERSISTENCE_V1"


def finite(value):
    return type(value) in (int, float) and isfinite(value)


def exact_first_line(entry, first, key, now):
    tip = stamp(first["start"])
    for q in entry["quotes"]:
        seen, saved, provider_start = (stamp(q.get(k)) for k in ("observed","saved","provider_start"))
        captured = stamp(q["capture"])
        if (key(q)==key(first) and q["game"]==first["game"]
                and q.get("is_standard") is True and q.get("bookmaker")=="prizepicks"
                and q.get("period")=="full_game" and q.get("research_only") is True
                and q.get("quote_id") and finite(q.get("line")) and 0<=q["line"]<200
                and all((seen, captured, saved, provider_start))
                and seen<=captured<=saved<=now and saved<min(tip,provider_start)
                and set(q["models"])==set(CANDIDATES)
                and all(finite(q["models"][arm]) for arm in CANDIDATES)):
            return q
    return None


def empty_arm():
    return Counter(frozen=0, point_graded=0, without_verified_line=0, exact_lines=0,
                   over=0, under=0, at_line=0, wins=0, losses=0, pushes=0,
                   pending=0, overdue=0, excluded=0, no_decision=0)


def report(store, final, now, key):
    games = {}
    totals = {arm:empty_arm() for arm in CANDIDATES}
    for entry in store.values():
        first=entry["first"]
        if first["sport"]!="NBA":
            continue
        tip=stamp(first["start"])
        actual=final.get(key(first)) if tip<=now else None
        quote=exact_first_line(entry,first,key,now)
        fixture=(str(first["game"]),tip.isoformat())
        game=games.setdefault(fixture,dict(game_id=fixture[0],game=first["fixture"],start=fixture[1],
            arms={arm:empty_arm() for arm in CANDIDATES}))
        for arm in CANDIDATES:
            row=Counter(frozen=1,point_graded=int(finite(actual)))
            if quote is None:
                row["without_verified_line"]=1
            else:
                row["exact_lines"]=1
                line, projection = quote["line"], quote["models"][arm]
                side=(projection>line)-(projection<line)
                row[{1:"over",-1:"under",0:"at_line"}[side]]=1
                if actual=="excluded":
                    row["excluded"]=1
                elif not finite(actual):
                    row["overdue" if tip + dt.timedelta(hours=12)<now else "pending"]=1
                elif side==0:
                    row["no_decision"]=1
                elif actual==line:
                    row["pushes"]=1
                else:
                    row["wins" if (actual-line)*side>0 else "losses"]=1
            game["arms"][arm].update(row)
            totals[arm].update(row)
    return dict(schema=SCHEMA, generated_at=now.isoformat(), research_only=True,
                model_arms=list(CANDIDATES), games=sorted(games.values(),key=lambda r:(r["start"],r["game_id"])),
                totals=totals, note="One original forecast and first qualifying frozen exact Standard quote per player/game/stat. Candidate directions come from the saved quote-time projections, not from calibrated probabilities or the chosen arm's Pass rules. At-line ties, missing lines, unresolved finals, exclusions, and pushes are not wins or losses. This does not count official picks or rankings.")
