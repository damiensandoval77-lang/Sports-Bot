"""NBA shared model council, evaluated prospectively on genuine offered lines.

A-E are correlated forecasts, not independent votes. The council score is
an experimental ordering signal, never a calibrated probability. Original
raw, tier-specific learned and sportsbook evidence retain their own meaning.
No provider calls, payout claims, production promotion or wagering.
"""
import copy
import datetime as dt
from collections import Counter, defaultdict

from learning import hit_rate_learning as learn
from iphone_bot.nba_standard_quote_archive import moment, digest

SCHEMA = "DAMES_NBA_MODEL_COUNCIL_V1"
TRIAL = "DAMES_NBA_MODEL_COUNCIL_DAILY_V1"
MODELS = ("A", "B", "C", "D", "E")
FRESH = dt.timedelta(minutes=30)
SIZES = (1, 3, 5)
FLOOR = .65
RISK_FLAGS = {"availability", "rotation"}


def identity(c):
    return (str(c["game_id"]), c["player_id"], c["team"], c["stat"], moment(c["start"]))


def card_identity(c):
    return (str(c["game"]), c["pid"], c["team"], c["stat"], moment(c["start"]))


def vectors(report, now):
    """Only a fresh, exact current model publication can contribute a vector."""
    if not isinstance(report, dict) or report.get("schema") != "DAMES_LEARNING_V1":
        return {}
    saved = moment(report.get("generated"))
    if not saved or not dt.timedelta() <= now-saved <= FRESH:
        return {}
    if not isinstance(report.get("cards"), list):
        return {}
    output, conflicts = {}, set()
    for c in report["cards"]:
        if not isinstance(c, dict) or c.get("sport") != "NBA":
            continue
        try:
            k = card_identity(c)
            start, capture, origin = k[-1], moment(c["capture"]), moment(c["source_forecast_captured_at"])
            if (not all((start, capture, origin)) or not origin <= capture <= saved < start
                    or moment(c["saved"]) != saved or not isinstance(c.get("source_forecast_reference"), str)
                    or not c["source_forecast_reference"]
                    or not isinstance(c["models"], dict) or set(c["models"]) != set(MODELS)
                    or not all(learn.number(v) and 0 <= v < 200 for v in c["models"].values())
                    or not isinstance(c.get("context"), dict)
                    or not isinstance(c["context"].get("flags"), list)
                    or not all(isinstance(v,str) for v in c["context"]["flags"])):
                continue
            # Compact provenance for the council, not a replacement source card.
            vector = dict(game=str(c["game"]), pid=c["pid"], team=c["team"], stat=c["stat"],
                start=c["start"], saved=c["saved"], capture=c["capture"], revision=c["revision"],
                source_forecast_reference=c["source_forecast_reference"],
                source_forecast_captured_at=c["source_forecast_captured_at"],
                models=copy.deepcopy(c["models"]), flags=sorted(set(c["context"]["flags"])),
                context={field:copy.deepcopy(c["context"].get(field)) for field in
                    ("minutes","starter","lineup","prior_games","return_after_gap",
                     "usage_change","position_factor","projected_possessions",
                     "vacated_minutes","tracking","close_minutes","blowout_minutes")},
                memory=copy.deepcopy(c.get("memory")), shift=c.get("shift"),
                line=c.get("line"), side=c.get("side"), market=copy.deepcopy(c.get("market_reference")))
            if k in output and output[k] != vector:
                conflicts.add(k)
            output[k] = vector
        except (KeyError, ValueError, TypeError, AttributeError):
            continue
    return {k:v for k,v in output.items() if k not in conflicts}


def matched_market(vector, offer, now):
    """Never reuse a standard price at a different Goblin threshold or side."""
    market = vector.get("market")
    if not isinstance(market,dict) or market.get("status") != "matched" or market.get("exact_line") is not True:
        return None
    if vector.get("line") != offer["line"] or vector.get("side") != (1 if offer["side"]=="more" else -1):
        return None
    p = market.get("probability")
    books = market.get("books")
    if not learn.probability(p) or not isinstance(books,list) or not books:
        return None
    if any(not isinstance(b,dict) or not moment(b.get("observed_at"))
           or not moment(b.get("captured_at")) or not
           now-FRESH <= moment(b["observed_at"]) <= moment(b["captured_at"]) <= now
           or not learn.probability(b.get("probability")) for b in books):
        return None
    return dict(probability=p, books=len(books), observed_at=market.get("observed_at"))


def usable_profiles(profiles, now):
    return {tier:p for tier,p in profiles.items() if tier in learn.TIERS
            and learn.valid_profile(p,tier,now) and p["bins"]
            and now-moment(p["generated_at"])<=dt.timedelta(minutes=90)}


def order_signal(raw, learned, sportsbook, votes, flags):
    # Preregistered conservative challenger, not a probability or fit.
    # An unvalidated correction may reduce the signal, never inflate it.
    if raw < FLOOR or votes < 4 or RISK_FLAGS.intersection(flags):
        return None
    base = min([raw] + [x for x in (learned,sportsbook) if x is not None])
    return base * votes / len(MODELS)


def describe(record, vector, profiles, now):
    c,e = record["candidate"],record["model_evidence"]
    row = learn.current_descriptor(record, now, now)
    if row is None or c.get("sport")!="NBA" or c.get("tier") not in learn.TIERS:
        return None
    try:
        if (identity(c)!=card_identity(vector) or not moment(vector["saved"])
                or not dt.timedelta()<=now-moment(vector["saved"])<=FRESH
                or not moment(vector["saved"])<moment(c["start"])
                or vector["source_forecast_reference"]!=e["model_reference"]
                # A newer publication can repeat the identical source model
                # and numeric A input. B-E are a separately current calculation;
                # neither source clock may be later than the actual quote.
                or not moment(vector["source_forecast_captured_at"])
                or not moment(vector["source_forecast_captured_at"])<=moment(c["captured_at"])
                or not moment(e["forecast_captured_at"])<=moment(c["captured_at"])
                or set(vector["models"])!=set(MODELS)
                or not all(learn.number(v) and 0<=v<200 for v in vector["models"].values())
                or vector["models"]["A"]!=round(e["projection"],5)):
            return None
        flags=vector["flags"]
        if not isinstance(flags,list) or not all(isinstance(x,str) for x in flags):
            return None
    except (KeyError,TypeError,ValueError,AttributeError):
        return None
    votes = sum((v>row["line"] if row["side"]=="more" else v<row["line"])
                for v in vector["models"].values())
    profile=profiles.get(row["tier"])
    learned=learn.score(row,profile)
    market=matched_market(vector,row,now)
    score=order_signal(row["raw"],learned,market["probability"] if market else None,votes,flags)
    return dict(row, team=c["team"], votes=votes, models=copy.deepcopy(vector["models"]),
        model_revision=vector["revision"], vector_saved_at=vector["saved"], vector_digest=digest(vector),
        learned_win_mass=learned, learned_profile_sha256=profile["sha256"] if learned is not None else None,
        sportsbook=market, risk_flags=flags, council_score=score,
        council_status="eligible" if score is not None else "pass",
        memory_adjustment=(vector.get("memory") or {}).get("adjustment"),
        historical_bias_shift=vector.get("shift"), context=copy.deepcopy(vector.get("context",{})),
        calibrated=False)


def rankings(pool):
    raw = [r for r in pool if r["raw"]>=FLOOR]
    eligible=[r for r in raw if r["council_score"] is not None]
    return {"raw":[r["id"] for r in learn.rank(raw,"raw")],
            "council":[r["id"] for r in learn.rank(eligible,"council_score")]}


def snapshot(records,schedule,now,profiles,report):
    from iphone_bot.hit_rate_daily import slate
    index=vectors(report,now)
    profiles=usable_profiles(profiles,now)
    rows, inputs, rejects = {},{},Counter()
    for record in records:
        try:
            vector=index.get(identity(record["candidate"]))
            row=describe(record,vector,profiles,now) if vector else None
        except (KeyError,TypeError,ValueError,AttributeError):
            row=None
        if row is None:
            rejects["missing_exact_current_A_to_E_vector"]+=1
            continue
        uid=row["id"]
        if uid in rows and (rows[uid]!=row or inputs[uid]["offer"]!=record):
            raise ValueError("Conflicting council offer identity")
        rows[uid]=row
        inputs[uid]={"offer":record,"vector":vector}
    current=sorted(rows.values(),key=lambda r:(r["council_score"] is None,
                -(r["council_score"] or 0),-r["raw"],r["id"]))
    day,games=slate(schedule,now)
    if not games:
        return current,dict(rejects),None
    pool=sorted((r for r in rows.values() if r["game"] in games
                 and moment(r["start"])==games[r["game"]] and r["raw"]>=FLOOR),key=lambda r:r["id"])
    if not pool:
        return current,dict(rejects),None
    ranks=rankings(pool)
    wanted=set(ranks["raw"])|set(ranks["council"])
    trial=learn.seal(dict(schema=TRIAL, day=day, frozen_at=now.isoformat(),
        first_tip=min(games.values()).isoformat(),games={k:v.isoformat() for k,v in sorted(games.items())},
        profiles=copy.deepcopy(profiles),pool=copy.deepcopy(pool),ranks=ranks,
        receipts={uid:copy.deepcopy(inputs[uid]) for uid in sorted(wanted)}))
    return current,dict(rejects),trial


def verify(trial,now):
    from iphone_bot.hit_rate_daily import day_of
    if not learn.intact(trial) or trial.get("schema")!=TRIAL:
        raise ValueError("Modified council trial")
    saved,tip=moment(trial["frozen_at"]),moment(trial["first_tip"])
    games,profiles=trial["games"],trial["profiles"]
    if (not saved or saved>now or not tip or not games or day_of(trial["frozen_at"])!=trial["day"]
            or not dt.timedelta(minutes=2)<=tip-saved<=dt.timedelta(hours=2)
            or min(moment(v) for v in games.values())!=tip
            or any(day_of(v)!=trial["day"] for v in games.values())
            or usable_profiles(profiles,saved)!=profiles):
        raise ValueError("Invalid council trial clock")
    pool={r["id"]:r for r in trial["pool"]}
    if not pool or len(pool)!=len(trial["pool"]):
        raise ValueError("Duplicate council pool")
    for row in pool.values():
        if (row["game"] not in games or moment(row["start"])!=moment(games[row["game"]])
                or moment(row["frozen_at"])!=saved or not learn.probability(row["raw"])
                or row["raw"]<FLOOR or not learn.probability(row["push"])
                or row["side"] not in ("more","less") or set(row["models"])!=set(MODELS)
                or not all(learn.number(v) and 0<=v<200 for v in row["models"].values())
                or not learn.number(row["line"]) or row["tier"] not in learn.TIERS):
            raise ValueError("Invalid council pool row")
        votes=sum((v>row["line"] if row["side"]=="more" else v<row["line"]) for v in row["models"].values())
        learned=learn.score(row,profiles.get(row["tier"]))
        market=row["sportsbook"]["probability"] if row["sportsbook"] else None
        if (market is not None and not learn.probability(market)) or row["votes"]!=votes or row["learned_win_mass"]!=learned or (
                row["council_score"]!=order_signal(row["raw"],learned,market,votes,row["risk_flags"])):
            raise ValueError("Changed council signal")
    ranks=rankings(pool.values())
    if ranks!=trial["ranks"] or set(trial["receipts"])!=set(ranks["raw"])|set(ranks["council"]):
        raise ValueError("Changed council selection")
    for uid,receipt in trial["receipts"].items():
        if describe(receipt["offer"],receipt["vector"],profiles,saved)!=pool[uid]:
            raise ValueError("Changed exact council receipt")
    return trial


def primary_predictions(current,records,report,now):
    """Publish current model predictions by default; never certify a rank score.

    Original offer and grading receipts are untouched. An equivalent A input
    from a different prequote timestamp is explicit in the public evidence.
    """
    offers={r["id"]:r for r in records}
    index=vectors(report,now)
    rows=[]
    for row in current:
        if row["council_status"]!="eligible" or row["council_score"] is None:
            continue
        record=offers[row["id"]]
        c,e=record["candidate"],record["model_evidence"]
        if (not isinstance(c.get("player"),str) or not c["player"].strip()
                or not isinstance(c.get("fixture"),str)
                or c.get("source")!="prizepicks_partner"
                or not c.get("provider_projection_id")):
            continue
        vector=index[identity(c)]
        rows.append(dict(id=row["id"],player=c["player"],player_id=row["player_id"],
            game_id=row["game"],team=row["team"],fixture=c["fixture"],start=row["start"],
            stat=row["stat"],tier=row["tier"],line=row["line"],side=row["side"].capitalize(),
            source=c["source"],provider_projection_id=str(c["provider_projection_id"]),
            display_version_id=record.get("display_version_id"),
            captured_at=c["captured_at"],observed_at=c["observed_at"],
            projection=row["models"]["E"],source_projection=row["projection"],
            original_forecast_at=e["forecast_captured_at"],
            vector_forecast_at=vector["source_forecast_captured_at"],
            raw_estimate=row["raw"],rank_score=row["council_score"],models_agree=row["votes"],
            learned_win_mass=row["learned_win_mass"],exact_sportsbook=row["sportsbook"] is not None,
            validated=False))
    return dict(schema="DAMES_COMBINED_NBA_PREDICTIONS_V1",mode="default_nba_predictions",
        generated_at=now.isoformat(),validated=False,automatic_wagers=False,
        evaluated=len(current),passes=sum(r["council_status"]=="pass" for r in current),
        predictions=rows,note="Combined model predictions; rank score is not a hit probability.")


def build(ledger,records,schedule,now,profiles,report,settle):
    current,rejections,fresh=snapshot(records,schedule,now,profiles,report)
    history=ledger.get("council_daily_trials",[])
    if not isinstance(history,list):
        raise ValueError("Malformed council trial ledger")
    days={}
    for trial in history:
        verify(trial,now)
        if trial["day"] in days:
            raise ValueError("Duplicate council trial day")
        days[trial["day"]]=trial
    if fresh is not None and fresh["day"] not in days:
        days[fresh["day"]]=verify(fresh,now)
    if days:
        ledger["council_daily_trials"]=[days[k] for k in sorted(days)]
    aggregates={str(k):{arm:[] for arm in ("raw","council")} for k in SIZES}
    full,resolved=Counter(),Counter()
    daily=[]
    for day,trial in sorted(days.items()):
        pool={r["id"]:r for r in trial["pool"]}
        outcomes={}
        for uid,receipt in trial["receipts"].items():
            grade=settle({**receipt["offer"],"frozen_at":trial["frozen_at"]})
            outcomes[uid]=dict(pool[uid],status=grade["status"],actual=grade.get("actual"))
        detail={}
        for k in SIZES:
            key=str(k)
            pair={a:[outcomes[uid] for uid in trial["ranks"][a][:k]] for a in ("raw","council")}
            if all(len(v)==k for v in pair.values()):
                full[key]+=1
                if all(r["status"] in learn.TERMINAL for v in pair.values() for r in v):
                    resolved[key]+=1
                    for a,v in pair.items():
                        aggregates[key][a].extend(v)
            detail[key]={a:learn.summarize(v) for a,v in pair.items()}
        daily.append(dict(day=day, frozen_at=trial["frozen_at"],offer_count=len(pool),top=detail))
    totals={k:dict(full_size_days=full[k],resolved_days=resolved[k],
              **{a:learn.summarize(v) for a,v in pair.items()}) for k,pair in aggregates.items()}
    return dict(schema=SCHEMA,research_only=True,validated=False,applied_to_picks=False,
        models=list(MODELS),eligible=sum(r["council_score"] is not None for r in current),
        comparable=len(current),withheld=rejections,profiles_supported=sorted(usable_profiles(profiles,now)),
        learned_score_available=sum(r["learned_win_mass"] is not None for r in current),
        exact_sportsbook_available=sum(r["sportsbook"] is not None for r in current),
        current=current,prediction_view=primary_predictions(current,records,report,now),
        frozen_days=len(days),days=daily,top=totals,additional_provider_requests=0,
        note="A-E forecasts are correlated. Raw chance, tier-specific learned win mass and matched sportsbook evidence remain separate; council score is an unvalidated conservative ranking signal. The historical easier-threshold replay is not an offered Goblin hit rate. No promotion, real-money picks or payout inference.")
