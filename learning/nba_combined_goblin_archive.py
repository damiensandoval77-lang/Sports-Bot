"""Keep the first actually published combined NBA Goblin vector per exact offer.

Numerical grade for all five model arms uses the exact settled player stat.
Only alignment with the offered side is a directional decision.
"""
import json
from collections import Counter
from math import isfinite
from zoneinfo import ZoneInfo

from iphone_bot.nba_prospective_comparisons import moment, digest

SCHEMA="DAMES_NBA_COMBINED_GOBLIN_ARCHIVE_V1"
MODELS=tuple("ABCDE")
ET=ZoneInfo("America/New_York")
TERMINAL={"win","loss","push"}


def identity(r, game="game_id"):
    return (r.get("id"),str(r.get(game)),str(r.get("player_id")),r.get("stat"),
            moment(r.get("start")),r.get("line"),str(r.get("side")).lower())


def seal(r):
    return digest({k:v for k,v in r.items() if k!="sha256"})


def number(x):
    return type(x) in (int,float) and isfinite(x)


def verified(r, now):
    clocks=[moment(r.get(k)) for k in ("vector_saved_at","frozen_at","start")]
    models=r.get("models")
    return (all(clocks) and clocks[0]<=clocks[1]<=now and clocks[1]<clocks[2]
            and r.get("sha256")==seal(r) and r.get("side") in ("More","Less")
            and isinstance(models,dict) and set(models)==set(MODELS)
            and all(number(v) and 0<=v<200 for v in models.values())
            and all(isinstance(r.get(k),str) and r[k] for k in
                    ("id","game_id","player_id","stat","vector_digest","display_version_id"))
            and number(r.get("line")) and 0<=r["line"]<200)


def grade_games(archive, settled):
    by_game={}
    for r in archive.values():
        game=by_game.setdefault((r["game_id"],r["start"]),dict(game_id=r["game_id"],
            start=r["start"],offers=0,displayed_side_grades=Counter(),arms={key:Counter() for key in MODELS}))
        game["offers"]+=1
        outcome=settled.get(r["id"])
        exact=(outcome and outcome.get("sport")=="NBA" and identity(outcome)==identity(r))
        status=outcome.get("status") if exact else "settlement_unverified"
        actual=outcome.get("actual") if exact else None
        if status not in TERMINAL|{"pending","overdue","void","conflicting"} or (
                status in TERMINAL and not number(actual)):
            status="settlement_unverified"
        game["displayed_side_grades"][status]+=1
        for key, projected in r["models"].items():
            arm=game["arms"][key]
            arm["frozen"]+=1
            if status in TERMINAL:
                arm["point_graded"]+=1
                arm["absolute_error_sum"]+=abs(actual-projected)
            lean=(projected>r["line"])-(projected<r["line"])
            if lean==0:
                arm["at_line_no_decision"]+=1
            elif lean!=(1 if r["side"]=="More" else -1):
                arm["opposite_unoffered_no_decision"]+=1
            else:
                arm["offered_side"]+=1
                arm[status]+=1
    games=sorted(by_game.values(),key=lambda g:(g["start"],g["game_id"]))
    for game in games:
        for arm in game["arms"].values():
            error=arm.pop("absolute_error_sum",0)
            if arm["point_graded"]:
                arm["mean_absolute_error"]=round(error/arm["point_graded"],5)
    return games


def reconcile(council, ledger, previous, now):
    vectors={r["id"]:r for r in council.get("current",[])}
    versions={r["id"]:r for r in ledger["display_versions"]}
    original={r["id"]:r for r in ledger["predictions"]}
    settled={r["id"]:r for r in ledger["settlements"]}
    saved={}
    for r in previous:
        old=original.get(r["id"])
        version=versions.get(r["display_version_id"])
        if (not verified(r,now) or r["id"] in saved or not old or not version
                or identity(r)!=identity(old["candidate"])
                or identity(r)!=identity(version["candidate"])):
            raise ValueError("Invalid or duplicate immutable combined Goblin vector")
        saved[r["id"]]=r
    withheld=0
    for out in council.get("prediction_view",{}).get("predictions",[]):
        if out["tier"]!="goblin":
            continue
        uid=out["id"]
        if uid in saved:
            if identity(out)!=identity(saved[uid]):
                raise ValueError("Discordant combined Goblin offer identity")
            continue
        vector=vectors.get(uid)
        receipt=original.get(uid)
        version=versions.get(out.get("display_version_id"))
        if (not vector or vector.get("council_status")!="eligible" or not receipt or not version
                or identity(out)!=identity(vector,"game") or identity(out)!=identity(receipt["candidate"])
                or identity(out)!=identity(version["candidate"])
                or version["model_evidence"]["forecast_captured_at"]!=out["original_forecast_at"]
                or out["projection"]!=vector["models"]["E"]):
            withheld+=1
            continue
        r={k:out[k] for k in ("id","game_id","player_id","stat","start","line","side","display_version_id")}
        r.update(models=vector["models"],vector_saved_at=vector["vector_saved_at"],
                 vector_digest=vector["vector_digest"],frozen_at=now.isoformat())
        r["sha256"]=seal(r)
        if not verified(r,now):
            withheld+=1
            continue
        saved[uid]=r
    return saved,dict(schema=SCHEMA,research_only=True,frozen_offers=len(saved),
        withheld_current=withheld,games=grade_games(saved,settled),
        note="First genuinely published eligible combined Goblin vector per verified offer. All valid finals grade each point forecast. At-line and opposite unoffered leans are not directional picks. No historical reconstruction or official-grade changes.")


def publish(root, write, council, ledger, now):
    path=root/"data/goblin/combined_vectors"
    previous=[]
    for file in sorted(path.glob("*.json")):
        data=json.loads(file.read_text())
        if data.get("schema")!=SCHEMA or not isinstance(data.get("records"),list):
            raise ValueError("Invalid combined Goblin shard")
        for row in data["records"]:
            tip=moment(row.get("start"))
            if not tip or tip.astimezone(ET).date().isoformat()!=file.stem:
                raise ValueError("Mismatched combined Goblin archive day")
        previous.extend(data["records"])
    saved,report=reconcile(council,ledger,previous,now)
    fresh=set(saved)-{r["id"] for r in previous}
    days={moment(saved[k]["start"]).astimezone(ET).date().isoformat() for k in fresh}
    for day in sorted(days):
        records=sorted((r for r in saved.values() if moment(r["start"]).astimezone(ET).date().isoformat()==day),
                       key=lambda r:r["id"])
        write(path/(day+".json"),dict(schema=SCHEMA,records=records))
    return report

def results_snapshot(report, now):
    """Compact, verified display-side totals; one observation per frozen offer."""
    days = {}
    for game in report["games"]:
        day = moment(game["start"]).astimezone(ET).date().isoformat()
        row = days.setdefault(day, Counter())
        grades = game["displayed_side_grades"]
        row.update(games=1, offers=game["offers"], win=grades.get("win", 0),
                   loss=grades.get("loss", 0), push=grades.get("push", 0),
                   void=grades.get("void", 0))
        row["unresolved"] += game["offers"] - sum(grades.get(k, 0) for k in ("win", "loss", "push", "void"))
    return dict(schema="DAMES_NBA_GOBLIN_RESULTS_V1", generated_at=now.isoformat(),
                days=[dict(day=day, **days[day]) for day in sorted(days)[-35:]])
