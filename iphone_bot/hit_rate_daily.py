"""One immutable pre-first-tip daily comparison of the returned NBA scope.

Research only. No odds requests, wagering, postgame selection, or promotion.
The daily top-k cohorts are different from rolling per-game trials.
"""
import copy
import datetime as dt
import math
from zoneinfo import ZoneInfo

from iphone_bot.nba_market_projection_join import when
from iphone_bot.nba_standard_quote_archive import digest

SCHEMA = "DAMES_HIT_RATE_DAILY_V1"
ET = ZoneInfo("America/New_York")
SIZES = (1, 3, 5)
ARMS = ("standard", "combined")
TERMINAL = {"win", "loss", "push", "void"}
PLAYED = {"win", "loss", "push"}
THRESHOLD = .65


def day_of(value):
    stamp = when(value)
    return stamp.astimezone(ET).date().isoformat() if stamp else None


def describe(record):
    c = record["candidate"]
    return dict(id=c["id"], player_id=c["player_id"], game_id=c["game_id"],
                start=c["start"], tier=c["tier"], line=c["line"], side=c["side"],
                stat=c["stat"], estimate=c["probability"]["value"])


def ranks(pool, arm):
    """Rank the pregame candidate pool, never final scores; one per player/day."""
    column = "baseline" if arm == "standard" else "selected"
    eligible = []
    for row in pool:
        c = row[column]
        if c is None:
            continue
        p = c["estimate"]
        if isinstance(p, (float, int)) and not isinstance(p, bool) and math.isfinite(p) and THRESHOLD <= p <= 1:
            eligible.append((row["family"], c))
    eligible.sort(key=lambda pair: (-pair[1]["estimate"], pair[1]["tier"] != "standard", pair[0]))
    seen, result = set(), []
    for family, c in eligible:
        if c["player_id"] in seen:
            continue
        seen.add(c["player_id"])
        result.append(family)
        if len(result) == max(SIZES):
            break
    return result


def slate(schedule, now):
    """Use only the current, complete scheduled fixture set before ANY tip."""
    day = now.astimezone(ET).date().isoformat()
    generated = when(schedule.get("generated_at"))
    games = schedule.get("games")
    if (schedule.get("coverage_complete") is not True or day not in (schedule.get("dates_eastern") or [])
            or not generated or not generated <= now <= generated + dt.timedelta(hours=12)
            or not isinstance(games, list)):
        return day, None
    current = {}
    for g in games:
        if not isinstance(g, dict) or not when(g.get("start")):
            return day, None
        start = when(g["start"])
        if g.get("date_eastern") == day and day_of(g["start"]) != day:
            return day, None
        if day_of(g["start"]) != day:
            continue
        gid = str(g.get("id") or "")
        if (not gid or gid in current or g.get("game_state") != "pre"
                or g.get("date_eastern", day) != day):
            return day, None
        current[gid] = start
    if not current:
        return day, None
    lead = min(current.values()) - now
    if not dt.timedelta(minutes=2) <= lead <= dt.timedelta(hours=2):
        return day, None
    return day, current


def snapshot(records, schedule, now):
    day, games = slate(schedule, now)
    if not games:
        return None
    pool, by_family = [], {}
    for family, baseline, selected in records:
        c = baseline["candidate"]
        if c["game_id"] not in games or when(c["start"]) != games[c["game_id"]]:
            continue
        capture = when(c["captured_at"])
        if not capture or not capture <= now < games[c["game_id"]] or now - capture > dt.timedelta(minutes=30):
            continue
        if family in by_family:
            raise ValueError("Duplicate daily ranking family")
        if selected is not None:
            s = selected["candidate"]
            if any(s[k] != c[k] for k in ("sport", "player_id", "game_id", "start", "stat", "team", "captured_at")):
                raise ValueError("Daily selection identity mismatch")
        pool.append(dict(family=family, baseline=describe(baseline),
                         selected=describe(selected) if selected else None))
        by_family[family] = (baseline, selected)
    # Missing source coverage is not a PASS. Wait for an actual comparator.
    if not pool:
        return None
    pool.sort(key=lambda r: r["family"])
    ranked = {arm: ranks(pool, arm) for arm in ARMS}
    retained = sorted(set(ranked["standard"]) | set(ranked["combined"]))
    receipts = {}
    for family in retained:
        b, s = by_family[family]
        receipts[family] = dict(baseline=copy.deepcopy(b),
                                selected=copy.deepcopy(s) if family in ranked["combined"] else None)
    result = dict(schema=SCHEMA, day=day, frozen_at=now.isoformat(),
                  first_tip=min(games.values()).isoformat(),
                  schedule_games={k: v.isoformat() for k,v in sorted(games.items())},
                  comparable_games=sorted({r["baseline"]["game_id"] for r in pool}),
                  pool=pool, ranks=ranked, receipts=receipts,
                  minimum_raw_estimate=THRESHOLD, provider_board_complete=False)
    result["sha256"] = digest(result)
    return result


def validate(row):
    saved = when(row.get("frozen_at"))
    first = when(row.get("first_tip"))
    if (row.get("schema") != SCHEMA
            or row.get("sha256") != digest({k:v for k,v in row.items() if k != "sha256"})
            or not saved or not first or row.get("day") != day_of(row["frozen_at"])
            or not dt.timedelta(minutes=2) <= first-saved <= dt.timedelta(hours=2)
            or row.get("minimum_raw_estimate") != THRESHOLD
            or row.get("provider_board_complete") is not False):
        raise ValueError("Changed or invalid frozen daily ranking")
    pool = row["pool"]
    mapping = {p["family"]:p for p in pool}
    games = row["schedule_games"]
    if (not pool or len(mapping) != len(pool) or not games
            or any(day_of(v) != row["day"] or when(v) < first for v in games.values())
            or min(when(v) for v in games.values()) != first
            or any(p["baseline"]["game_id"] not in games
                   or when(p["baseline"]["start"]) != when(games[p["baseline"]["game_id"]])
                   for p in pool)):
        raise ValueError("Invalid daily ranking pool")
    expected = {a:ranks(pool, a) for a in ARMS}
    wanted = set(expected["standard"]) | set(expected["combined"])
    if row["ranks"] != expected or set(row["receipts"]) != wanted:
        raise ValueError("Changed daily ranking membership")
    for family, records in row["receipts"].items():
        p = mapping[family]
        if describe(records["baseline"]) != p["baseline"]:
            raise ValueError("Changed standard ranking receipt")
        if family in expected["combined"]:
            if not records["selected"] or describe(records["selected"]) != p["selected"]:
                raise ValueError("Changed combined ranking receipt")
        elif records["selected"] is not None:
            raise ValueError("Unexpected selected ranking receipt")
        for record in records.values():
            if record is not None:
                c = record["candidate"]
                if not when(c["captured_at"]) <= saved < when(c["start"]):
                    raise ValueError("Posttip daily ranking receipt")
    return row


def build(ledger, records, schedule, now, settle, summarize):
    old = ledger.get("daily_rank_trials", [])
    if not isinstance(old, list):
        raise ValueError("Malformed daily ranking ledger")
    days = {}
    for row in old:
        validate(row)
        if row["day"] in days:
            raise ValueError("Duplicate frozen daily rank date")
        days[row["day"]] = row
    day = now.astimezone(ET).date().isoformat()
    if day not in days:
        fresh = snapshot(records, schedule, now)
        if fresh is not None:
            days[day] = validate(fresh)
    if days:
        ledger["daily_rank_trials"] = [days[d] for d in sorted(days)]
    aggregate = {str(k):{a:[] for a in (*ARMS,"paired_standard","paired_combined")} for k in SIZES}
    full = {str(k):{a:0 for a in ARMS} for k in SIZES}
    resolved = copy.deepcopy(full)
    public_days = []
    for date, row in sorted(days.items()):
        outcomes = {}
        for family, records in row["receipts"].items():
            outcomes[family] = {}
            for name, record in records.items():
                if record is not None:
                    result = settle({**record, "frozen_at":row["frozen_at"]})
                    outcomes[family][name] = result
        report = dict(day=date, frozen_at=row["frozen_at"], first_tip=row["first_tip"],
                      scheduled_games=len(row["schedule_games"]),
                      comparable_games=len(row["comparable_games"]),
                      comparator_count=len(row["pool"]), top={})
        for k in SIZES:
            sk = str(k)
            details = {}
            for arm in ARMS:
                ids = row["ranks"][arm][:k]
                col = "baseline" if arm == "standard" else "selected"
                values = [outcomes[i][col] for i in ids]
                details[arm] = dict(available=len(ids), complete_size=len(ids)==k,
                                    results=summarize(values))
                if len(ids)==k:
                    full[sk][arm] += 1
                    resolved[sk][arm] += all(v["status"] in TERMINAL for v in values)
                    aggregate[sk][arm].extend(values)
            if len(row["ranks"]["combined"]) >= k:
                for i in row["ranks"]["combined"][:k]:
                    b,s = outcomes[i]["baseline"],outcomes[i]["selected"]
                    if b["status"] in PLAYED and s["status"] in PLAYED:
                        aggregate[sk]["paired_standard"].append(b)
                        aggregate[sk]["paired_combined"].append(s)
            report["top"][sk] = details
        public_days.append(report)
    top = {}
    for k in SIZES:
        sk = str(k)
        top[sk] = {}
        for arm in ARMS:
            top[sk][arm] = dict(**summarize(aggregate[sk][arm]),
                                full_size_days=full[sk][arm],
                                fully_resolved_days=resolved[sk][arm],
                                insufficient_size_days=len(days)-full[sk][arm])
        for arm in ("paired_standard","paired_combined"):
            top[sk][arm] = summarize(aggregate[sk][arm])
    return dict(schema=SCHEMA, research_only=True, validated=False,
                frozen_days=len(days), top=top, days=public_days,
                note="First nonempty comparable source snapshot in final two hours before earliest Eastern slate tip. One player per day per arm. Returned provider scope may be incomplete. Full-size cohorts only in aggregate; short days are reported, never filled after tip. Pushes and voids are not decisions. No automatic wagers or payout claims.")
