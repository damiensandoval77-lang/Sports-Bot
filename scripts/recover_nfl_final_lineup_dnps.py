"""Recover research DNPs from complete official final game-day lineups.

Only an exact stable-identity nonactive weekly roster corroborated by a
complete official gamebook and no recorded participation can resolve a DNP.
Wrong-team historical records remain explicitly ungradable fixture conflicts,
never reassigned or counted as provider voids. No bookmaker requests.
"""
import csv
import hashlib
import html
import io
import json
import re
import subprocess
import tempfile
from collections import Counter,defaultdict
from datetime import datetime,timezone
from pathlib import Path
from urllib.request import Request,urlopen
from zoneinfo import ZoneInfo
import xml.etree.ElementTree as ET

from nfl_verified_participation import REGISTRY_SOURCE,SNAP_SOURCE,download,integer
from nfl_reviewed_dnp import scope_key,timestamp
from export_nfl_verified_inactives import SLUGS,normalized_name
from verified_nfl_gamebook import reviewed_spec
from reconcile_nfl_picks import read_csv,verified_boxscores,write_json_if_changed

ROOT=Path("docs/nfl/data")
OUT="verified_final_lineup_dnps_2026.json"
REPORT="final_lineup_recovery_health_2026.json"
ROSTER_SOURCE="https://github.com/nflverse/nflverse-data/releases/download/weekly_rosters/roster_weekly_2026.csv"
SCHEMA="NFL_OFFICIAL_COMPLETE_FINAL_LINEUP_DNP_V1"
PDF_PATTERN=r"https://static\.www\.nfl\.com/image/upload/(?:v\d+/)?gamecenter/[a-zA-Z0-9_-]+\.pdf"
NAMES={"ARI":"Arizona Cardinals","ATL":"Atlanta Falcons","BAL":"Baltimore Ravens","BUF":"Buffalo Bills",
"CAR":"Carolina Panthers","CHI":"Chicago Bears","CIN":"Cincinnati Bengals","CLE":"Cleveland Browns",
"DAL":"Dallas Cowboys","DEN":"Denver Broncos","DET":"Detroit Lions","GB":"Green Bay Packers",
"HOU":"Houston Texans","IND":"Indianapolis Colts","JAX":"Jacksonville Jaguars","KC":"Kansas City Chiefs",
"LA":"Los Angeles Rams","LAC":"Los Angeles Chargers","LV":"Las Vegas Raiders","MIA":"Miami Dolphins",
"MIN":"Minnesota Vikings","NE":"New England Patriots","NO":"New Orleans Saints","NYG":"New York Giants",
"NYJ":"New York Jets","PHI":"Philadelphia Eagles","PIT":"Pittsburgh Steelers","SEA":"Seattle Seahawks",
"SF":"San Francisco 49ers","TB":"Tampa Bay Buccaneers","TEN":"Tennessee Titans","WAS":"Washington Commanders"}
# Official gamebook URLs independently discovered from the NFL static index.
# Each is still parsed and verified against the exact scheduled fixture.
KNOWN_GAMEBOOKS={
  "2026_11_IND_HOU": "https://static.www.nfl.com/image/upload/v1795164523/gamecenter/ab997d97-4feb-11f1-abca-2c54536568a9.pdf",
  "2026_11_TEN_DAL": "https://static.www.nfl.com/image/upload/v1795434524/gamecenter/ab99929a-4feb-11f1-abca-2c54536568a9.pdf",
  "2026_12_DEN_PIT": "https://static.www.nfl.com/image/upload/v1795820335/gamecenter/abbf352d-4feb-11f1-abca-2c54536568a9.pdf",
  "2026_13_DAL_SEA": "https://static.www.nfl.com/image/upload/v1796719731/gamecenter/ac207eae-4feb-11f1-abca-2c54536568a9.pdf",
  "2026_13_LAC_TB": "https://static.www.nfl.com/image/upload/v1796644130/gamecenter/ac01664b-4feb-11f1-abca-2c54536568a9.pdf",
  "2026_13_WAS_TEN": "https://static.www.nfl.com/image/upload/v1796633330/gamecenter/ac016953-4feb-11f1-abca-2c54536568a9.pdf",
  "2026_14_HOU_WAS": "https://static.www.nfl.com/image/upload/v1797196485/gamecenter/ac4122e2-4feb-11f1-abca-2c54536568a9.pdf"
}
NONACTIVE={"INA","RES","CUT","DEV"}
# Explicit full-game offensive markets only. Fantasy exception is safe here
# because no game participation of any kind is independently verified.
ELIGIBLE={"PASS_ATT","PASS_CMP","PASS_YDS","PASS_TD","PASS_INT","RUSH_ATT","RUSH_YDS","REC","REC_YDS","TGT",
          "RUSH_REC_YDS","PASS_RUSH_YDS","ANY_TD","FPTS"}
ENTRY=re.compile(r"(?:^|[\s,])(?P<pos>3QB|[A-Z]{1,4}(?:/[A-Z]{1,4})?)\s+(?P<num>\d{1,2})\s+(?P<name>.+?)(?=(?:[\s,]+(?:3QB|[A-Z]{1,4}(?:/[A-Z]{1,4})?)\s+\d{1,2}\s+)|$)")

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()).hexdigest()

def table(blob):
    return list(csv.DictReader(io.StringIO(blob.decode("utf-8-sig"))))

def game_url(game):
    return f"https://www.nfl.com/games/{SLUGS[game['away']]}-at-{SLUGS[game['home']]}-2026-reg-{game['week']}"

def get(url,limit):
    # Only the fixed NFL domains/path patterns, never arbitrary links from HTML.
    if not (url.startswith("https://www.nfl.com/games/") or re.fullmatch(PDF_PATTERN,url)):
        raise ValueError("Unapproved official gamebook source")
    with urlopen(Request(url,headers={"User-Agent":"DamesPicks-FinalParticipationVerifier","Accept":"*/*"}),timeout=25) as response:
        final=response.url.split("?")[0].rstrip("/")
        if final!=url.rstrip("/"):raise ValueError("Official source redirected")
        data=response.read(limit+1)
    if not data or len(data)>limit:raise ValueError("Official source size invalid")
    return data

def pdf_candidates(raw):
    text=html.unescape(raw.decode("utf-8",errors="replace"))
    text=text.replace("\\/","/").replace("\\u002F","/").replace("\\u002f","/")
    return sorted(set(re.findall(PDF_PATTERN,text)))

def parse_entries(text):
    text=" ".join(text.split()).strip(", ")
    if text.lower() in ("","none","no players","-"):return []
    entries=[];end=0
    for m in ENTRY.finditer(text):
        if text[end:m.start()].strip(" ,"):raise ValueError("Unparsed lineup text")
        name=m.group("name").strip(" ,")
        if not re.fullmatch(r"[A-Za-z][A-Za-z .’'-]*(?:\s+(?:II|III|IV|V))?",name):
            raise ValueError("Invalid lineup player label")
        entries.append({"number":int(m.group("num")),"position":m.group("pos"),"name":name})
        end=m.end()
    if not entries or text[end:].strip(" ,"):raise ValueError("Incomplete lineup entry list")
    return entries

def lineups_valid(book):
    teams=book.get("lineups")
    if not isinstance(teams,dict) or len(teams)!=2:return False
    for v in teams.values():
        if not isinstance(v,dict) or set(v)!={"starters","substitutions","did_not_play","not_active"}:return False
        all_rows=[x for rows in v.values() for x in rows] if all(isinstance(x,list) for x in v.values()) else []
        if len(v["starters"])!=22 or not 46<=len(v["starters"])+len(v["substitutions"])+len(v["did_not_play"])<=49:return False
        if len(all_rows)!=len({x.get("number") for x in all_rows}):return False
        if any(type(x.get("number")) is not int or not 0<=x["number"]<=99 or not re.fullmatch(r"(?:3QB|[A-Z]{1,4}(?:/[A-Z]{1,4})?)",str(x.get("position",""))) or not normalized_name(x.get("name")) for x in all_rows):return False
    return True

def parse_page(xml,game):
    root=ET.fromstring(xml)
    page=next((x for x in root.iter() if x.tag.split("}")[-1]=="page"),None)
    if page is None:raise ValueError("No gamebook page")
    width=float(page.attrib["width"])
    words=[]
    for x in page.iter():
        if x.tag.split("}")[-1]=="word" and x.text:
            words.append((float(x.attrib["xMin"]),float(x.attrib["yMin"]),x.text))
    if not words:raise ValueError("Gamebook page has no text")
    # Reconstruct all physical rows and then both independent team columns.
    lines=[]
    for x,y,word in sorted(words,key=lambda a:(a[1],a[0])):
        if not lines or y-lines[-1][0]>2.4:lines.append([y,[]])
        lines[-1][1].append((x,word))
    lines=[(y,sorted(items)) for y,items in lines]
    full=lambda items:" ".join(t for x,t in items)
    alltext="\n".join(full(items) for y,items in lines)
    away,home=game["away"],game["home"]
    title=f"{NAMES[away]} at {NAMES[home]}"
    if "National Football League Game Summary" not in alltext or title not in alltext:
        raise ValueError("Gamebook title/fixture mismatch")
    tip=timestamp(game["kickoff_utc"]).astimezone(ZoneInfo("America/New_York"))
    date=tip.strftime("%m/%d/%Y").lstrip("0")
    dates=re.findall(r"Date:\s+\w+,\s+(\d{1,2}/\d{1,2}/\d{4})",alltext)
    if len(dates)!=1 or datetime.strptime(dates[0],"%m/%d/%Y").date()!=tip.date():
        raise ValueError("Gamebook date mismatch")
    for label,team,score in (("VISITOR",away,game["away_score"]),("HOME",home,game["home_score"])):
        found=[m for m in re.finditer(r"^"+label+r":\s+"+re.escape(NAMES[team])+r"\s+([0-9 ]+)$",alltext,re.M)]
        if len(found)!=1:raise ValueError("Gamebook final score row missing")
        nums=[int(v) for v in found[0][1].split()]
        if len(nums) not in (5,6) or nums[-1]!=score or sum(nums[:-1])!=score:raise ValueError("Gamebook final score mismatch")
    # Section headings occur once in each side. Split at the PDF midpoint;
    # never mix home and away rows or rely on a name-only global search.
    result={}
    for team,left in ((away,True),(home,False)):
        side=[(y,full([(x,t) for x,t in items if (x<width/2)==left])) for y,items in lines]
        def unique_heading(label):
            hits=[y for y,text in side if text.strip()==label]
            if len(hits)!=1:raise ValueError("Missing or ambiguous lineup heading "+label)
            return hits[0]
        starts=[y for y,items in lines if full(items).strip()=="Lineups"]
        fields=[y for y,items in lines if full(items).strip().startswith("Field Goals (")]
        if len(starts)!=1 or len(fields)!=1:raise ValueError("Incomplete gamebook lineup section")
        subs=unique_heading("Substitutions");dnp=unique_heading("Did Not Play");inactive=unique_heading("Not Active")
        if not starts[0]<subs<dnp<inactive<fields[0]:raise ValueError("Gamebook sections out of order")
        def section(a,b,starters=False):
            chunks=[text for y,text in side if a<y<b and text.strip()]
            if starters:
                chunks=[text for text in chunks if text.strip() not in (NAMES[team],"Offense Defense","Offense","Defense")]
            return parse_entries(" ".join(chunks))
        result[team]={"starters":section(starts[0],subs,True),
                      "substitutions":section(subs,dnp),"did_not_play":section(dnp,inactive),
                      "not_active":section(inactive,fields[0])}
    book={"game_id":game["game_id"],"kickoff_utc":game["kickoff_utc"],"home":home,"away":away,
          "home_score":game["home_score"],"away_score":game["away_score"],"lineups":result}
    if not lineups_valid(book):raise ValueError("Incomplete official roster counts")
    return book

def load_gamebook(game):
    source_page=game_url(game)
    candidates=[]
    try:candidates=pdf_candidates(get(source_page,12*1024*1024))
    except (OSError,ValueError):pass
    reviewed=reviewed_spec(game["game_id"])
    if game["game_id"] in KNOWN_GAMEBOOKS:
        candidates=[KNOWN_GAMEBOOKS[game["game_id"]]]
    elif reviewed and reviewed["url"] not in candidates:candidates.append(reviewed["url"])
    if not candidates or len(candidates)>8:raise ValueError("No unique gamebook link candidates")
    valid=[];errors=[]
    for url in candidates:
        try:
            raw=get(url,12*1024*1024)
            if not raw.startswith(b"%PDF"):continue
            with tempfile.TemporaryDirectory() as d:
                path=Path(d)/"source.pdf";path.write_bytes(raw)
                xml=subprocess.check_output(["pdftotext","-f","1","-l","1","-bbox-layout",str(path),"-"],timeout=20)
            book=parse_page(xml,game)
            valid.append({**book,"game_page":source_page,"source_url":url,"source_sha256":hashlib.sha256(raw).hexdigest()})
        except (ValueError,OSError,subprocess.SubprocessError,ET.ParseError) as exc:
            errors.append(f"{type(exc).__name__}: {str(exc)[:140]}")
    if len(valid)!=1:raise ValueError("No unique exact final gamebook with complete lineup: "+"; ".join(errors))
    return valid[0]

def safe_name_token(identity):
    # Registry last name is preferred; for missing last-name fields do not
    # guess a surname from a compound or suffix-bearing display name.
    last=identity.get("last_name")
    if not last:
        name=str(identity.get("display_name","")).split()
        if len(name)!=2:return None
        last=name[-1]
    last=re.sub(r"\s+(?:jr\.?|sr\.?|ii|iii|iv|v)$","",str(last),flags=re.I).strip()
    token=normalized_name(last)
    return token if len(token)>=3 else None

def distinguish_compounds(identity,book,weekly):
    proof=[]
    token=safe_name_token(identity)
    for team,side in book["lineups"].items():
        for entry in side["starters"]+side["substitutions"]:
            label=entry["name"]
            if not token or "-" not in label or token not in normalized_name(label):continue
            matches=[r for r in weekly if r.get("team")==team and r.get("status")=="ACT"
                     and integer(r.get("jersey_number"))==entry["number"]]
            if len(matches)!=1:continue
            row=matches[0]
            proof.append(dict(team=team,number=entry["number"],label=label,gsis_id=row.get("gsis_id"),
                              full_name=row.get("full_name"),status=row["status"]))
    return {**identity,"other_roster_players":proof}


def no_participation(book,identity):
    token=safe_name_token(identity)
    if not token or not lineups_valid(book):return False
    # A shared surname is not sufficient to identify a player. Only reject a
    # potential collision when its initial matches or cannot be established.
    # Never dismiss a collision in an unrecognized or ambiguous name format.
    first=normalized_name(str(identity.get("display_name","")).split(" ",1)[0])
    for team,side in book["lineups"].items():
        for x in side["starters"]+side["substitutions"]:
            label=x["name"]
            if token not in normalized_name(label):continue
            m=re.fullmatch(r"([A-Za-z]{1,3})\.\s*(.+)",label)
            if not m or not first:return False
            surname=m.group(2)
            if not normalized_name(surname).startswith(token):
                # A hyphenated surname with a different first initial and
                # a distinct roster identity is not an ambiguous substring.
                if not re.fullmatch(r"[A-Za-z]+(?:-[A-Za-z]+)+",surname):return False
                if token not in [normalized_name(part) for part in surname.split("-")]:return False
                if not any(a.get("team")==team and a.get("number")==x["number"]
                           and a.get("label")==label and a.get("status")=="ACT"
                           and a.get("gsis_id") and a["gsis_id"]!=identity.get("gsis_id")
                           and a.get("full_name","")[:1].lower()==label[0].lower()
                           and normalized_name(a["full_name"].partition(" ")[2])==normalized_name(surname)
                           for a in identity.get("other_roster_players",[])):return False
            if m.group(1)[0].lower()==first[0]:return False
    return True

def validate_record(record,game):
    if not game or game.get("status")!="final":raise ValueError("Not a final fixture")
    if record.get("receipt_sha256")!=digest({k:v for k,v in record.items() if k!="receipt_sha256"}):raise ValueError("Receipt changed")
    book=record.get("gamebook",{}); identity=record.get("identity",{}); roster=record.get("weekly_roster",{})
    if any(book.get(k)!=game.get(k) for k in ("game_id","kickoff_utc","home","away","home_score","away_score")):
        raise ValueError("Gamebook fixture mismatch")
    if book.get("game_page")!=game_url(game) or not re.fullmatch(PDF_PATTERN,str(book.get("source_url",""))) or not re.fullmatch(r"[a-f0-9]{64}",str(book.get("source_sha256",""))):
        raise ValueError("Invalid official source receipt")
    if set(book.get("lineups",{}))!={game["home"],game["away"]}:raise ValueError("Wrong lineup teams")
    team=record.get("team");pid=record.get("player_id");name=record.get("player")
    if (team not in (game["home"],game["away"]) or identity.get("gsis_id")!=pid or not identity.get("pfr_id")
            or normalized_name(identity.get("display_name"))!=normalized_name(name) or roster.get("gsis_id")!=pid
            or normalized_name(roster.get("full_name"))!=normalized_name(name)
            or roster.get("team")!=team or roster.get("status") not in NONACTIVE
            or integer(roster.get("season"))!=2026 or roster.get("game_type")!="REG" or integer(roster.get("week"))!=game["week"]
            or record.get("sources") is None or not no_participation(book,identity)):
        raise ValueError("Nonparticipation not proven")
    at=timestamp(record.get("observed_at"));tip=timestamp(game["kickoff_utc"])
    if not at or not tip or not tip<at<=datetime.now(timezone.utc):raise ValueError("Invalid observation time")
    if set(record["sources"])!={REGISTRY_SOURCE,SNAP_SOURCE,ROSTER_SOURCE} or any(not re.fullmatch(r"[a-f0-9]{64}",str(x)) for x in record["sources"].values()):
        raise ValueError("Missing independent roster evidence")
    if record.get("snap_records_for_player_game")!=0:raise ValueError("Unexpected snap record")
    scopes=set()
    for m in record.get("standard_markets",[]):
        key=scope_key({**m,"game_id":game["game_id"],"player_id":pid,"team":team})
        cap=timestamp(m.get("captured_at"))
        if not key or key in scopes or not cap or cap>=tip or m.get("pick") not in ("More","Less") or m.get("target") not in ELIGIBLE:
            raise ValueError("Invalid original standard scope")
        scopes.add(key)
    if not scopes:raise ValueError("No frozen scopes")
    return scopes

def validate_document(doc,schedule):
    if doc.get("schema")!=SCHEMA or doc.get("season")!=2026 or not isinstance(doc.get("records"),list):raise ValueError("Invalid final lineup DNP document")
    scopes=set()
    for r in doc["records"]:
        rows=validate_record(r,schedule.get(r.get("game_id")))
        if rows&scopes:raise ValueError("Duplicate final lineup DNP scope")
        scopes.update(rows)
    return scopes

def load(root,schedule):
    p=Path(root)/OUT
    return validate_document(json.loads(p.read_text()),schedule) if p.exists() else set()

def run(root=ROOT):
    root=Path(root);schedule={g["game_id"]:g for g in json.loads((root/"schedule_2026.json").read_text())["games"]}
    if len(schedule)!=272:raise ValueError("Incomplete season")
    previous=json.loads((root/OUT).read_text()) if (root/OUT).exists() else {"schema":SCHEMA,"season":2026,"records":[]}
    existing=validate_document(previous,schedule)
    pending=[r for r in read_csv(root/"pp_grading_pending_2026.csv") if r.get("odds_type")=="standard" and r.get("target") in ELIGIBLE and r.get("grade_status")=="player_not_in_verified_boxscore"]
    if not pending:
        print("FINAL_LINEUP_RECOVERY no pending candidates");return
    raw={url:download(url) for url in (REGISTRY_SOURCE,SNAP_SOURCE,ROSTER_SOURCE)}
    hashes={url:hashlib.sha256(data).hexdigest() for url,data in raw.items()}
    ids=defaultdict(list);roster=defaultdict(list);snaps=defaultdict(list)
    for row in table(raw[REGISTRY_SOURCE]):ids[row.get("gsis_id")].append(row)
    for row in table(raw[ROSTER_SOURCE]):
        if integer(row.get("season"))==2026 and row.get("game_type")=="REG":roster[integer(row.get("week")),row.get("gsis_id")].append(row)
    for row in table(raw[SNAP_SOURCE]):snaps[row.get("game_id"),row.get("pfr_player_id")].append(row)
    boxes,invalid=verified_boxscores(schedule,root/"boxscores")
    grouped=defaultdict(list)
    for row in pending:grouped[row["game_id"],row["player_id"]].append(row)
    books={};report=[];new=[];source_errors=[]
    for (gid,pid),markets in sorted(grouped.items()):
        first=markets[0];game=schedule[gid];team=first["team"]
        item={"game_id":gid,"player_id":pid,"player":first["player"],"pending_markets":[r["target"] for r in markets]}
        ident=ids[pid];rs=roster[game["week"],pid]
        if len(ident)!=1 or len(rs)!=1:
            item["status"]="AMBIGUOUS_OR_MISSING_ROSTER_IDENTITY"
        elif rs[0].get("team")!=team:
            item["status"]="HISTORICAL_FIXTURE_TEAM_CONFLICT_NOT_PROVIDER_VOID"
            item["observed_roster_team"]=rs[0].get("team")
        elif rs[0].get("status") not in NONACTIVE or snaps[gid,ident[0].get("pfr_id")] or gid not in boxes or gid in invalid or pid in boxes[gid]:
            item["status"]="NO_EXACT_NONACTIVE_WITHOUT_PARTICIPATION"
        else:
            if gid not in books:
                try:books[gid]=load_gamebook(game)
                except (ValueError,OSError) as exc:
                    books[gid]=None;source_errors.append({"game_id":gid,"error":str(exc)[:180]})
            book=books[gid]
            if book:
                ident=[distinguish_compounds(ident[0],book,[r for (week,_),rows in roster.items()
                        if week==game["week"] for r in rows])]
            if not book:item["status"]="OFFICIAL_COMPLETE_GAMEBOOK_UNAVAILABLE"
            elif not no_participation(book,ident[0]):item["status"]="PARTICIPATION_OR_NAME_AMBIGUITY"
            else:
                scoped=[{k:r[k] for k in ("target","line","pick","captured_at")} for r in markets
                        if scope_key(r) not in existing and r.get("team")==team and r.get("player")==first["player"]]
                if scoped:
                    record={"game_id":gid,"player_id":pid,"player":first["player"],"team":team,"observed_at":datetime.now(timezone.utc).isoformat(),
                            "identity":{k:ident[0].get(k) for k in ("gsis_id","pfr_id","display_name","last_name","other_roster_players")},
                            "weekly_roster":{k:rs[0].get(k) for k in ("season","week","game_type","gsis_id","team","full_name","status")},
                            "gamebook":book,"sources":hashes,"snap_records_for_player_game":0,"standard_markets":scoped}
                    record["receipt_sha256"]=digest(record)
                    validate_record(record,game);new.append(record)
                item["status"]="VERIFIED_FINAL_NONPARTICIPATION";item["source_url"]=book["source_url"]
        report.append(item)
    doc={"schema":SCHEMA,"season":2026,"records":previous["records"]+new}
    verified=validate_document(doc,schedule)
    if doc!=previous:write_json_if_changed(root/OUT,doc)
    health={"schema":"NFL_FINAL_LINEUP_RECOVERY_V1","candidate_player_games":len(grouped),"new_verified_void_scopes":len(verified)-len(existing),
            "total_verified_void_scopes":len(verified),"by_status":dict(Counter(x["status"] for x in report)),
            "source_errors":source_errors,"records":report}
    write_json_if_changed(root/REPORT,health)
    print("FINAL_LINEUP_RECOVERY "+json.dumps(health,sort_keys=True),flush=True)

if __name__=="__main__":run()
