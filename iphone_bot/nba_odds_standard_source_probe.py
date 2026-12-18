"""Single-event, single-market, aggregate-only NBA PrizePicks feed proof."""
import datetime as dt
import json
import math
import os
import re
from collections import Counter
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

BASE = "https://api.the-odds-api.com/v4/sports/basketball_nba"
MARKET = "player_points"

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def when(value):
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else None
    except (AttributeError, ValueError):
        return None

def request(path, params, key, sport_key="basketball_nba"):
    if sport_key not in ("basketball_nba","americanfootball_nfl"):
        raise ValueError("unsupported shared-collector sport")
    base=BASE if sport_key=="basketball_nba" else "https://api.the-odds-api.com/v4/sports/americanfootball_nfl"
    url = base + path + "?" + urlencode(dict(params, apiKey=key))
    with build_opener(NoRedirect()).open(Request(url), timeout=15) as response:
        payload = response.read(2_000_001)
        if len(payload) > 2_000_000:
            raise ValueError("response limit")
        return json.loads(payload), response.headers

def evaluate(data, event, now, market_key=MARKET):
    if not isinstance(data, dict) or any(data.get(key) != event.get(key) for key in
            ("id","home_team","away_team")) or when(data.get("commence_time")) != when(event.get("commence_time")):
        return {"status":"event_mismatch","fresh_standard_pairs":0}
    if data.get("sport_key") != "basketball_nba" or when(event["commence_time"]) <= now:
        return {"status":"wrong_sport_or_started","fresh_standard_pairs":0}
    books = [b for b in data.get("bookmakers", []) if b.get("key") == "prizepicks"]
    if len(books) != 1:
        return {"status":"book_missing_or_ambiguous","fresh_standard_pairs":0}
    markets = [m for m in books[0].get("markets", []) if m.get("key") == market_key]
    if len(markets) != 1:
        return {"status":"standard_market_missing_or_ambiguous","fresh_standard_pairs":0}
    market = markets[0]
    observed = when(market.get("last_update"))
    if not observed or not now - dt.timedelta(minutes=30) <= observed <= now:
        return {"status":"missing_stale_or_future_quote_time","fresh_standard_pairs":0}
    pairs = {}
    for outcome in market.get("outcomes", []):
        name, point = outcome.get("description"), outcome.get("point")
        side = str(outcome.get("name","")).strip().lower()
        multiplier = outcome.get("multiplier", outcome.get("mult"))
        if (not isinstance(name,str) or not name.strip() or side not in ("over","under")
            or type(point) not in (int,float) or not math.isfinite(point) or not 0 <= point < 200
            or outcome.get("is_alternate") is True or outcome.get("is_promo") is True
            or multiplier not in (None,1,"1","1.0")):
            continue
        pairs.setdefault((name.strip().casefold(),point), Counter())[side] += 1
    n = sum(v == {"over":1,"under":1} for v in pairs.values())
    return {"status":"source_sample_verified" if n else "no_unambiguous_two_sided_standard_lines",
            "fresh_standard_pairs":n,"market_updated_at":observed.isoformat()}

def probe(key, get=request, clock=lambda:dt.datetime.now(dt.timezone.utc)):
    if not key: return {"status":"missing_key","prop_calls":0}
    calls = 0
    try:
        events, headers = get("/events",{},key)
        remaining = int(headers.get("x-requests-remaining","-1"))
        used = int(headers.get("x-requests-used","-1"))
        if int(headers.get("x-requests-last","-1")) != 0 or remaining < 2 or remaining+used != 500 or used < 0:
            return {"status":"starter_quota_not_verified","prop_calls":0}
        now=clock()
        possible=[e for e in events if isinstance(e,dict) and
                  re.fullmatch(r"[a-f0-9]{32}",str(e.get("id"))) and
                  (start := when(e.get("commence_time"))) and
                  now+dt.timedelta(minutes=15) <= start <= now+dt.timedelta(hours=6)]
        if not possible: return {"status":"no_eligible_pregame_event","prop_calls":0}
        event=min(possible,key=lambda e: when(e["commence_time"]))
        calls=1
        payload, account=get("/events/"+event["id"]+"/odds",
                            {"bookmakers":"prizepicks","markets":MARKET},key)
        charge=int(account.get("x-requests-last","-1"))
        if charge not in (0,1):
            return {"status":"unexpected_quota_receipt","prop_calls":calls}
        return {**evaluate(payload,event,clock()),"prop_calls":calls,"free_credits_used":charge,
                "event_teams":[event["away_team"],event["home_team"]],"event_start":event["commence_time"]}
    except HTTPError as error:
        return {"status":"provider_http_error","http_status":error.code,"prop_calls":calls}
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        return {"status":"transport_or_payload_invalid","prop_calls":calls}

if __name__=="__main__":
    receipt=probe(os.getenv("ODDS_API_KEY","").strip())
    print(json.dumps(receipt,sort_keys=True))
    print("Read-only proof; no quotes, secrets, account changes, or picks published.")
