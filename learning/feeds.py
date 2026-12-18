"""Free public observations. No pricing requests or inference of unavailable tracking."""

import csv
import datetime as dt
import gzip
import hashlib
import io
import json
import math
import re
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
CACHE = ROOT / "data/model_lab"
ET = ZoneInfo("America/New_York")
UTC = dt.timezone.utc
NFL = "https://github.com/nflverse/nflverse-data/releases/download/"


def read(path, default=None):
    if not path.exists() and default is not None:
        return default
    return json.loads(path.read_text())


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, allow_nan=False, sort_keys=True, separators=(",", ":")) + "\n"
    )


def stamp(s):
    try:
        d = dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d.astimezone(UTC) if d.tzinfo else None
    except (TypeError, ValueError):
        return None


def get(url):
    headers = {
        "User-Agent": "DamesPicks-research/1.0 (github.com/damiensandoval77-lang/Sports-Bot)"
    }
    with urllib.request.urlopen(
        urllib.request.Request(url, headers=headers), timeout=22
    ) as r:
        b = r.read(50_000_001)
        if len(b) > 50_000_000:
            raise ValueError("oversize")
        return b


def hoops(now, fetch):
    import pyarrow.parquet as pq

    base = "https://raw.githubusercontent.com/sportsdataverse/hoopR-nba-data/main/nba/"

    def table(path, cols=None):
        b = fetch(base + path + "_2027.parquet")
        return pq.read_table(io.BytesIO(b), columns=cols).to_pylist()

    ids = defaultdict(set)
    for a in table("crosswalk/parquet/nba_player_crosswalk"):
        if a["match_confidence"] == 1 and str(a["nba_player_id"]).isdigit():
            ids[str(a["espn_athlete_id"])].add(str(a["nba_player_id"]))
    shots = defaultdict(Counter)
    stint = defaultdict(list)
    cols = "game_id type_text athlete_id_1 athlete_id_2 shooting_play shot_distance points_attempted scoring_play clock_minutes clock_seconds period_number".split()
    for play in table("pbp/parquet/play_by_play", cols):
        game = play["game_id"]
        if play["shooting_play"] and play["points_attempted"] in (2, 3):
            zone = (
                "arc"
                if play["points_attempted"] == 3
                else "rim"
                if (play["shot_distance"] or 0) < 5
                else "mid"
            )
            if zone != "arc" and play["shot_distance"] is None:
                continue
            v = shots[game, play["athlete_id_1"]]
            v[zone] += 1
            if play["scoring_play"]:
                v[zone + "_made"] += 1
        if play["type_text"] == "Substitution" and play["period_number"] == 1:
            stint[game, play["athlete_id_2"]].append(
                12 - play["clock_minutes"] - play["clock_seconds"] / 60
            )
    out = {}
    alias = {
        "NO": "NOP",
        "NY": "NYK",
        "GS": "GSW",
        "SA": "SAS",
        "UTAH": "UTA",
        "PHO": "PHX",
        "BRK": "BKN",
        "WSH": "WAS",
    }
    for r in table("player_box/parquet/player_box"):
        t = r["game_date_time"]
        if r["season_type"] != 2 or not t or t + dt.timedelta(hours=6) >= now:
            continue
        game, aid = r["game_id"], r["athlete_id"]
        team = alias.get(r["team_abbreviation"], r["team_abbreviation"])
        entry = out.setdefault(
            str(game), {"teams": {}, "start": t.astimezone(UTC).isoformat()}
        )
        entry[r["home_away"]] = team
        side = entry["teams"].setdefault(team, dict(score=r["team_score"], players={}))
        if not r["minutes"] or r["minutes"] <= 0 or r["did_not_play"]:
            continue
        pid = (
            next(iter(ids[str(aid)])) if len(ids[str(aid)]) == 1 else "espn-" + str(aid)
        )
        if pid in side["players"]:
            raise ValueError("duplicate player")
        item = dict(
            m=r["minutes"],
            s=int(bool(r["starter"])),
            f=r["fouls"],
            pos=r["athlete_position_abbreviation"] or "",
            PTS=r["points"],
            AST=r["assists"],
            REB=r["rebounds"],
            PRA=r["points"] + r["rebounds"] + r["assists"],
            fg=r["field_goals_attempted"],
            ft=r["free_throws_attempted"],
            to=r["turnovers"],
            orb=r["offensive_rebounds"],
        )
        if item["s"] and stint[game, aid]:
            item["stint"] = round(min(stint[game, aid]), 2)
        z = shots[game, aid]
        if z and sum(z[k] for k in ("arc", "rim", "mid")) == item["fg"]:
            item["zones"] = dict(z)
        side["players"][pid] = item
    result = {}
    for gid, g in out.items():
        if not g.get("away") or not g.get("home") or len(g["teams"]) != 2:
            continue
        for t in g["teams"].values():
            ps = list(t["players"].values())
            if (
                len(ps) < 5
                or sum(p["PTS"] for p in ps) != t["score"]
                or sum(p["m"] for p in ps) < 229
            ):
                break
            t["poss"] = round(
                sum(p["fg"] + 0.44 * p["ft"] - p["orb"] + p["to"] for p in ps), 2
            )
        else:
            result[gid] = g
    if len(result) < 30:
        raise ValueError("insufficient completed games")
    return result


def rows(raw):
    return csv.DictReader(io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8-sig"))


def num(x):
    try:
        v = float(x)
        return v if math.isfinite(v) else 0
    except (TypeError, ValueError):
        return 0


def football(weekly, plays, chart, games):
    # FTN charting supplied via nflverse. Never treat an uncharted play as a non-first read.
    reads = {}
    pressure = {}
    for row in rows(chart) if chart else []:
        key = row["nflverse_game_id"], row["nflverse_play_id"]
        if row["read_thrown"] in ("1", "2", "SD", "DES", "CHK"):
            reads[key] = row["read_thrown"]
        if row.get("n_blitzers", "").isdigit() and num(row.get("n_pass_rushers")) > 0:
            pressure[key] = int(row["n_blitzers"]) > 0
    context = defaultdict(Counter)
    defenses = defaultdict(Counter)
    for r in rows(gzip.decompress(plays)):
        gid = r["game_id"]
        if gid not in games or r["play_type"] not in ("pass", "run"):
            continue
        team = r["posteam"]
        d = defenses[gid, r["defteam"]]
        if r.get("score_differential") and num(r["qtr"]) >= 3:
            margin = num(r["score_differential"])
            script = (
                "trailing" if margin <= -7 else "leading" if margin >= 7 else "close"
            )
            d[script] += 1
            d[script + "_pass"] += int(r["play_type"] == "pass")
        if r["play_type"] == "pass":
            if (gid, r["play_id"]) in pressure:
                d["charted_passes"] += 1
                d["blitzes"] += int(pressure[gid, r["play_id"]])

            d["passes"] += 1
            d["deep"] += int(num(r["air_yards"]) >= 20)
            d["explosive"] += int(num(r["receiving_yards"]) >= 20)
            d["middle"] += int(r["pass_location"] == "middle")
            d["sack"] += int(num(r["sack"]))
        else:
            d["runs"] += 1
        receiver = r["receiver_player_id"]
        c = context[gid, team, receiver]
        if receiver:
            read_type = reads.get((gid, r["play_id"]))
            if read_type:
                c["charted"] += 1
                c["first"] += int(read_type == "1")
            c["rz_targets"] += int(0 < num(r["yardline_100"]) <= 20)
            c["deep_targets"] += int(num(r["air_yards"]) >= 20)
            if r["complete_pass"] == "1" and r.get("receiving_yards") not in (None, ""):
                yards = num(r["receiving_yards"])
                c["long_rec"] = max(c.get("long_rec", yards), yards)
        if r["rusher_player_id"] and r.get("rushing_yards") not in (None, ""):
            c = context[gid, team, r["rusher_player_id"]]
            c["rz_rushes"] += int(0 < num(r["yardline_100"]) <= 20)
            v = num(r["rushing_yards"])
            c["long_rush"] = max(c.get("long_rush", v), v)
    fields = "receiving_air_yards receiving_yards_after_catch air_yards_share target_share targets receptions receiving_yards carries rushing_yards attempts completions passing_yards fg_att fg_made pat_att pat_made".split()
    out = []
    from .receiver import enrich
    from .nfl_passing_finals import build as passing_finals

    passing = passing_finals(rows(weekly), rows(gzip.decompress(plays)), games,
                             hashlib.sha256(weekly).hexdigest(), hashlib.sha256(plays).hexdigest())
    longest = {(gid, row["team"], row["player_id"]): row["actual"]
               for gid, receipt in passing["games"].items() for row in receipt["actuals"]}

    shares, epa = enrich(rows(weekly), games)
    for r in rows(weekly):
        g = games.get(r["game_id"])
        if (
            not g
            or {g["home"], g["away"]} != {r["team"], r["opponent_team"]}
            or r["position"] not in ("K", "QB", "WR", "RB", "TE", "FB")
        ):
            continue
        p = {k: num(r[k]) for k in fields}
        p.update(context[r["game_id"], r["team"], r["player_id"]])
        key = (r["game_id"], r["team"], r["player_id"])
        if key in longest:
            p["long_cmp"] = longest[key]
        p.update(shares.get((r["game_id"], r["team"]), {}))
        p["receiving_epa"] = epa.get((r["game_id"], r["player_id"]))
        p.update(
            id=r["player_id"],
            player=r["player_display_name"],
            team=r["team"],
            opp=r["opponent_team"],
            pos=r["position"],
            game=r["game_id"],
            kick=g["kickoff_utc"],
        )
        out.append(p)
    if len(out) < 100:
        raise ValueError("incomplete player file")
    return dict(
        script_version=3,
        receiver_version=1,
        passing_finals=passing,
        weeks=out,
        defense={g + "|" + t: dict(v) for (g, t), v in defenses.items() if t},
    )


def refresh(now, fetch=get):
    """Re-use independently successful snapshots on transport failures, never reset their age."""
    state = read(CACHE / "feeds.json", {})
    errors = []

    def update(key, hours, fn):
        prior = state.get(key, {})
        seen = stamp(prior.get("observed"))
        if seen and dt.timedelta() <= now - seen < dt.timedelta(hours=hours):
            return
        try:
            payload = fn()
            if not payload:
                raise ValueError("empty")
            old = prior.get("data", {})
            if key == "hoops" and len(payload) < len(old):
                raise ValueError("partial NBA refresh")
            if key == "football" and len(payload["weeks"]) < len(old.get("weeks", [])):
                raise ValueError("partial NFL refresh")
            state[key] = dict(observed=dt.datetime.now(UTC).isoformat(), data=payload)
        except (OSError, KeyError, ValueError, TypeError, EOFError, csv.Error) as e:
            errors.append(key + ":" + type(e).__name__)

    update("hoops", 8, lambda: hoops(now, fetch))
    games = {
        g["game_id"]: g
        for g in read(DOCS / "nfl/data/schedule_2026.json")["games"]
        if g["status"] == "final" and stamp(g["kickoff_utc"]) < now
    }

    def nfl():
        try:
            chart = fetch(NFL + "ftn_charting/ftn_charting_2026.csv")
        except OSError:
            errors.append("FTN:missing")
            chart = None
        return football(
            fetch(NFL + "stats_player/stats_player_week_2026.csv"),
            fetch(NFL + "pbp/play_by_play_2026.csv.gz"),
            chart,
            games,
        )

    from .nfl_passing_finals import refresh_needed
    passing_due = refresh_needed(
        state, games, now, read(DOCS / "model_learning.json", {}).get("held", []),
        read(DOCS / "nfl/data/boxscores/espn_verified_finals.json", {}).get("games", []))
    update(
        "football",
        12
        if (state.get("football", {}).get("data", {}).get("receiver_version") == 1
            and state.get("football", {}).get("data", {}).get("passing_finals", {}).get("version") == 1
            and not passing_due)
        else 0,
        nfl,
    )
    update(
        "stadiums",
        24,
        lambda: {
            r["game_id"]: [r["stadium"], r["roof"], r["stadium_id"]]
            for r in rows(
                fetch(
                    "https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv"
                )
            )
            if r["season"] == "2026" and r["stadium"]
        },
    )
    state["errors"] = errors
    from .nfl_final_markets import refresh as refresh_final_markets
    refresh_final_markets(state, games, now, fetch)
    save(CACHE / "feeds.json", state)
    return state


# Approximate home-venue coordinates. Only for domestic, known outdoor venues.
SITES = {
    "BAL00": (39.278, -76.623),
    "BUF00": (42.774, -78.787),
    "CAR00": (35.226, -80.853),
    "CHI98": (41.862, -87.617),
    "CIN00": (39.095, -84.516),
    "CLE00": (41.506, -81.700),
    "DEN00": (39.744, -105.020),
    "GNB00": (44.501, -88.062),
    "JAX00": (30.324, -81.637),
    "KAN00": (39.049, -94.484),
    "MIA00": (25.958, -80.239),
    "BOS00": (42.091, -71.264),
    "NYC01": (40.814, -74.074),
    "PHI00": (39.901, -75.168),
    "PIT00": (40.447, -80.016),
    "SEA00": (47.595, -122.332),
    "SFO01": (37.403, -121.970),
    "TAM00": (27.976, -82.503),
    "NAS00": (36.166, -86.771),
    "WAS00": (38.908, -76.865),
}


def weather(now, state, fetch=get):
    schedule = read(DOCS / "nfl/data/schedule_2026.json")["games"]
    venues = state.get("stadiums", {}).get("data", {})
    out = state.setdefault("weather", {})

    def forecast(game):
        gid = game["game_id"]
        tip = stamp(game["kickoff_utc"])
        v = venues.get(gid)
        if not (
            now < tip < now + dt.timedelta(days=6)
            and v
            and len(v) == 3
            and v[1] == "outdoors"
            and v[2] in SITES
        ):
            return
        previous = out.get(gid, {})
        last = stamp(previous.get("at"))
        if last and dt.timedelta() <= now - last < dt.timedelta(hours=3):
            return
        lat, lon = SITES[v[2]]
        try:
            grid = json.loads(fetch(f"https://api.weather.gov/points/{lat},{lon}"))[
                "properties"
            ]["forecastHourly"]
            if not re.fullmatch(
                r"https://api\.weather\.gov/gridpoints/[A-Z]{3}/\d+,\d+/forecast/hourly",
                grid,
            ):
                return
            data = json.loads(fetch(grid))["properties"]
            issued = stamp(data["updateTime"])
            if not issued or not dt.timedelta() <= now - issued < dt.timedelta(
                hours=18
            ):
                return
            for row in data["periods"]:
                if (
                    stamp(row["startTime"]) <= tip < stamp(row["endTime"])
                    and row["temperatureUnit"] == "F"
                ):
                    wind = re.fullmatch(r"(\d+) mph", row["windSpeed"])
                    if wind:
                        out[gid] = dict(
                            at=now.isoformat(),
                            issued=issued.isoformat(),
                            source=grid,
                            start=game["kickoff_utc"],
                            wind=int(wind[1]),
                            temp=row["temperature"],
                        )
                    break
        except (ValueError, KeyError, TypeError, OSError):
            try:
                url = f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}&hourly=temperature_2m,wind_speed_10m&temperature_unit=fahrenheit&wind_speed_unit=mph&timezone=UTC"
                data = json.loads(fetch(url))
                if (
                    data["utc_offset_seconds"] != 0
                    or data["hourly_units"]["wind_speed_10m"] != "mp/h"
                ):
                    raise ValueError("units")
                h = data["hourly"]
                i = h["time"].index(tip.strftime("%Y-%m-%dT%H:00"))
                out[gid] = dict(
                    at=now.isoformat(),
                    source="Open-Meteo",
                    start=game["kickoff_utc"],
                    wind=float(h["wind_speed_10m"][i]),
                    temp=float(h["temperature_2m"][i]),
                )
            except (ValueError, IndexError, OSError, KeyError, TypeError):
                state["errors"].append("Weather:" + gid)

    with ThreadPoolExecutor(3) as pool:
        list(pool.map(forecast, schedule))


def lineups(now, state, fetch=get):
    """Only complete exact-ID pregame starters, if ESPN publishes a pregame box."""
    state["lineups"] = {}
    tips = read(DOCS / "nba_schedule.json")["games"]
    games = [
        g
        for g in tips
        if g["game_state"] == "pre"
        and dt.timedelta() < stamp(g["start"]) - now <= dt.timedelta(minutes=90)
    ]
    if not games:
        return
    import pyarrow.parquet as pq

    try:
        raw = fetch(
            "https://raw.githubusercontent.com/sportsdataverse/hoopR-nba-data/main/nba/crosswalk/parquet/nba_player_crosswalk_2027.parquet"
        )
        ids = defaultdict(set)
        for a in pq.read_table(io.BytesIO(raw)).to_pylist():
            if a["match_confidence"] == 1 and str(a["nba_player_id"]).isdigit():
                ids[str(a["espn_athlete_id"])].add(str(a["nba_player_id"]))
    except (ValueError, OSError, KeyError):
        state["errors"].append("Lineup identity unavailable")
        return
    for g in games:
        try:
            if not re.fullmatch("401[0-9]{6}", str(g["id"])):
                continue
            raw = fetch(
                "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary?event="
                + str(g["id"])
            )
            report = json.loads(raw)
            event = report["header"]["competitions"][0]
            if (
                str(event["id"]) != str(g["id"])
                or event["status"]["type"]["state"] != "pre"
                or stamp(event["date"]) != stamp(g["start"])
            ):
                continue
            names = {g[k]: g[k + "_abbreviation"] for k in ("home", "away")}
            for side in report.get("boxscore", {}).get("players", []):
                team = names.get(side["team"]["displayName"])
                starters = [
                    ids[str(a["athlete"]["id"])]
                    for a in side["statistics"][0]["athletes"]
                    if a.get("starter") is True
                ]
                if not team or len(starters) != 5 or any(len(x) != 1 for x in starters):
                    continue
                players = sorted(set.union(*starters))
                t = dt.datetime.now(UTC)
                if len(players) == 5 and t < stamp(g["start"]):
                    state["lineups"][team] = dict(
                        ids=players, tip=stamp(g["start"]).isoformat(), at=t.isoformat()
                    )
        except (ValueError, IndexError, KeyError, OSError, TypeError):
            state["errors"].append("Lineup:" + str(g["id"]))


if __name__ == "__main__":
    print("Refreshing public observations", flush=True)
    now = dt.datetime.now(UTC)
    state = refresh(now)
    weather(now, state)
    lineups(now, state)
    save(CACHE / "feeds.json", state)
    print("Source diagnostics", state["errors"])
