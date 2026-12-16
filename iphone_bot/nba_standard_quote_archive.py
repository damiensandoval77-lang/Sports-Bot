"""Keep original standard NBA source quotes, independently of model eligibility.

Each Eastern game date has an append-only public shard. A quote can enter it
only while the game is still pretip; loading an old board does not backdate a
new archive entry. The collector commits these files together with its board.
"""
import copy
import datetime as dt
import hashlib
import json
import math
import re
from collections import defaultdict
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
FOLDER = Path("docs/nba/standard-quotes")
SCHEMA = "NBA_SOURCE_VERIFIED_STANDARD_QUOTE_ARCHIVE_V1"
STANDARD_MARKETS = ("player_points", "player_rebounds", "player_assists",
                    "player_points_rebounds_assists")
ET = ZoneInfo("America/New_York")
UTC = dt.timezone.utc


def moment(value):
    if not isinstance(value, str):
        return None
    try:
        result = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        return result.astimezone(UTC) if result.tzinfo else None
    except ValueError:
        return None


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False, allow_nan=False).encode()).hexdigest()


PARTNER = "prizepicks_partner"
BOARD_SOURCE = "nba_standard_board"


def valid_provider(q):
    event = q.get("event_id")
    if q.get("source") == "the_odds_api":
        return bool(re.fullmatch(r"[a-f0-9]{32}", str(event)))
    if q.get("source") != PARTNER:
        return False
    updated, seen, captured, start, lock = map(moment, (q.get(k) for k in
        ("provider_updated_at", "observed_at", "captured_at", "event_start", "provider_start_time")))
    return (bool(re.fullmatch(r"pp:[0-9]{1,16}", str(event)))
            and all(re.fullmatch(r"[0-9]{1,20}", str(q.get(k))) for k in
                    ("provider_projection_id", "provider_player_id"))
            and all(re.fullmatch(r"[A-Z]{3}", str(q.get(k))) for k in ("provider_team", "provider_opponent"))
            and q["provider_team"] != q["provider_opponent"]
            and q.get("odds_type") == "standard" and q.get("allowed_wager_types") == "under_or_over"
            and q.get("is_promo") is False and q.get("duration") == "Full"
            and all((updated, seen, captured, start, lock))
            and updated <= seen == captured < start <= lock <= start + dt.timedelta(minutes=15))


def valid_quote(quote, archived_at):
    """Verify quote provenance without requiring a projection or model ID."""
    if not isinstance(quote, dict) or not isinstance(archived_at, dt.datetime):
        return False
    tip, seen, captured = (moment(quote.get(k)) for k in
                           ("event_start", "observed_at", "captured_at"))
    line = quote.get("line")
    matchup = quote.get("matchup")
    sides = matchup.split(" @ ") if isinstance(matchup, str) else []
    return (quote.get("league") == "NBA" and valid_provider(quote)
            and quote.get("bookmaker") == "prizepicks" and quote.get("is_standard") is True
            and quote.get("market_key") in STANDARD_MARKETS
            and isinstance(quote.get("player"), str) and bool(quote["player"].strip())
            and bool(re.fullmatch(r"(?:401\d{6}|002\d{7})", str(quote.get("canonical_game_id", ""))))
            and len(sides) == 2 and all(s.strip() for s in sides) and sides[0] != sides[1]
            and type(line) in (int, float) and math.isfinite(line) and 0 <= line < 200
            and quote.get("player_identity_verified") is False
            and all(k in quote and quote[k] is None for k in ("model_projection", "hit_estimate", "grade"))
            and all((tip, seen, captured)) and archived_at.tzinfo is not None
            and seen <= captured <= archived_at < tip
            and captured-seen <= dt.timedelta(minutes=30))


def identity(quote):
    # The provider's display label stays source identity, never a model-player ID.
    return digest([quote[k] for k in ("league", "source", "bookmaker", "event_id",
        "canonical_game_id", "event_start", "player", "market_key", "line", "observed_at", "captured_at")])


def validate_archive(document, day):
    if (not isinstance(document, dict) or document.get("schema") != SCHEMA
            or document.get("date_eastern") != day or not isinstance(document.get("records"), list)):
        raise ValueError("Invalid standard quote archive; refusing overwrite")
    records = {}
    for record in document["records"]:
        if not isinstance(record, dict):
            raise ValueError("Malformed archived standard quote")
        quote, saved = record.get("quote"), moment(record.get("archived_at"))
        if (not saved or not valid_quote(quote, saved)
                or moment(quote["event_start"]).astimezone(ET).date().isoformat() != day
                or record.get("quote_id") != identity(quote)
                or record.get("source_sha256") != digest(quote)
                or record["quote_id"] in records):
            raise ValueError("Invalid or modified archived standard quote")
        records[record["quote_id"]] = record
    return records


def freeze(rows, day, now, previous=None):
    previous = previous if previous is not None else {
        "schema": SCHEMA, "date_eastern": day, "records": []}
    records = validate_archive(previous, day)
    candidates = defaultdict(list)
    for quote in rows:
        if valid_quote(quote, now) and moment(quote["event_start"]).astimezone(ET).date().isoformat() == day:
            candidates[identity(quote)].append(quote)
    for key, quotes in candidates.items():
        # Do not retroactively replace an original quote or model attachment.
        if key in records or len({digest(q) for q in quotes}) != 1:
            continue
        quote = copy.deepcopy(quotes[0])
        records[key] = {"quote_id": key, "archived_at": now.isoformat(),
                        "source_sha256": digest(quote), "quote": quote}
    if len(records) == len(previous["records"]):
        return previous
    return {"schema": SCHEMA, "date_eastern": day,
            "generated_at": now.isoformat(), "source": BOARD_SOURCE,
            "quote_sources": sorted({r["quote"]["source"] for r in records.values()}),
            "records": sorted(records.values(), key=lambda r: (r["quote"]["event_start"], r["quote_id"])),
            "provider_board_complete": False,
            "note": "Original standard lines saved before tipoff, including quotes without model projections. "
                    "This records observed offers; it does not establish full provider coverage or current prices."}


def archive_quotes(rows, now, root=ROOT):
    """Write only newly observed pretip quotes; never reconstruct old captures."""
    days = defaultdict(list)
    for quote in rows:
        if valid_quote(quote, now):
            days[moment(quote["event_start"]).astimezone(ET).date().isoformat()].append(quote)
    paths = []
    for day, quotes in sorted(days.items()):
        path = root / FOLDER / (day + ".json")
        previous = json.loads(path.read_text()) if path.exists() else None
        result = freeze(quotes, day, now, previous)
        if previous is None or result != previous:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(".tmp")
            temporary.write_text(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False) + "\n")
            temporary.replace(path)
        paths.append(path)
    return paths


def retain_for_public_board(rows, now):
    """Today and yesterday stay visible when later games are collected."""
    first_day = now.astimezone(ET).date() - dt.timedelta(days=1)
    return [q for q in rows if isinstance(q, dict) and (captured := moment(q.get("captured_at")))
            and valid_quote(q, captured)
            and moment(q["event_start"]).astimezone(ET).date() >= first_day]
