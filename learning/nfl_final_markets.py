"""One-game, explicit final statistics for markets absent from offensive boxes.

These receipts settle frozen research forecasts only. They do not replace the
historical training feed, infer inactivity, or reconstruct a passer's longest
completion from receiving yards (lateral credit can differ).
"""
import copy
import csv
import hashlib
import io
import json
import math
import re
from .feeds import DOCS, dt, read, stamp

SCHEMA = "NFL_EXPLICIT_EXTENDED_FINAL_V1"
IDENTITY_REVISION = "verified_cook_alias_v1"
SUMMARY = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/summary?event={}"
REGISTRY = "https://github.com/nflverse/nflverse-data/releases/download/players/players.csv"
MARKETS = {"Longest Reception", "Longest Rush", "Kicking Points", "FG Made"}
ALIASES = {"WSH": "WAS", "LAR": "LA"}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def team(value):
    return ALIASES.get(value, value)


def name(value):
    import unicodedata
    return re.sub("[^a-z0-9]", "", unicodedata.normalize("NFKD", str(value)).encode("ascii", "ignore").decode().lower())


def exact_player_name(identity, athlete, *, allow_cook_alias=True):
    if not identity:
        return False
    aliases = {name(identity.get("display_name", ""))}
    aliases.update(name(identity[k] + " " + identity["last_name"])
                   for k in ("first_name", "football_name")
                   if identity.get(k) and identity.get("last_name"))
    # ESPN/Buffalo use the suffix; the GSIS crosswalk also lists James Cook.
    # Do not strip suffixes globally or use a name in place of an ID.
    if (allow_cook_alias
            and (str(athlete.get("id", "")), identity.get("gsis_id")) == ("4379399", "00-0037248")
            and aliases.intersection({"jamescook", "jamescookiii"})):
        aliases.update({"jamescook", "jamescookiii"})
    observed = name(athlete.get("displayName") or "")
    return bool(observed) and observed in aliases


def integer(value, low=0, high=10000):
    if isinstance(value, bool) or not re.fullmatch(r"-?\d+", str(value)):
        raise ValueError("Noninteger final component")
    result = int(value)
    if not low <= result <= high:
        raise ValueError("Final component out of range")
    return result


def fraction(value):
    parts = str(value).split("/")
    if len(parts) != 2:
        raise ValueError("Missing made/attempted component")
    made, attempted = (integer(v, high=20) for v in parts)
    if made > attempted:
        raise ValueError("Made exceeds attempts")
    return made, attempted


def reference_valid(reference, scheduled, now):
    if not isinstance(reference, dict) or not scheduled:
        raise ValueError("Missing independent final receipt")
    body = dict(reference)
    if body.pop("integrity_sha256", None) != digest(body):
        raise ValueError("Independent final receipt changed")
    if (reference.get("source") != "ESPN_COMPLETED_EXPLICIT_STATS"
            or reference.get("verified_final") is not True
            or reference.get("partial_stats") is not True
            or scheduled.get("status") != "final"
            or any(reference.get(k) != scheduled.get(k) for k in
                   ("game_id", "week", "home", "away", "home_score", "away_score", "kickoff_utc"))):
        raise ValueError("Independent final fixture mismatch")
    event = str(reference.get("espn_event_id", ""))
    observed, start = stamp(reference.get("fetched_at")), stamp(scheduled.get("kickoff_utc"))
    if (not event.isdigit() or reference.get("source_url") != SUMMARY.format(event)
            or not observed or not start or not start < observed <= now
            or reference.get("identity_source") != REGISTRY):
        raise ValueError("Independent final provenance unavailable")
    for side in ("home", "away"):
        integer(scheduled.get(side + "_score"), high=100)
    return event


def registry_rows(raw):
    rows, used = {}, {}
    for row in csv.DictReader(io.StringIO(raw)):
        eid, pid = row.get("espn_id", ""), row.get("gsis_id", "")
        if not re.fullmatch(r"\d+", eid) or not re.fullmatch(r"00-\d+", pid):
            continue
        value = {k: row.get(k, "") for k in
                 ("espn_id", "gsis_id", "display_name", "first_name", "football_name", "last_name", "position")}
        if (eid in rows and rows[eid] != value) or (pid in used and used[pid] != eid):
            raise ValueError("Ambiguous final identity registry")
        rows[eid], used[pid] = value, eid
    if not rows:
        raise ValueError("Empty final identity registry")
    return rows


def compact_payload(payload):
    return {"header": copy.deepcopy(payload.get("header")), "boxscore": {"players": [
        {"team": {"abbreviation": side.get("team", {}).get("abbreviation")}, "statistics": [
            {"name": group.get("name"), "keys": group.get("keys"), "totals": group.get("totals"),
             "athletes": [{"athlete": {"id": row.get("athlete", {}).get("id"),
                                       "displayName": row.get("athlete", {}).get("displayName")},
                           "stats": row.get("stats")} for row in group.get("athletes", [])]}
            for group in side.get("statistics", []) if group.get("name") in ("rushing", "receiving", "kicking")]}
        for side in payload.get("boxscore", {}).get("players", [])]}}


def extract(payload, scheduled, registry, event, *, allow_cook_alias=True):
    header = payload.get("header") or {}
    competitions = header.get("competitions") or []
    week = header.get("week")
    if isinstance(week, dict):
        week = week.get("number")
    if (str(header.get("id")) != event or len(competitions) != 1
            or header.get("season", {}).get("year") != 2026
            or header.get("season", {}).get("type") != 2 or week != scheduled.get("week")):
        raise ValueError("Final source event/season mismatch")
    competition = competitions[0]
    status = competition.get("status", {}).get("type", {})
    if (str(competition.get("id")) != event or status.get("completed") is not True
            or status.get("state") != "post" or competition.get("boxscoreAvailable") is not True
            or stamp(competition.get("date")) != stamp(scheduled.get("kickoff_utc"))):
        raise ValueError("Source is not the exact completed final")
    competitors = competition.get("competitors") or []
    if len(competitors) != 2:
        raise ValueError("Ambiguous final sides")
    for role in ("away", "home"):
        matching = [s for s in competitors if s.get("homeAway") == role]
        if (len(matching) != 1 or team(matching[0].get("team", {}).get("abbreviation")) != scheduled[role]
                or integer(matching[0].get("score"), high=100) != scheduled[role + "_score"]):
            raise ValueError("Final team/score mismatch")
    sides = payload.get("boxscore", {}).get("players") or []
    if len(sides) != 2 or {team(s.get("team", {}).get("abbreviation")) for s in sides} != {scheduled["home"], scheduled["away"]}:
        raise ValueError("Final box sides incomplete")
    actuals, identities = {}, {}
    for side in sides:
        club = team(side["team"]["abbreviation"])
        seen_groups = set()
        for group in side.get("statistics", []):
            kind = group.get("name")
            if kind not in ("rushing", "receiving", "kicking"):
                continue
            if kind in seen_groups:
                raise ValueError("Duplicate final category")
            seen_groups.add(kind)
            keys = group.get("keys")
            if not isinstance(keys, list) or len(set(keys)) != len(keys):
                raise ValueError("Ambiguous final columns")
            required = ({"rushingAttempts", "rushingYards", "longRushing"} if kind == "rushing" else
                        {"receptions", "receivingYards", "longReception"} if kind == "receiving" else
                        {"fieldGoalsMade/fieldGoalAttempts", "extraPointsMade/extraPointAttempts", "totalKickingPoints"})
            if not required.issubset(keys):
                continue
            seen = set()
            for row in group.get("athletes", []):
                athlete = row.get("athlete") or {}
                eid = str(athlete.get("id", ""))
                if eid in seen:
                    raise ValueError("Duplicate player/category final")
                seen.add(eid)
                values = row.get("stats")
                if not isinstance(values, list) or len(values) != len(keys):
                    raise ValueError("Incomplete final row")
                values = dict(zip(keys, values))
                identity = registry.get(eid)
                if not exact_player_name(identity, athlete, allow_cook_alias=allow_cook_alias):
                    continue
                pid = identity["gsis_id"]
                if pid in identities and identities[pid] != club:
                    raise ValueError("Player appears for both final teams")
                identities[pid] = club
                if kind == "kicking":
                    if identity.get("position") != "K":
                        continue
                    fg, attempts = fraction(values["fieldGoalsMade/fieldGoalAttempts"])
                    xp, xp_attempts = fraction(values["extraPointsMade/extraPointAttempts"])
                    points = integer(values["totalKickingPoints"], high=60)
                    if points != fg * 3 + xp:
                        raise ValueError("Kicking points disagree with made kicks")
                    if attempts + xp_attempts == 0:
                        continue
                    markets = {"FG Made": fg, "Kicking Points": points}
                else:
                    volume = integer(values["receptions" if kind == "receiving" else "rushingAttempts"], high=100)
                    integer(values["receivingYards" if kind == "receiving" else "rushingYards"], low=-200, high=1000)
                    longest = integer(values["longReception" if kind == "receiving" else "longRushing"], low=-99, high=99)
                    # No opportunity does not establish a playable zero or a DNP.
                    if volume == 0:
                        continue
                    markets = {"Longest Reception" if kind == "receiving" else "Longest Rush": longest}
                for market, value in markets.items():
                    key = (club, pid, market)
                    if key in actuals:
                        raise ValueError("Duplicate final market identity")
                    actuals[key] = value
    return [{"team": t, "player_id": p, "stat": m, "actual": v}
            for (t, p, m), v in sorted(actuals.items())]


def build(payload, reference, scheduled, registry_text, observed):
    event = reference_valid(reference, scheduled, observed)
    registry = registry_rows(registry_text)
    compact = compact_payload(payload)
    used = {str(r.get("athlete", {}).get("id", "")) for s in compact["boxscore"]["players"]
            for g in s["statistics"] for r in g["athletes"]}
    registry = {k: v for k, v in registry.items() if k in used}
    actuals = extract(compact, scheduled, registry, event)
    receipt = dict(schema=SCHEMA, game_id=scheduled["game_id"], observed_at=observed.isoformat(),
                   source_url=SUMMARY.format(event), registry_source=REGISTRY,
                   registry_sha256=hashlib.sha256(registry_text.encode()).hexdigest(), registry=registry,
                   reference=copy.deepcopy(reference), payload=compact, actuals=actuals,
                   identity_revision=IDENTITY_REVISION)
    receipt["integrity_sha256"] = digest(receipt)
    return receipt


def verify(receipt, scheduled, now):
    body = dict(receipt)
    observed = stamp(receipt.get("observed_at"))
    if (body.pop("integrity_sha256", None) != digest(body) or receipt.get("schema") != SCHEMA
            or not observed or not observed <= now or receipt.get("game_id") != scheduled.get("game_id")
            or receipt.get("registry_source") != REGISTRY
            or not re.fullmatch(r"[0-9a-f]{64}", str(receipt.get("registry_sha256", "")))):
        raise ValueError("Invalid extended final receipt")
    event = reference_valid(receipt.get("reference"), scheduled, observed)
    if receipt.get("source_url") != SUMMARY.format(event):
        raise ValueError("Extended final source mismatch")
    registry = receipt.get("registry")
    if not isinstance(registry, dict) or any(
            not isinstance(r, dict) or not re.fullmatch(r"\d+", k)
            or k != r.get("espn_id") or not re.fullmatch(r"00-\d+", str(r.get("gsis_id", "")))
            for k, r in registry.items()):
        raise ValueError("Invalid retained identity registry")
    if len({r["gsis_id"] for r in registry.values()}) != len(registry):
        raise ValueError("Ambiguous retained GSIS identity")
    revision = receipt.get("identity_revision")
    if revision not in (None, IDENTITY_REVISION):
        raise ValueError("Unknown final identity revision")
    actuals = extract(receipt.get("payload") or {}, scheduled, registry, event,
                      allow_cook_alias=revision == IDENTITY_REVISION)
    if actuals != receipt.get("actuals"):
        raise ValueError("Extended final components changed")
    return actuals


def cached_actuals(entry, scheduled, now):
    receipts = entry.get("receipts") if isinstance(entry, dict) else None
    if not isinstance(receipts, list) or not receipts:
        raise ValueError("Missing extended final observations")
    result = {}
    for receipt in receipts:
        for row in verify(receipt, scheduled, now):
            key = (row["team"], row["player_id"], row["stat"])
            if key in result and result[key] != row["actual"]:
                raise ValueError("Conflicting final observations")
            result[key] = row["actual"]
    return result


def source_volume(value):
    """The signed stats publisher serializes whole counts as JSON floats."""
    if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 100 or int(value) != value:
        return None
    return int(value)


def verified_no_play(receipt):
    """Compute research-only exclusions from a previously verified final receipt.

    A blank entry is not zero. If the athlete is omitted, the complete category
    must reconcile to its team total and have no unresolved player identities.
    """
    reference = receipt["reference"]
    registry = receipt["registry"]
    source_rows = {}
    source_duplicates = set()
    for row in reference.get("players", []):
        key = (row.get("team"), row.get("player_id"))
        if key in source_rows:
            source_duplicates.add(key)
        source_rows[key] = row
    result = set()
    for side in receipt["payload"]["boxscore"]["players"]:
        club = team(side["team"]["abbreviation"])
        groups = {g["name"]: g for g in side["statistics"]}
        for kind, field, reference_field, market in (
            ("rushing", "rushingAttempts", "carries", "Longest Rush"),
            ("receiving", "receptions", "receptions", "Longest Reception"),
        ):
            group = groups.get(kind, {})
            keys = group.get("keys") or []
            category = {}
            complete = False
            yard_field = "rushingYards" if kind == "rushing" else "receivingYards"
            if field in keys and yard_field in keys:
                index, yard_index = keys.index(field), keys.index(yard_field)
                observed_total = observed_yards = 0
                identified = True
                for row in group.get("athletes", []):
                    athlete = row["athlete"]
                    identity = registry.get(str(athlete.get("id", "")))
                    try:
                        volume = integer(row["stats"][index], high=100)
                        yards = integer(row["stats"][yard_index], low=-200, high=1000)
                    except (ValueError, TypeError, KeyError, IndexError):
                        identified = False
                        continue
                    observed_total += volume
                    observed_yards += yards
                    if not exact_player_name(identity, athlete):
                        identified = False
                        continue
                    pid = identity["gsis_id"]
                    if pid in category:
                        identified = False
                        continue
                    category[pid] = volume
                totals = group.get("totals")
                try:
                    complete = (identified and isinstance(totals, list) and len(totals) == len(keys)
                                and integer(totals[index], high=100) == observed_total
                                and integer(totals[yard_index], low=-200, high=1000) == observed_yards)
                except ValueError:
                    complete = False
            for (row_team, pid), row in source_rows.items():
                if row_team != club or (row_team, pid) in source_duplicates:
                    continue
                # The independent final ties the canonical identity to this team
                # and proves actual offensive usage, not just appearing on a roster.
                if not re.fullmatch(r"00-\d+", str(pid)) or not str(row.get("espn_id", "")).isdigit():
                    continue
                identity = registry.get(str(row["espn_id"]))
                if identity is not None and identity["gsis_id"] != pid:
                    continue
                active = any((source_volume(row.get(key)) or 0) > 0
                             for key in ("carries", "targets", "receptions", "attempts"))
                observed = row.get(reference_field)
                if not active or (observed is not None and source_volume(observed) != 0):
                    continue
                # Neither a missing athlete nor mismatching totals override a
                # positive observation. An explicit independent zero is sufficient.
                if category.get(pid, 0) > 0:
                    continue
                if observed == 0 or category.get(pid) == 0 or (complete and pid not in category):
                    result.add((club, pid, market))
    return result


def cached_no_play(entry, scheduled, now):
    # Reuse the same provenance and exact-box validation as numeric actuals.
    numeric = cached_actuals(entry, scheduled, now)
    excluded = set()
    for receipt in entry["receipts"]:
        excluded.update(verified_no_play(receipt))
    return excluded.difference(numeric)


def note(state, gid, reason):
    message = "NFL extended final " + str(gid) + ":" + reason
    errors = state.setdefault("errors", [])
    if message not in errors:
        errors.append(message)


def refresh(state, games, now, fetch, clock=None):
    clock = clock or (lambda: dt.datetime.now(dt.timezone.utc))
    cache = state.setdefault("football_final_markets", {"schema": SCHEMA, "games": {}, "attempts": {}})
    available = {}
    for gid, entry in list(cache["games"].items()):
        try:
            available[gid] = cached_actuals(entry, games.get(gid), now)
            available[gid].update(dict.fromkeys(cached_no_play(entry, games.get(gid), now), "excluded"))
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            cache.setdefault("quarantined", {})[gid] = {"reason": str(exc), "checked_at": now.isoformat()}
            cache["games"].pop(gid)
            note(state, gid, "invalid_cached_receipt")
    held = read(DOCS / "model_learning.json", {}).get("held", [])
    references = read(DOCS / "nfl/data/boxscores/espn_verified_finals.json", {}).get("games", [])
    refs = {}
    for reference in references:
        gid = reference.get("game_id")
        if gid in refs:
            refs[gid] = None
        else:
            refs[gid] = reference
    needed = {}
    for row in held:
        gid = row.get("game")
        game = games.get(gid)
        if (row.get("sport") != "NFL" or row.get("stat") not in MARKETS or not game
                or stamp(row.get("start")) != stamp(game.get("kickoff_utc"))
                or row.get("team") not in (game.get("home"), game.get("away"))
                or not stamp(game.get("kickoff_utc"))
                or not dt.timedelta() < now - stamp(game["kickoff_utc"]) <= dt.timedelta(days=7)):
            continue
        key = (row.get("team"), row.get("pid"), row.get("stat"))
        if key in available.get(gid, {}):
            continue
        last = stamp(cache["attempts"].get(gid))
        if last and dt.timedelta() <= now - last < dt.timedelta(hours=1):
            continue
        try:
            reference_valid(refs.get(gid), game, now)
        except (ValueError, TypeError, KeyError):
            continue
        needed.setdefault(gid, set()).add(key)
    # One known completed game, at most one registry plus one summary request.
    for gid in sorted(needed, key=lambda key: games[key]["kickoff_utc"])[:1]:
        cache["attempts"][gid] = now.isoformat()
        try:
            event = reference_valid(refs[gid], games[gid], now)
            registry = fetch(REGISTRY).decode("utf-8-sig")
            payload = json.loads(fetch(SUMMARY.format(event)))
            observed = clock()
            if observed < now:
                raise ValueError("Final observation clock regressed")
            receipt = build(payload, refs[gid], games[gid], registry, observed)
            rows = verify(receipt, games[gid], observed)
            current = {(r["team"], r["player_id"], r["stat"]): r["actual"] for r in rows}
            current.update(dict.fromkeys(verified_no_play(receipt).difference(current), "excluded"))
            previous = available.get(gid, {})
            if any(k in current and current[k] != v and v != "excluded" and current[k] != "excluded"
                   for k, v in previous.items()):
                raise ValueError("New final observation conflicts with retained actual")
            if needed[gid] & set(current):
                cache["games"].setdefault(gid, {"receipts": []})["receipts"].append(receipt)
            else:
                note(state, gid, "required_components_unavailable")
        except (OSError, ValueError, TypeError, KeyError) as exc:
            note(state, gid, type(exc).__name__)
    return cache


def final_actuals(state, games, now):
    result = {}
    for gid, entry in state.get("football_final_markets", {}).get("games", {}).items():
        scheduled = games.get(gid)
        if not scheduled:
            continue
        try:
            rows = cached_actuals(entry, scheduled, now)
        except (ValueError, TypeError, KeyError, AttributeError):
            note(state, gid, "invalid_cached_receipt")
            continue
        for (club, pid, market), value in rows.items():
            key = ("NFL", gid, stamp(scheduled["kickoff_utc"]), club, pid, market)
            result[key] = value
    return result


def confirmed_reference_no_play(games, now):
    """Use explicit, signed volume and participation without refetching a box."""
    references = {}
    for ref in read(DOCS / "nfl/data/boxscores/espn_verified_finals.json", {}).get("games", []):
        if not isinstance(ref, dict):
            continue
        gid = ref.get("game_id")
        references[gid] = None if gid in references else ref
    result = set()
    for gid, reference in references.items():
        game = games.get(gid)
        try:
            reference_valid(reference, game, now)
        except (ValueError, TypeError, KeyError):
            continue
        rows = {}
        duplicates = set()
        esids = {}
        for r in reference.get("players", []):
            if not isinstance(r, dict):
                continue
            club, pid, eid = r.get("team"), r.get("player_id"), str(r.get("espn_id", ""))
            if (club not in (game["home"], game["away"]) or not re.fullmatch(r"00-\d+", str(pid))
                    or not eid.isdigit()):
                continue
            if pid in rows:
                duplicates.add(pid)
            if eid in esids and esids[eid] != pid:
                duplicates.update((pid, esids[eid]))
            esids[eid] = pid
            rows[pid] = r
        for pid, r in rows.items():
            if pid in duplicates or not any((source_volume(r.get(k)) or 0) > 0
                                            for k in ("carries", "targets", "receptions", "attempts")):
                continue
            for field, market in (("carries", "Longest Rush"), ("receptions", "Longest Reception")):
                if source_volume(r.get(field)) == 0:
                    result.add(("NFL", gid, stamp(game["kickoff_utc"]), r["team"], pid, market))
    return result


def confirmed_full_boxscore_no_reception(games, now):
    """Accept explicit zero catches in the independent complete weekly source.

    Require positive offensive participation and the whole team's receiving
    counts and yards to reconcile to its passing totals. Never infer a zero
    from an absent player, incomplete box, or a partial ESPN supplement.
    This is a research exclusion for Longest Reception, not a numeric actual,
    an official void, or a change to other frozen markets.
    """
    from scripts.nfl_verified_participation import verified_offensive_snaps
    root = DOCS / "nfl/data/boxscores"
    try:
        manifest = read(root / "manifest.json", {})
    except (OSError,ValueError,TypeError):
        return set()
    if not isinstance(manifest, dict):
        return set()
    if (manifest.get("season") != 2026
            or manifest.get("source") != "nflverse stats_player_week_2026.parquet"):
        return set()
    observed = stamp(manifest.get("updated_at"))
    ids = manifest.get("game_ids")
    if (not observed or observed > now or not isinstance(ids, list)
            or any(not isinstance(gid, str) for gid in ids)
            or len(ids) != len(set(ids)) or type(manifest.get("games_with_stats")) is not int
            or manifest.get("games_with_stats") != len(ids)):
        return set()
    result = set()
    weeks = {g.get("week") for g in games.values() if isinstance(g, dict)
             and g.get("status") == "final" and type(g.get("week")) is int
             and 1 <= g["week"] <= 18}
    for week in sorted(weeks):
        try:
            doc = read(root / f"week_{week:02d}.json", {})
        except (OSError,ValueError,TypeError):
            continue
        if (not isinstance(doc, dict) or doc.get("season") != 2026
                or doc.get("week") != week or not isinstance(doc.get("games"), list)):
            continue
        records = {}
        duplicates = set()
        for game in doc["games"]:
            if not isinstance(game, dict) or not isinstance(game.get("game_id"), str):
                continue
            gid = game["game_id"]
            if gid in records:
                duplicates.add(gid)
            records[gid] = game
        for gid, box in records.items():
            scheduled = games.get(gid)
            start = stamp(scheduled.get("kickoff_utc")) if isinstance(scheduled, dict) else None
            if (gid not in ids or gid in duplicates or not start or not start < observed
                    or scheduled.get("status") != "final" or scheduled.get("week") != week
                    or any(box.get(k) != scheduled.get(k) for k in
                           ("game_id","week","away","home","away_score","home_score"))
                    or scheduled.get("away_score") is None or scheduled.get("home_score") is None):
                continue
            players = box.get("players")
            if not isinstance(players, list) or not players or any(
                not isinstance(p, dict) or not re.fullmatch(r"00-\d+", str(p.get("player_id")))
                or not isinstance(p.get("player"), str) or not p["player"].strip()
                or p.get("team") not in (scheduled["away"], scheduled["home"])
                for p in players
            ) or len({p["player_id"] for p in players}) != len(players):
                continue
            for club in (scheduled["away"],scheduled["home"]):
                rows = [p for p in players if p["team"] == club]
                catches = [source_volume(p.get("receptions")) for p in rows]
                completions = [source_volume(p.get("completions")) for p in rows]
                try:
                    receiving = [integer(p.get("receiving_yards"),low=-1000) for p in rows]
                    passing = [integer(p.get("passing_yards"),low=-1000) for p in rows]
                except (ValueError,TypeError):
                    continue
                if (not rows or any(v is None for v in catches+completions)
                        or sum(catches) != sum(completions) or sum(receiving) != sum(passing)):
                    continue
                for p in rows:
                    if (source_volume(p.get("receptions")) != 0
                            or integer(p["receiving_yards"],low=-1000) != 0
                            or source_volume(p.get("receiving_tds")) != 0):
                        continue
                    active = any((source_volume(p.get(k)) or 0) > 0
                                 for k in ("carries","targets","receptions","attempts"))
                    if active or verified_offensive_snaps(p,gid):
                        result.add(("NFL",gid,start,club,p["player_id"],"Longest Reception"))
    return result


def final_no_play(state, games, now):
    """Research-only exact keys; never usable as numerical results or DNPs."""
    result = confirmed_reference_no_play(games, now)
    result.update(confirmed_full_boxscore_no_reception(games, now))
    for gid, entry in state.get("football_final_markets", {}).get("games", {}).items():
        scheduled = games.get(gid)
        if not scheduled:
            continue
        try:
            rows = cached_no_play(entry, scheduled, now)
        except (ValueError, TypeError, KeyError, AttributeError):
            continue
        for club, pid, market in rows:
            result.add(("NFL", gid, stamp(scheduled["kickoff_utc"]), club, pid, market))
    return result
