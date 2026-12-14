"""Add exact-game inactive evidence from the NFL's official weekly reports.

Only explicit names in a team's inactive list qualify. A stable GSIS identity,
the exact scheduled fixture and a matching official game link are required.
Absence from a report or a boxscore is never interpreted as a DNP.
"""
import csv
import hashlib
import io
import json
import re
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

YEAR = 2026
ROOT = Path("docs/nfl/data")
REGISTRY_SOURCE = "https://github.com/nflverse/nflverse-data/releases/download/players/players.csv"
SCHEMA = "OFFICIAL_NFL_INACTIVE_WITH_GSIS_IDENTITY_V1"
TEAM_NAMES = {
    "CARDINALS": "ARI", "FALCONS": "ATL", "RAVENS": "BAL", "BILLS": "BUF",
    "PANTHERS": "CAR", "BEARS": "CHI", "BENGALS": "CIN", "BROWNS": "CLE",
    "COWBOYS": "DAL", "BRONCOS": "DEN", "LIONS": "DET", "PACKERS": "GB",
    "TEXANS": "HOU", "COLTS": "IND", "JAGUARS": "JAX", "CHIEFS": "KC",
    "RAMS": "LA", "CHARGERS": "LAC", "RAIDERS": "LV", "DOLPHINS": "MIA",
    "VIKINGS": "MIN", "PATRIOTS": "NE", "SAINTS": "NO", "GIANTS": "NYG",
    "JETS": "NYJ", "EAGLES": "PHI", "STEELERS": "PIT", "49ERS": "SF",
    "NINERS": "SF", "SEAHAWKS": "SEA", "BUCCANEERS": "TB", "TITANS": "TEN",
    "COMMANDERS": "WAS",
}
SLUGS = {team: name.lower() for name, team in TEAM_NAMES.items() if name != "NINERS"}


def normalized_name(value):
    value = unicodedata.normalize("NFKD", str(value)).casefold()
    return "".join(c for c in value if c.isalnum())


def article_url(week):
    if type(week) is not int or not 1 <= week <= 18:
        raise ValueError("Invalid NFL regular-season week")
    return f"https://www.nfl.com/news/nfl-week-{week}-inactives-players-ruled-out-sunday-{YEAR}-season"


class ReportParser(HTMLParser):
    """Read only rich-text article sections, never unrelated navigation."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rich_depth = 0
        self.capture = None
        self.capture_parts = []
        self.team = None
        self.entries = []
        self.game_links = set()
        self.jsonld = []
        self.script_parts = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "script" and attrs.get("type") == "application/ld+json":
            self.script_parts = []
        if tag == "a":
            href = attrs.get("href", "")
            if href.startswith("/games/"):
                href = "https://www.nfl.com" + href
            if href.startswith("https://www.nfl.com/games/"):
                self.game_links.add(href.split("?")[0].rstrip("/"))
        if tag == "div":
            if self.rich_depth:
                self.rich_depth += 1
            elif "story-part-rich-text-editor-wrapper" in attrs.get("class", "").split():
                self.rich_depth = 1
                self.team = None
        if self.rich_depth and tag in {"h2", "h3", "p", "li"} and self.capture is None:
            self.capture = tag
            self.capture_parts = []

    def handle_data(self, data):
        if self.script_parts is not None:
            self.script_parts.append(data)
        if self.capture is not None:
            self.capture_parts.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self.script_parts is not None:
            try:
                self.jsonld.append(json.loads("".join(self.script_parts)))
            except (ValueError, TypeError):
                pass
            self.script_parts = None
        if tag == self.capture:
            text = " ".join("".join(self.capture_parts).split())
            if tag in {"h2", "h3", "p"}:
                if text.upper() in TEAM_NAMES:
                    self.team = TEAM_NAMES[text.upper()]
                elif tag in {"h2", "h3"}:
                    self.team = None
            elif self.team:
                # Emergency quarterbacks can be activated. Their eligibility
                # requires final participation evidence, not this label alone.
                if not re.search(r"emergency|designated\s+third", text, re.I):
                    match = re.fullmatch(r"([A-Za-z/]+)\s+([^()]+?)(?:\s*\([^()]*\))?", text)
                    if match:
                        self.entries.append((self.team, match.group(2).strip()))
            self.capture = None
            self.capture_parts = []
        if tag == "div" and self.rich_depth:
            self.rich_depth -= 1
            if not self.rich_depth:
                self.team = None


def parse_report(raw, week):
    parser = ReportParser()
    parser.feed(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
    url = article_url(week)
    articles = [entry for entry in parser.jsonld if isinstance(entry, dict)
                and entry.get("@type") in {"NewsArticle", "Article"} and entry.get("url") == url]
    if len(articles) != 1:
        raise ValueError("Official inactive article identity is missing or ambiguous")
    article = articles[0]
    if (not re.search(rf"\bWeek {week} inactives\b", article.get("headline", ""), re.I)
            or not re.search(rf"\b{YEAR} NFL season\b", article.get("description", ""))):
        raise ValueError("Official inactive article has wrong season/week")
    published = article.get("datePublished", "")
    try:
        timestamp = datetime.fromisoformat(published.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        raise ValueError("Official inactive report lacks publication time") from None
    if timestamp.tzinfo is None or timestamp.year != YEAR or timestamp > datetime.now(timezone.utc):
        raise ValueError("Invalid official inactive publication time")
    if not parser.entries or not parser.game_links:
        raise ValueError("Official inactive report is empty or has no exact fixtures")
    return {"url": url, "week": week, "published_at": published,
            "entries": set(parser.entries), "game_links": parser.game_links,
            "source_sha256": hashlib.sha256(raw if isinstance(raw, bytes) else raw.encode()).hexdigest()}


def registry_index(rows):
    result = {}
    for row in rows:
        pid = row.get("gsis_id")
        if not pid:
            continue
        if pid in result:
            raise ValueError("Duplicate GSIS player registry identity")
        result[pid] = row
    return result


def collect_inactives(candidates, games, reports, registry):
    result = {}
    for row in candidates:
        gid, pid, team = row.get("game_id"), row.get("player_id"), row.get("team")
        game = games.get(gid, {})
        if (game.get("status") != "final" or game.get("home_score") is None
                or game.get("away_score") is None or team not in {game.get("home"), game.get("away")}):
            continue
        week = int(game["week"])
        report = reports.get(week)
        identity = registry.get(pid)
        if not report or not identity or not identity.get("display_name"):
            continue
        name = normalized_name(identity["display_name"])
        if not name or normalized_name(row.get("player")) != name:
            continue
        matches = [listed for listed_team, listed in report["entries"]
                   if listed_team == team and normalized_name(listed) == name]
        if len(matches) != 1:
            continue
        game_link = ("https://www.nfl.com/games/"
                     f"{SLUGS[game['away']]}-at-{SLUGS[game['home']]}-{YEAR}-reg-{week}")
        if game_link not in report["game_links"]:
            continue
        result[(gid, pid)] = {
            "game_id": gid, "player_id": pid, "player": row["player"], "team": team,
            "published_at": report["published_at"], "source_url": report["url"],
            "source": "Official NFL game-day inactive list with exact GSIS identity",
            "evidence": {"schema": SCHEMA, "week": week, "season": YEAR,
                         "game_url": game_link, "listed_player": matches[0],
                         "source_sha256": report["source_sha256"],
                         "identity_source": REGISTRY_SOURCE,
                         "gsis_id": pid, "registry_display_name": identity["display_name"]},
        }
    return list(result.values())


def validate_record(row, game):
    proof = row.get("evidence")
    if not proof or proof.get("schema") != SCHEMA:
        return False
    if not game or game.get("status") != "final":
        return False
    week = int(game["week"])
    expected_url = ("https://www.nfl.com/games/"
                    f"{SLUGS[game['away']]}-at-{SLUGS[game['home']]}-{YEAR}-reg-{week}")
    return (row.get("game_id") == game.get("game_id")
            and bool(normalized_name(row.get("player")))
            and proof.get("season") == YEAR and proof.get("week") == week
            and row.get("source_url") == article_url(week)
            and row.get("team") in {game["home"], game["away"]}
            and proof.get("game_url") == expected_url
            and proof.get("identity_source") == REGISTRY_SOURCE
            and proof.get("gsis_id") == row.get("player_id")
            and bool(re.fullmatch(r"[a-f0-9]{64}", str(proof.get("source_sha256", ""))))
            and normalized_name(proof.get("listed_player")) == normalized_name(row.get("player"))
            and normalized_name(proof.get("registry_display_name")) == normalized_name(row.get("player")))


def merge_saved_evidence(saved, root=ROOT):
    """Reapply already verified additions after a concurrent main publication."""
    from reconcile_nfl_picks import write_json_if_changed
    root = Path(root)
    incoming = json.loads(Path(saved).read_text())
    path = root / "verified_inactives_2026.json"
    current = json.loads(path.read_text())
    if incoming.get("season") != YEAR or current.get("season") != YEAR:
        raise ValueError("Wrong inactive evidence season")
    games = {game["game_id"]: game for game in json.loads((root / "schedule_2026.json").read_text())["games"]}
    records = {(row["game_id"], row["player_id"]): row for row in current["inactives"]}
    for row in incoming["inactives"]:
        key = (row["game_id"], row["player_id"])
        prior = records.get(key)
        if prior:
            if any(prior.get(field) != row.get(field) for field in ("game_id", "player_id", "team", "player")):
                raise ValueError("Concurrent inactive identity conflict")
            continue
        if not validate_record(row, games.get(row["game_id"])):
            raise ValueError("Cannot restore unverified inactive evidence")
        records[key] = row
    write_json_if_changed(path, {**current, "inactives": sorted(records.values(), key=lambda row: (row["game_id"], row["player_id"]))})


def download(url):
    request = urllib.request.Request(url, headers={"User-Agent": "DamesPicks-NFLGradeVerifier"})
    with urllib.request.urlopen(request, timeout=35) as response:
        if response.url.split("?")[0].rstrip("/") != url:
            # GitHub release assets legitimately redirect to their CDN.
            if not url.startswith("https://github.com/nflverse/"):
                raise ValueError("Official inactive source redirected to a different article")
        return response.read()


def run(root=ROOT, cached_reports=None, registry_rows=None):
    from reconcile_nfl_picks import read_csv, closing, ARCHIVE, write_json_if_changed
    root = Path(root)
    schedule = json.loads((root / "schedule_2026.json").read_text())
    games = {game["game_id"]: game for game in schedule["games"]}
    if schedule.get("season") != YEAR or len(games) != 272:
        raise ValueError("Incomplete NFL season schedule")
    finals = {gid for gid, game in games.items() if game.get("status") == "final"}
    candidates = closing(read_csv(root / ARCHIVE.name), finals)
    path = root / "verified_inactives_2026.json"
    previous = json.loads(path.read_text()) if path.exists() else {"season": YEAR, "inactives": []}
    if previous.get("season") != YEAR:
        raise ValueError("Wrong prior inactive season")
    existing = {(row["game_id"], row["player_id"]): row for row in previous.get("inactives", [])}
    candidates = [row for row in candidates if (row["game_id"], row["player_id"]) not in existing]
    registry_rows = registry_rows if registry_rows is not None else csv.DictReader(
        io.StringIO(download(REGISTRY_SOURCE).decode("utf-8")))
    registry = registry_index(registry_rows)
    reports, failures = {}, []
    for week in sorted({int(games[row["game_id"]]["week"]) for row in candidates}):
        try:
            raw = cached_reports.get(week) if cached_reports is not None else download(article_url(week))
            if raw is not None:
                reports[week] = parse_report(raw, week)
        except urllib.error.HTTPError as error:
            if error.code != 404:
                failures.append({"week": week, "reason": f"HTTP_{error.code}"})
        except (OSError, ValueError) as error:
            failures.append({"week": week, "reason": type(error).__name__})
    added = collect_inactives(candidates, games, reports, registry)
    for row in added:
        if not validate_record(row, games.get(row["game_id"])):
            raise ValueError("Invalid new official inactive evidence")
        existing[(row["game_id"], row["player_id"])] = row
    output = {**previous, "inactives": sorted(existing.values(), key=lambda row: (row["game_id"], row["player_id"]))}
    write_json_if_changed(path, output)
    result = {"official_inactive_records": len(existing), "new_records": len(added),
              "reviewed_weeks": sorted(reports), "source_failures": failures}
    print("NFL official inactive evidence:", json.dumps(result, sort_keys=True))
    if failures:
        raise RuntimeError("Some inactive reports could not be verified; durable prior evidence retained")
    return result


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--merge-evidence")
    args = parser.parse_args()
    if args.merge_evidence:
        merge_saved_evidence(args.merge_evidence)
    else:
        run()
