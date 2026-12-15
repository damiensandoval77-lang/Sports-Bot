"""Cross-check reviewed official score sheets against independent final rows."""
import json
import re
from pathlib import Path

from iphone_bot.paper_pick_pipeline import strict_player_name
from iphone_bot.verified_final_cache import verified_row

SOURCE = "NBA_OFFICIAL_GAMEBOOK_PARTICIPATION_CROSSCHECKED"
BOOKS = Path(__file__).with_suffix(".json")


def verified_absences(finals, books=None):
    output = []
    for b in json.loads(BOOKS.read_text()) if books is None else books:
        team, opp, day, gid = b["team"], b["opponent"], b["date"], b["game_id"]
        date = day.replace("-", "")
        if (b["gamebook"] not in {f"https://statsdmz.nba.com/pdfs/{date}/{date}_{pair}.pdf"
                                  for pair in (team+opp, opp+team)}
                or not re.fullmatch(r"002\d{7}", gid)
                or not re.fullmatch(r"[a-f0-9]{64}", b["sha256"])):
            continue
        game = [r for r in finals if r.get("date") == day and
                {r.get("team"), r.get("opponent")} == {team, opp}]
        if any(str(r.get("nba_person_id")) == b["player_id"] or
               strict_player_name(r.get("player")) == strict_player_name(b["player"]) for r in game):
            continue
        official = [r for r in game if r.get("source") == "NBA_CDN_FINAL"]
        if any(str(r.get("source_game_id")) != gid or not verified_row(r) for r in official):
            continue
        played = [r for r in official if not r.get("dnp_final_verified")]
        rows = [r for r in played if r["team"] == team]
        ids = {str(r.get("nba_person_id")) for r in rows}
        if (len(played)-len(rows) < 5 or len(ids) != len(rows) or len(ids) < 5
                or not all(pid.isdigit() for pid in ids)):
            continue
        sheet = [[strict_player_name(r["player"]), round(r["MIN"]*60), r["PTS"]] for r in rows]
        # Per-player whole-second rounding can move the sum by a few seconds.
        if (sorted(sheet) != sorted(b["participants"]) or sum(p[2] for p in sheet) != b["points"]
                or abs(sum(p[1] for p in sheet)-14400) > len(rows)/2):
            continue
        output.append(dict(player=b["player"], player_id=b["player_id"], team=team,
            date=day, opponent=opp, source=SOURCE, source_game_id=gid,
            nonparticipant_final_verified=True, final_confirmed=True,
            reason="COMPLETE_OFFICIAL_PARTICIPATION_MATCHES_VERIFIED_BOX_NO_APPEARANCE",
            verified_nonparticipation_evidence=dict(original_start=b["start"],
                sources=[b["gamebook"], *b["roster_sources"]], sha256=b["sha256"],
                participant_count=len(rows), team_points=b["points"])))
    return output
