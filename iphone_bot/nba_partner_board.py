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

    by_key={(r['type'],str(r['id'])):r for r in result['included']}
    def linked(row,k):
        a=row["relationships"].get(k,{}).get("data") or {}
        return by_key.get((a.get('type'),str(a.get('id'))),{})
    standard=[r for r in rows if r["attributes"].get("odds_type")=="standard"
              and r["attributes"].get("stat_type") in ("Points","Rebounds","Assists","Pts+Rebs+Asts","Fantasy Score")]
    for field in ["allowed_wager_types","projection_type","adjusted_odds","discount_name","discount_percentage","flash_sale_line_score","event_type","is_promo"]:
        print("NBA_SCHEMA",field,Counter(str(r['attributes'].get(field)) for r in standard).most_common(6))
    print("NBA_SCHEMA flag",Counter((str(linked(r,"new_player").get("attributes",{}).get("combo")),str(linked(r,"new_player").get("attributes",{}).get("league")),str(linked(r,"league").get("id")),str(linked(r,"duration").get("attributes",{}).get("name"))) for r in standard))
    print("NBA_SCHEMA games",Counter((str(linked(r,"game").get("type")),str(linked(r,"game").get('id'))==str(r["attributes"].get("game_id")),str(linked(r,"game").get("attributes",{}).get("status"))) for r in standard))
    print("NBA_SCHEMA teams",Counter((linked(r,"new_player").get("attributes",{}).get('team'),str(r['attributes'].get('description'))[:16]) for r in standard).most_common(32))
    print("NBA_SCHEMA fields",next((sorted(r["attributes"]) for r in result['included'] if r['type']=='team'),[]))
    for g in result["included"]:
        if g["type"]=="game":
            t=linked(g,"away_team_data").get("attributes",{})
            print("NBA_GAME",g["id"],g["attributes"].get("start_time"),{k:v for k,v in t.items() if "abbr" in k or k in ("name","short_name","market")})
    print("NBA_SCHEMA stats",Counter(r['attributes'].get("stat_type") for r in standard if r["attributes"].get("allowed_wager_types")=="under_or_over"))
if __name__=="__main__":inspect()
