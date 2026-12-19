"""Outcome-trained ranking research. Original exact-line evidence only.

Standard and Goblin histories are separate. No odds calls, live pick changes,
promotion, or payout assumptions. Historical splits are diagnostic; the daily
shadow is genuinely frozen before first tip and never refitted after selection.
"""
import copy
import datetime as dt
import math
from collections import Counter, defaultdict
from statistics import fmean

from iphone_bot.nba_standard_quote_archive import digest, moment

SCHEMA = "DAMES_HIT_RATE_LEARNING_V1"
PROFILE = "DAMES_HIT_RATE_PROFILE_V1"
TRIAL = "DAMES_HIT_RATE_LEARNED_DAILY_V1"
TIERS = ("standard", "goblin")
STATS = ("PTS", "REB", "AST", "PRA")
PLAYED = {"win", "loss", "push"}
TERMINAL = PLAYED | {"void"}
OUTCOMES = TERMINAL | {"pending", "overdue", "conflicting"}
MIN_ROWS, MIN_GAMES = 200, 20
MIN_BIN_ROWS, MIN_BIN_GAMES = 25, 8
TEST_ROWS, TEST_GAMES = 50, 8
EMBARGO = dt.timedelta(hours=12)
SIZES = (1, 3, 5)
RAW_FLOOR = .65


def number(x):
    return type(x) in (int, float) and math.isfinite(x)


def probability(x):
    return number(x) and 0 <= x <= 1


def seal(value):
    return {**value, "sha256": digest(value)}


def intact(value):
    return isinstance(value, dict) and value.get("sha256") == digest(
        {k: v for k, v in value.items() if k != "sha256"})


def family(tier, evidence):
    p = evidence.get("probability")
    if tier not in TIERS or not isinstance(p, dict):
        return None
    conditioning = p.get("conditioning") or {}
    if not isinstance(conditioning, dict):
        return None
    parts = [tier, evidence.get("stat"), p.get("method"),
             evidence.get("model_reference"),
             conditioning.get("parent_reference_id", p.get("reference_id"))]
    if (parts[1] not in STATS or not all(isinstance(x, str) and x for x in parts)
            or p.get("model_reference") != evidence.get("model_reference")):
        return None
    return "|".join(parts)


def descriptor(tier, uid, game, start, side, line, evidence, frozen_at, now):
    """Only fields known when the original offer was frozen."""
    start_at, saved, forecast = map(moment, (start, frozen_at, evidence.get("forecast_captured_at")))
    key = family(tier, evidence)
    side = str(side).lower()
    p = evidence.get("probability") or {}
    raw, push = p.get(side), p.get("push")
    player = str(evidence.get("player_id", ""))
    projection = evidence.get("projection")
    if (not key or not all((start_at, saved, forecast))
            or not forecast <= saved <= now or not saved < start_at
            or not uid or not game or not player.isdecimal()
            or side not in ("more", "less") or not probability(raw) or not probability(push)
            or raw + push > 1 + 1e-9 or not number(line) or not number(projection)):
        return None
    return dict(id=str(uid), game=str(game), start=start_at.isoformat(), frozen_at=saved.isoformat(),
                player_id=player, stat=evidence["stat"], tier=tier, side=side, line=line,
                projection=projection, raw=raw, push=push, family=key)


def sample(tier, uid, game, start, side, line, evidence, frozen_at, result, now):
    row = descriptor(tier, uid, game, start, side, line, evidence, frozen_at, now)
    if row is None:
        return None
    status = result.get("status")
    if status == "GRADED_RESEARCH":
        status = {"HIT": "win", "MISS": "loss", "PUSH": "push"}.get(result.get("direction_result"))
    elif status in ("VOID_VERIFIED_DNP", "EXCLUDED_VERIFIED_TRANSFER"):
        status = "void"
    elif status == "PENDING_VERIFIED_FINAL":
        status = "overdue" if now - moment(row["start"]) > EMBARGO else "pending"
    elif status == "CONFLICTING_FINAL_EVIDENCE":
        status = "conflicting"
    if status not in OUTCOMES:
        return None
    actual = result.get("actual")
    proof = result.get("final_evidence")
    if status in PLAYED:
        if (not number(actual) or not isinstance(proof, list) or not proof
                or now <= moment(row["start"])):
            return None
        expected = ("push" if actual == line else
                    "win" if (actual > line) == (row["side"] == "more") else "loss")
        if status != expected:
            return None
    return dict(row, status=status, actual=actual if status in PLAYED else None,
                final_digest=digest(proof) if status in PLAYED else None)


def deduplicate(rows):
    # Choose without using outcomes: earliest immutable forecast, then raw
    # estimate and ID on ties. Multiple thresholds never multiply a player/stat.
    by_key = {}
    for row in rows:
        if row is None:
            continue
        key = (row["tier"], row["game"], row["player_id"], row["stat"])
        order = (moment(row["frozen_at"]), -row["raw"], row["id"])
        if key not in by_key or order < by_key[key][0]:
            by_key[key] = (order, row)
    return sorted((v[1] for v in by_key.values()), key=lambda r: (r["start"], r["id"]))


def summarize(rows):
    counts = Counter(r["status"] for r in rows)
    played = [r for r in rows if r["status"] in PLAYED]
    decided = counts["win"] + counts["loss"]
    wins = counts["win"]
    return dict(records=len(rows), games=len({r["game"] for r in rows}),
                wins=wins, losses=counts["loss"], pushes=counts["push"], voids=counts["void"],
                pending=counts["pending"], overdue=counts["overdue"], conflicting=counts["conflicting"],
                hit_rate=wins / decided if decided else None,
                win_mass=wins / len(played) if played else None,
                mean_raw=fmean(r["raw"] for r in played) if played else None,
                mean_projection_error=fmean(r["projection"] - r["actual"] for r in played)
                if played else None)


def bucket(p):
    return str(min(9, int(p * 10)))


def fit(rows, tier, asof):
    rows = deduplicate(rows)
    train = [r for r in rows if r["tier"] == tier and r["status"] in PLAYED
             and moment(r["start"]) <= asof - EMBARGO
             and moment(r["frozen_at"]) <= asof]
    summary = summarize(train)
    groups = defaultdict(list)
    for row in train:
        groups[(row["family"], bucket(row["raw"]))].append(row)
    bins = {}
    if len(train) >= MIN_ROWS and summary["games"] >= MIN_GAMES:
        for (key, b), values in sorted(groups.items()):
            games = defaultdict(list)
            for row in values:
                games[row["game"]].append(row)
            if len(values) < MIN_BIN_ROWS or len(games) < MIN_BIN_GAMES:
                continue
            # Equal vote per game. Five pseudo-games shrink toward the original
            # raw estimate; the challenger learns win mass, not projection MAE.
            observed = fmean(fmean(r["status"] == "win" for r in g) for g in games.values())
            raw = fmean(fmean(r["raw"] for r in g) for g in games.values())
            learned = (len(games) * observed + 5 * raw) / (len(games) + 5)
            bins.setdefault(key, {})[b] = dict(samples=len(values), games=len(games),
                observed_win_mass=observed, mean_raw=raw, score=learned)
    return seal(dict(schema=PROFILE, tier=tier, research_only=True, validated=False,
        generated_at=asof.isoformat(), through=max((r["start"] for r in train), default=None),
        training=summary, source_digest=digest(train), bins=bins))


def valid_profile(p, tier, now):
    try:
        if (not intact(p) or p.get("schema") != PROFILE or p.get("tier") != tier
                or p.get("research_only") is not True or p.get("validated") is not False
                or not moment(p.get("generated_at")) or moment(p["generated_at"]) > now
                or not isinstance(p.get("bins"), dict)):
            return False
        if p["bins"] and (p["training"]["records"] < MIN_ROWS or p["training"]["games"] < MIN_GAMES
                or not moment(p.get("through"))
                or moment(p["through"]) > moment(p["generated_at"]) - EMBARGO):
            return False
        for key, bins in p["bins"].items():
            if not key.startswith(tier + "|") or not isinstance(bins, dict):
                return False
            for b, row in bins.items():
                if (b not in tuple(map(str, range(10))) or row["samples"] < MIN_BIN_ROWS
                        or row["games"] < MIN_BIN_GAMES or row["games"] > row["samples"]
                        or not all(probability(row[k]) for k in ("score", "observed_win_mass", "mean_raw"))
                        or abs(row["score"] - (row["games"] * row["observed_win_mass"] +
                            5 * row["mean_raw"]) / (row["games"] + 5)) > 1e-12):
                    return False
        return True
    except (KeyError, TypeError, ValueError, AttributeError):
        return False


def score(row, profile):
    if not profile or profile.get("tier") != row["tier"] or not probability(row["raw"]):
        return None
    b = profile["bins"].get(row["family"], {}).get(bucket(row["raw"]))
    return b["score"] if b else None


def rank(rows, field, k=5):
    result, seen = [], set()
    for row in sorted(rows, key=lambda r: (-r[field], r["tier"] != "standard", r["id"])):
        if row["player_id"] not in seen:
            seen.add(row["player_id"])
            result.append(row)
            if len(result) == k:
                break
    return result


def compare_groups(rows, group):
    pools = defaultdict(list)
    for row in rows:
        pools[row[group]].append(row)
    result = {}
    for k in SIZES:
        raw, learned = [], []
        complete = resolved = 0
        for pool in pools.values():
            a, b = rank(pool, "raw", k), rank(pool, "learned", k)
            if len(a) != k or len(b) != k:
                continue
            complete += 1
            if all(r["status"] in TERMINAL for r in a + b):
                resolved += 1
                raw.extend(a)
                learned.extend(b)
        result[str(k)] = dict(full_size_groups=complete, resolved_groups=resolved,
                              raw=summarize(raw), learned=summarize(learned))
    return result


def walk_forward(rows, tier, now):
    """Chronological diagnostic for every historically supportable fixture.

    A fixed 75% boundary can leave fewer than 20 earlier completed games.
    Keep that original diagnostic, but also evaluate each eligible later
    fixture once. Fit only from distinct prior games with a 12-hour embargo
    at the earliest original freeze of that fixture. Historical final
    availability as of that instant is not independently attested, so this
    is not a prospective result or a new promotion criterion.
    """
    rows = [r for r in deduplicate(rows) if r["tier"] == tier]
    groups = defaultdict(list)
    for row in rows:
        if row["status"] in TERMINAL and moment(row["start"]) <= now - EMBARGO:
            groups[row["game"]].append(row)
    supported, folds, withheld = [], [], Counter()
    # A fixture is never included in its own training, even if a malformed
    # later capture or an alternate threshold exists elsewhere in the archive.
    for game, group in sorted(groups.items(), key=lambda kv: (
            min(moment(r["frozen_at"]) for r in kv[1]), kv[0])):
        cutoff = min(moment(r["frozen_at"]) for r in group)
        earlier = [r for r in rows if r["game"] != game and
                   moment(r["start"]) <= cutoff - EMBARGO and moment(r["frozen_at"]) <= cutoff]
        profile = fit(earlier, tier, cutoff)
        scored = []
        for row in group:
            if row["status"] not in PLAYED:
                withheld["not_played"] += 1
                continue
            if profile["training"]["records"] < MIN_ROWS or profile["training"]["games"] < MIN_GAMES:
                withheld["insufficient_earlier_training"] += 1
                continue
            learned = score(row, profile)
            if learned is None:
                withheld["unsupported_exact_family_bin"] += 1
                continue
            scored.append(dict(row, learned=learned))
        supported.extend(scored)
        folds.append(dict(game=game, cutoff=cutoff.isoformat(),
            training_games=profile["training"]["games"], training_records=profile["training"]["records"],
            training_through=profile["through"], profile_sha256=profile["sha256"],
            tested=len(scored), eligible_played=sum(r["status"] in PLAYED for r in group)))
    def brier(field):
        return fmean((r[field] - (r["status"] == "win")) ** 2 for r in supported) if supported else None
    # Compare ranking on the exact same support and raw floor in both arms.
    return dict(protocol="expanding_fixture_walk_forward_diagnostic_v1",
        research_only=True, validated=False, applied_to_picks=False,
        tested=summarize(supported), candidate_games=len(groups),
        withheld=dict(withheld), folds=folds,
        sufficient_test_evidence=(len(supported) >= TEST_ROWS and
            len({r["game"] for r in supported}) >= TEST_GAMES),
        raw_brier=brier("raw"), learned_brier=brier("learned"),
        top_per_game=compare_groups([r for r in supported if r["raw"] >= RAW_FLOOR], "game"),
        note="One fixture evaluated once; only earlier original frozen evidence and verified finals, same exact model-family/bin support, unchanged 200/20 and 25/8 thresholds. Retrospective diagnostic; no claim of historical as-of final arrival or live calibration.")


def analyze(rows, tier, now):
    rows = [r for r in deduplicate(rows) if r["tier"] == tier]
    profile = fit(rows, tier, now)
    eligible = [r for r in rows if moment(r["start"]) <= now - EMBARGO]
    times = sorted({moment(r["start"]) for r in eligible})
    boundary = times[int(len(times) * .75)] if len(times) > 1 else None
    train = [r for r in eligible if boundary and moment(r["start"]) <= boundary - EMBARGO]
    test = [r for r in eligible if boundary and moment(r["start"]) >= boundary]
    # Same immutable earlier-only mapping for all later rows in this replay.
    train_games = {r["game"] for r in train}
    test = [r for r in test if r["game"] not in train_games]
    old = fit(train, tier, boundary) if boundary else None
    supported = []
    for r in test:
        learned = score(r, old)
        if learned is not None:
            supported.append(dict(r, learned=learned))
    played = [r for r in supported if r["status"] in PLAYED]
    def brier(field):
        return fmean((r[field] - (r["status"] == "win")) ** 2 for r in played) if played else None
    top = compare_groups([r for r in supported if r["raw"] >= RAW_FLOOR], "game")
    audit = defaultdict(list)
    players = defaultdict(list)
    for row in rows:
        audit["market:" + row["stat"]].append(row)
        audit["side:" + row["side"]].append(row)
        audit["raw_bin:" + bucket(row["raw"])].append(row)
        players[row["player_id"] + ":" + row["stat"]].append(row)
    player_rows = [{"player_stat": key, **summarize(v)} for key, v in players.items()
                   if sum(r["status"] in ("win", "loss") for r in v) >= 5]
    player_rows.sort(key=lambda r: (-r["losses"], r["player_stat"]))
    sufficient = len(played) >= TEST_ROWS and len({r["game"] for r in played}) >= TEST_GAMES
    return dict(schema=SCHEMA, tier=tier, research_only=True, validated=False, applied_to_picks=False,
        original_samples=len(rows), outcomes=summarize(rows), profile=profile,
        loss_audit={k: summarize(v) for k, v in sorted(audit.items())},
        repeated_player_loss_review=player_rows[:20],
        historical_holdout=dict(protocol="chronological_diagnostic_only", boundary=boundary.isoformat() if boundary else None,
            train=summarize([r for r in train if r["status"] in PLAYED]), later=summarize(test),
            supported=summarize(supported), sufficient_test_evidence=sufficient,
            raw_brier=brier("raw"), learned_brier=brier("learned"), top_per_game=top),
        historical_walk_forward=walk_forward(rows, tier, now),
        requirements=dict(training_examples_needed=max(0, MIN_ROWS-profile["training"]["records"]),
            training_games_needed=max(0, MIN_GAMES-profile["training"]["games"]),
            future_examples_minimum=TEST_ROWS, future_games_minimum=TEST_GAMES),
        note="Descriptive historical replay, not as-of historical calibration. Pushes are non-wins for Brier and separate for hit rate; voids are excluded from scoring. No invented Goblin offers, promotion, or payout claims.")


def current_descriptor(record, saved, now):
    c, e = record["candidate"], record["model_evidence"]
    if not moment(c.get("captured_at")) or not moment(e.get("forecast_captured_at")):
        return None
    if not moment(e["forecast_captured_at"]) <= moment(c["captured_at"]) <= saved:
        return None
    if saved - moment(c["captured_at"]) > dt.timedelta(minutes=30):
        return None
    row = descriptor(c["tier"], record["id"], c["game_id"], c["start"],
        c["side"], c["line"], e, saved.isoformat(), now)
    if row is None or c.get("player_id") != row["player_id"] or c.get("stat") != row["stat"]:
        return None
    if (c.get("probability") or {}).get("value") != row["raw"]:
        return None
    return row


def shadow_snapshot(records, schedule, now, profiles):
    from iphone_bot.hit_rate_daily import slate
    day, games = slate(schedule, now)
    if not games:
        return None
    profiles = {tier: p for tier, p in profiles.items() if tier in TIERS
                and valid_profile(p, tier, now) and p["bins"]
                and now - moment(p["generated_at"]) <= dt.timedelta(minutes=90)}
    pool, receipt = {}, {}
    for record in records:
        row = current_descriptor(record, now, now)
        if (row is None or row["game"] not in games or moment(row["start"]) != games[row["game"]]
                or row["raw"] < RAW_FLOOR):
            continue
        learned = score(row, profiles.get(row["tier"]))
        if learned is None:
            continue
        uid = row["id"]
        if uid in pool and (pool[uid] != dict(row, learned=learned) or receipt[uid] != record):
            raise ValueError("Conflicting shadow offer identity")
        pool[uid] = dict(row, learned=learned)
        receipt[uid] = record
    if not pool:
        return None
    rows = sorted(pool.values(), key=lambda r: r["id"])
    ranks = {field: [r["id"] for r in rank(rows, field)] for field in ("raw", "learned")}
    wanted = set(ranks["raw"]) | set(ranks["learned"])
    return seal(dict(schema=TRIAL, day=day, frozen_at=now.isoformat(),
        first_tip=min(games.values()).isoformat(), games={k:v.isoformat() for k,v in sorted(games.items())},
        profiles=copy.deepcopy(profiles), pool=rows, ranks=ranks,
        receipts={k:copy.deepcopy(receipt[k]) for k in sorted(wanted)}))


def validate_trial(trial, now):
    from iphone_bot.hit_rate_daily import day_of
    if not intact(trial) or trial.get("schema") != TRIAL:
        raise ValueError("Modified learned daily trial")
    saved, first = moment(trial["frozen_at"]), moment(trial["first_tip"])
    games, profiles = trial["games"], trial["profiles"]
    if (not saved or saved > now or not first or not games or day_of(trial["frozen_at"]) != trial["day"]
            or not dt.timedelta(minutes=2) <= first - saved <= dt.timedelta(hours=2)
            or min(moment(v) for v in games.values()) != first
            or any(day_of(v) != trial["day"] for v in games.values())
            or not profiles or any(not valid_profile(p, t, saved)
                or saved - moment(p["generated_at"]) > dt.timedelta(minutes=90) for t,p in profiles.items())):
        raise ValueError("Invalid learned daily trial timing or profiles")
    pool = {r["id"]: r for r in trial["pool"]}
    if not pool or len(pool) != len(trial["pool"]):
        raise ValueError("Duplicate learned daily offer")
    for row in pool.values():
        if (row["game"] not in games or moment(games[row["game"]]) != moment(row["start"])
                or moment(row["frozen_at"]) != saved or not probability(row["raw"])
                or row["raw"] < RAW_FLOOR or not probability(row["learned"])
                or score(row, profiles.get(row["tier"])) != row["learned"]):
            raise ValueError("Invalid learned daily ranking input")
    ranks = {field:[r["id"] for r in rank(pool.values(),field)] for field in ("raw","learned")}
    if trial["ranks"] != ranks or set(trial["receipts"]) != set(ranks["raw"]) | set(ranks["learned"]):
        raise ValueError("Changed learned daily ranking membership")
    for uid, record in trial["receipts"].items():
        row = current_descriptor(record, saved, now)
        if row is None or pool[uid] != dict(row, learned=score(row, profiles.get(row["tier"]))):
            raise ValueError("Changed learned daily receipt")
    return trial


def daily_shadow(ledger, records, schedule, now, profiles, settle):
    from iphone_bot.hit_rate_daily import day_of
    history = ledger.get("learned_daily_trials", [])
    if not isinstance(history, list):
        raise ValueError("Malformed learned daily ledger")
    days = {}
    for trial in history:
        validate_trial(trial, now)
        if trial["day"] in days:
            raise ValueError("Duplicate learned daily trial")
        days[trial["day"]] = trial
    day = day_of(now.isoformat())
    if day not in days:
        new = shadow_snapshot(records, schedule, now, profiles)
        if new is not None:
            days[day] = validate_trial(new, now)
    if days:
        ledger["learned_daily_trials"] = [days[d] for d in sorted(days)]
    aggregates = {str(k): {f:[] for f in ("raw","learned")} for k in SIZES}
    full = Counter()
    completed = Counter()
    public = []
    for day, trial in sorted(days.items()):
        outcomes = {}
        for uid, record in trial["receipts"].items():
            grade = settle({**record, "frozen_at":trial["frozen_at"]})
            outcomes[uid] = dict(next(r for r in trial["pool"] if r["id"]==uid),
                status=grade["status"], actual=grade.get("actual"))
        detail = {}
        for k in SIZES:
            key = str(k)
            pair = {f:[outcomes[uid] for uid in trial["ranks"][f][:k]] for f in ("raw","learned")}
            if all(len(v)==k for v in pair.values()):
                full[key] += 1
                if all(r["status"] in TERMINAL for v in pair.values() for r in v):
                    completed[key] += 1
                    for f, v in pair.items():
                        aggregates[key][f].extend(v)
            detail[key] = {f:summarize(v) for f,v in pair.items()}
        public.append(dict(day=day, frozen_at=trial["frozen_at"], supported_candidates=len(trial["pool"]),
                           tiers=sorted({r["tier"] for r in trial["pool"]}), top=detail))
    top = {k:dict(full_size_days=full[k], resolved_days=completed[k],
                    **{f:summarize(v) for f,v in values.items()}) for k,values in aggregates.items()}
    return dict(schema=TRIAL, research_only=True, validated=False, applied_to_picks=False,
        frozen_days=len(days), days=public, top=top,
        supported_tiers=sorted(t for t,p in profiles.items() if valid_profile(p,t,now) and p["bins"]),
        note="Same supported exact-offer pool and raw 65% research floor for both arms; one player per day, no posttip fill. Full-size days counted only after both arms resolve. Different from the unrestricted raw daily tracker. No promotion or wagering.")


def standard_profile(report, now):
    try:
        p = report["nba_frozen_probability_review"]["hit_rate_learning"]["profile"]
        if (valid_profile(p, "standard", now) and moment(report["generated"]) == moment(p["generated_at"])
                and now - moment(p["generated_at"]) <= dt.timedelta(minutes=90)):
            return p
    except (KeyError, TypeError, ValueError, AttributeError):
        pass
    return None
