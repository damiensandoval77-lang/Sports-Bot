"""Read-only PrizePicks NBA availability. No credentials or paid fallbacks."""
import json
from collections import Counter
from urllib.request import Request, build_opener
from urllib.error import HTTPError
from iphone_bot.nba_odds_standard_source_probe import NoRedirect

URL="https://partner-api.prizepicks.com/projections"
def read_page(page):
    url=f"{URL}?per_page=1000&single_stat=true&league_id=7&page={page}"
    req=Request(url,headers={"User-Agent":"DamesPicks-NBA-Research/1.0","Accept":"application/json"})
    with build_opener(NoRedirect()).open(req,timeout=25) as reply:
        data=reply.read(16000001)
        if len(data)>16000000:raise ValueError("response too large")
        return json.loads(data)

def inspect():
    try:
        result=read_page(1)
    except HTTPError as error:
        print("NBA_PARTNER_STATUS",error.code)
        return
    rows=result["data"]
    print("NBA_PARTNER_STATUS",len(rows),{k:result.get('meta',{}).get(k) for k in ('current_page','total_pages','total_count')})
    print("NBA_PARTNER_RELATED",Counter(r.get("type") for r in result.get("included",[])))
    for field in ["odds_type","status","stat_type","allowed_wager_types","is_live","in_game","is_promo","duration","start_time"]:
        print("NBA_PARTNER_COUNTS",field,Counter(str((r.get("attributes") or {}).get(field)) for r in rows).most_common(18))
    if rows:
        print("NBA_PARTNER_FIELDS",sorted(rows[0]["attributes"]),sorted(rows[0]["relationships"]))
    for kind in ("new_player","player","duration","game","league"):
        item=next((r for r in result.get("included",[]) if r["type"]==kind),None)
        if item:print("NBA_PARTNER_SCHEMA",kind,sorted(item.get("attributes",{})),sorted(item.get("relationships",{})))
        if kind=="duration":
            print("NBA_PARTNER_DURATIONS",[(r["id"],r["attributes"].get("name")) for r in result.get("included",[]) if r["type"]==kind][:12])
if __name__=="__main__":inspect()
