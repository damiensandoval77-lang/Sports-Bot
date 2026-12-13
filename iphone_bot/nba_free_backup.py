"""One bounded NBA backup page; publish a small app view, never vendor data."""
import datetime as dt
import json
import os
from pathlib import Path
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

from iphone_bot import fetch_prizepicks as provider
from iphone_bot.one_time_prizepicks_recovery import NoRedirect, validate_board

DAY = "2026-12-12"
ID = "nba-2026-12-12-free-backup"
SIZE = 1000
MAX_COST = 10
ET = ZoneInfo("America/New_York")
RECEIPT = Path("docs/nba_free_backup_receipt.json")
PUBLIC = Path("docs/dames-picks/nba-free-backup.json")
ACCOUNT_EVIDENCE = Path("docs/prizepicks_topup_probe.json")


def clock():
    return dt.datetime.now(dt.timezone.utc)


def read(path):
    return json.loads(path.read_text())


def write(path, obj):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")
    tmp.replace(path)


def date(stamp):
    return stamp.astimezone(ET).date().isoformat()


def allowance(evidence, now):
    observed = provider.timeparse(evidence.get("checked_at"))
    balance = evidence.get("remaining_credits_header")
    # Account owner verified 100 unused monthly credits on Dec 12; the
    # single contact using this repository's key then debited one credit.
    # Do not use an arbitrary account receipt or an old monthly cycle.
    if (date(now) != DAY or not observed or
            not dt.timedelta(0) <= now - observed <= dt.timedelta(minutes=75)
            or observed != provider.timeparse("2026-12-12T14:39:56.115607Z")
            or evidence.get("status") != "LIVE_READ_SUCCEEDED"
            or evidence.get("usage_unit") != "credits"
            or evidence.get("request_cost") != 1 or balance != 99
            or balance - MAX_COST < 80):
        raise ValueError("no recent matching free monthly allowance")
    return balance


def validate_injuries(injuries, now):
    if (injuries.get("status") != "OFFICIAL_NBA_REPORT_VERIFIED"
            or injuries.get("injury_data_verified") is not True):
        raise ValueError("official player status unavailable")
    report_at = provider.timeparse(injuries.get("report_issued_at"))
    if not report_at or not dt.timedelta(0) <= now - report_at <= dt.timedelta(hours=8):
        raise ValueError("official player status stale")

def build(page, schedule, fallback, injuries, now, *, slate_day=DAY, max_observation_age=None):
    validate_injuries(injuries, now)
    games = {}
    for game in schedule["games"]:
        start = provider.timeparse(game.get("start"))
        if start and start > now and date(start) == slate_day and game.get("id"):
            games[game["game"]] = game
    if not games:
        raise ValueError("no verified remaining fixture for this slate")
    source = page.get("data", [])
    if max_observation_age is not None:
        source = [r for r in source if isinstance(r, dict)
                  and (seen := provider.timeparse(r.get("observed_at")))
                  and dt.timedelta(0) <= now-seen <= max_observation_age]
        page = {**page, "data":source}
    ids = [r.get("id") for r in source if isinstance(r, dict) and r.get("id")]
    if len(ids) != len(set(ids)):
        raise ValueError("ambiguous duplicate quote id")
    board = validate_board(page, {"games": list(games.values())}, now)
    out = {(provider.norm(p.get("player")), p.get("team"))
           for p in injuries.get("players", []) if p.get("game_date") == slate_day
           and str(p.get("status")).upper() == "OUT"}
    forecasts = {}
    for p in fallback.get("predictions", []):
        g = games.get(p.get("game"))
        if not g or p.get("is_pregame_prediction") is not True or p.get("line") is not None:
            continue
        if provider.timeparse(p.get("start")) != provider.timeparse(g["start"]):
            continue
        key = (p["game"], provider.norm(p["player"]), p["team"], p["stat"])
        forecasts.setdefault(key, []).append(p)
    eligible = {}
    conflicts = set()
    for o in board["board_offers"]:
        g = games[o["game"]]
        team = o["team"]
        if team not in (g["home_abbreviation"], g["away_abbreviation"]):
            continue
        name = provider.norm(o["player"])
        if (name, team) in out:
            continue
        key = (o["game"], name, team, o["stat"])
        old = eligible.get(key)
        if old and o["observed_at"] == old["observed_at"] and o["line"] != old["line"]:
            conflicts.add(key)
        if not old or o["observed_at"] > old["observed_at"]:
            eligible[key] = o
            conflicts.discard(key)
    opts = {}
    covered = set()
    matched = 0
    for key, offer in eligible.items():
        if key in conflicts:
            continue
        game = games[key[0]]
        covered.add(game["id"])
        pool = forecasts.get(key, [])
        if len(pool) != 1:
            continue
        forecast = provider.numeric(pool[0].get("projection"))
        if forecast is None:
            continue
        matched += 1
        row = {"gameId":game["id"],"away":game["away_abbreviation"],"home":game["home_abbreviation"],
               "start":game["start"],"player":offer["player"],"team":offer["team"],
               "stat":offer["stat"],"line":offer["line"],"projection":forecast,
               "observed":offer["observed_at"],"near":abs(forecast-offer["line"])<=.25}
        # At most one representative comparison per market per game.
        # Prefer recent observations, not model edges or apparent certainty.
        group = (game["id"], offer["stat"])
        prev = opts.get(group)
        if not prev or (row["observed"], row["player"]) > (prev["observed"], prev["player"]):
            opts[group] = row
    rows = sorted(opts.values(), key=lambda x:(x["start"],x["stat"],x["player"]))[:32]
    return {"status":"VERIFIED_BACKUP_COMPARISONS", "date":slate_day,
            "publishedAt":now.isoformat(),"gamesCovered":len(covered),
            "scheduledGames":len(games),"matchedComparisons":matched,
            "rows":rows,"sourcePageIncomplete":bool(page["meta"].get("next_cursor"))
            or page["meta"].get("complete_board") is not True,
            "calibrated":False}


def request(key):
    path = "/api/v1/projections?" + urllib.parse.urlencode(provider.standard_query(limit=SIZE))
    opener = urllib.request.build_opener(NoRedirect())
    q = urllib.request.Request("https://prizepicksapi.com/api/v1/credit-costs?" +
                               urllib.parse.urlencode({"path":path}))
    # See docs/first-call: the price-quote route itself costs no credits.
    # The hard-coded request is limited by the published compact row pricing;
    # do not depend on the quote endpoint's shape for that limit.
    try:
        with opener.open(q, timeout=8) as reply:
            if reply.status != 200 or json.load(reply).get("quoted_credits") != MAX_COST:
                raise ValueError("unexpected pricing quote response")
    except urllib.error.HTTPError:
        raise ValueError("provider pricing preflight unavailable") from None
    req = urllib.request.Request("https://prizepicksapi.com"+path, headers={
        "Authorization":"Bearer "+key,"Accept":"application/json",
        "X-User-Request":"One December 12 NBA slate backup for Dame's Picks"})
    with opener.open(req, timeout=28) as reply:
        if reply.headers.get("X-Usage-Unit") != "credits" or int(reply.headers.get("X-Credits-Cost", "-1")) != MAX_COST:
            raise ValueError("unexpected provider charge metadata")
        remaining = int(reply.headers.get("X-Credits-Remaining","-1"))
        if not 80 <= remaining <= 89:
            raise ValueError("unexpected remaining monthly credits")
        body = reply.read(5000001)
        if len(body)>5000000:
            raise ValueError("response too big")
        return json.loads(body), remaining


def main():
    import sys
    now = clock()
    if len(sys.argv) != 2 or sys.argv[1] not in ("claim","fetch"):
        raise SystemExit("usage: claim or fetch")
    run_id = os.environ["GITHUB_RUN_ID"]
    if os.environ.get("GITHUB_RUN_ATTEMPT") != "1":
        raise SystemExit("No repeat attempts")
    prior = read(RECEIPT)
    if prior.get("id") != ID:
        raise SystemExit("Missing one-time authorization")
    balance = allowance(read(ACCOUNT_EVIDENCE), now)
    injuries = read(Path(os.environ.get("NBA_BACKUP_INJURY_CONTEXT", "docs/injury_context.json")))
    validate_injuries(injuries, now)
    if sys.argv[1] == "claim":
        if prior.get("status") != "UNUSED":
            raise SystemExit("Backup attempt already consumed")
        write(RECEIPT, {**prior,"status":"CLAIMED_NO_RETRY","run":run_id,
                        "claimedAt":now.isoformat(),"maxCredits":MAX_COST,
                        "verifiedMonthlyCreditsBefore":balance})
        return
    if prior.get("status") != "CLAIMED_NO_RETRY" or prior.get("run") != run_id:
        raise SystemExit("Run does not hold the one-time claim")
    try:
        key = os.environ["PRIZEPICKS_API_KEY"].strip()
        if not key: raise ValueError("existing key missing")
        page, remaining = request(key)
        result = build(page, read(Path("docs/nba_schedule.json")),
                       read(Path("docs/ai_projection_fallback.json")),
                       injuries, clock())
        if not result["rows"]:
            raise ValueError("No verified model comparisons for this slate")
        write(PUBLIC, result)
        write(RECEIPT, {**prior,"status":"PUBLISHED_SAMPLE","remainingMonthlyHeader":remaining,
                        "displayRows":len(result["rows"]),"gamesCovered":result["gamesCovered"]})
    except Exception as exc:
        write(RECEIPT,{**prior,"status":"FAILED_PRIOR_BOARD_PRESERVED",
                       "error":type(exc).__name__,"httpStatus":getattr(exc,"code",None)})
        raise SystemExit("Backup validation failed; no raw response saved") from None


if __name__ == "__main__":
    main()
