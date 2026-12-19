"""Research-only tier-neutral exact-line selection. No provider requests or wagers.

First eligible standard comparator per player/game/stat in the two-hour window
is frozen, including PASS. A Goblin can compete only on the identical forecast
and current provider capture. The original offer/forecast receipts are retained.
"""
import copy
import datetime as dt
from collections import Counter, defaultdict

from iphone_bot import nba_market_projection_join as model
from iphone_bot import prizepicks_goblin_scope as goblin_scope
from iphone_bot.nba_standard_quote_archive import digest, valid_quote
from iphone_bot.nba_prospective_comparisons import probability_valid

SCHEMA = "DAMES_HIT_RATE_PAPER_V1"
MIN_CHANCE = .65
FRESH = dt.timedelta(minutes=30)
WINDOW = dt.timedelta(hours=2)
LOCK = dt.timedelta(minutes=2)


def key(c):
    return digest([c["sport"], c["game_id"], c["start"], c["player_id"], c["team"], c["stat"]])


def signature(record):
    c, e = record["candidate"], record["model_evidence"]
    p = e["probability"]
    return (key(c), e["model_reference"], e["forecast_captured_at"], e["projection"],
            p["reference_id"], p["reference_sha256"], p["method"], p["sample_size"],
            c["captured_at"])


def select(baseline, alternates):
    """Select the greatest raw modeled win mass; exact ties prefer standard.
    No final outcome, price, or retrospective hit rate participates.
    """
    b = baseline["candidate"]
    if b["tier"] != "standard":
        raise ValueError("Standard comparator required")
    comparable = [a for a in alternates if a["candidate"]["tier"] == "goblin"
                  and signature(a) == signature(baseline)]
    choices = [baseline] + comparable
    choices.sort(key=lambda a: (-a["candidate"]["probability"]["value"],
                                a["candidate"]["tier"] != "standard",
                                a["candidate"]["id"]))
    chosen = choices[0]
    return chosen if chosen["candidate"]["probability"]["value"] >= MIN_CHANCE else None


def standard_records(board, schedule, reports, injuries, now, index, exact_model):
    coverage = board.get("partner_coverage", {})
    receipt = coverage.get("raw_scope_receipt", {})
    checked = model.when(coverage.get("checked_at"))
    if (coverage.get("status") != "observed" or not checked or not checked <= now
            or now-checked > FRESH
            or receipt.get("schema") != "NBA_PARTNER_RETURNED_SCOPE_V1"
            or model.when(receipt.get("checked_at")) != checked
            or not isinstance(receipt.get("standard_rows"), list)):
        return []
    games = {str(g.get("id")): g for g in schedule.get("games", []) if isinstance(g, dict)}
    rows = []
    for entry in receipt["standard_rows"]:
        q = entry.get("quote") if isinstance(entry, dict) else None
        if not valid_quote(q, now) or q.get("source") != "prizepicks_partner":
            continue
        if str(entry.get("provider_projection_id")) != str(q.get("provider_projection_id")):
            continue
        if model.when(q["captured_at"]) != checked:
            continue
        start = model.when(q["event_start"])
        if start-now < LOCK:
            continue
        g = games.get(str(q["canonical_game_id"]), {})
        c = dict(sport="NBA", tier="standard", source=q["source"], game_id=str(q["canonical_game_id"]),
                 start=q["event_start"], fixture=q["matchup"], player=q["player"], team=q["provider_team"],
                 opponent=q["provider_opponent"], away_team=g.get("away_abbreviation"),
                 home_team=g.get("home_abbreviation"), provider_player_id=str(q["provider_player_id"]),
                 provider_projection_id=str(q["provider_projection_id"]), stat=model.MARKETS[q["market_key"]],
                 market_key=q["market_key"], line=q["line"], side="More", captured_at=q["captured_at"],
                 observed_at=q["observed_at"])
        if c["team"] not in (c["away_team"], c["home_team"]) or c["opponent"] not in (c["away_team"], c["home_team"]):
            continue
        try:
            e, reason = exact_model(c, schedule, reports, injuries, now, index)
        except (AttributeError, TypeError, KeyError, ValueError, IndexError, OverflowError):
            continue
        if reason not in (None, "MODEL_DOES_NOT_FAVOR_GOBLIN_SIDE") or not e or not e.get("probability"):
            continue
        if not probability_valid(e):
            continue
        p = e["probability"]
        if p["more"] == p["less"]:
            continue
        c["side"] = "More" if p["more"] > p["less"] else "Less"
        c.update(player_id=e["player_id"], projection=e["projection"], model_reference=e["model_reference"],
                 forecast_captured_at=e["forecast_captured_at"], probability=dict(value=p[c["side"].lower()],
                 push=p["push"], calibrated=False, conditional_on_playing=True),
                 id=digest([q["provider_projection_id"], q["captured_at"], c["side"], q["line"]]))
        rows.append(dict(id=c["id"], candidate=c, model_evidence=e, source_receipt=copy.deepcopy(q)))
    return rows


def goblin_records(candidates, ledger, checked, board, now):
    versions = {r["id"]: r for r in ledger.get("display_versions", [])}
    receipt = board.get("partner_coverage", {}).get("goblin_scope_receipt", {})
    raw = defaultdict(list)
    for q in receipt.get("candidates", []):
        if goblin_scope.valid_quote(q, now) and model.when(q["captured_at"]) == checked:
            raw[q["id"]].append(q)
    rows = []
    for c in candidates:
        if c.get("status") != "eligible" or model.when(c.get("captured_at")) != checked:
            continue
        v = versions.get(c.get("display_version_id"))
        if not v or not v.get("model_evidence", {}).get("probability"):
            continue
        offers = raw.get(c["id"], [])
        if len(offers) != 1 or not probability_valid(v["model_evidence"]):
            continue
        q = offers[0]
        if any(q.get(k) != c.get(k) for k in ("id", "line", "side", "start", "game_id",
               "provider_player_id", "provider_projection_id", "captured_at", "observed_at")):
            continue
        rows.append(dict(id=c["id"], candidate=copy.deepcopy(c), model_evidence=copy.deepcopy(v["model_evidence"]),
                         source_receipt=copy.deepcopy(q), display_version_id=v["id"]))
    return rows

def summarize(outcomes):
    counts = Counter(x["status"] for x in outcomes)
    decisions = counts["win"] + counts["loss"]
    return dict(records=len(outcomes), wins=counts["win"], losses=counts["loss"], pushes=counts["push"],
                voids=counts["void"], pending=counts["pending"], overdue=counts["overdue"],
                conflicting=counts["conflicting"], hit_rate=counts["win"]/decisions if decisions else None)


def build(board, schedule, reports, injuries, finals, game_ids, departures, now, index, candidates,
          ledger, exact_model, settle, *, profiles=None, learning_report=None):
    prior = ledger.get("hit_rate_trials", [])
    if not isinstance(prior, list):
        raise ValueError("Malformed hit-rate trial ledger")
    trials = {}
    for row in prior:
        if (row.get("sha256") != digest({k: v for k, v in row.items() if k != "sha256"})
                or row["id"] in trials or row["id"] != key(row["baseline"]["candidate"])):
            raise ValueError("Changed or duplicate original hit-rate trial")
        trials[row["id"]] = row
    standards = defaultdict(list)
    for r in standard_records(board, schedule, reports, injuries, now, index, exact_model):
        standards[key(r["candidate"])].append(r)
    checked = model.when(board.get("partner_coverage", {}).get("checked_at"))
    goblins = defaultdict(list)
    for r in goblin_records(candidates, ledger, checked, board, now):
        goblins[key(r["candidate"])].append(r)
    current, holds, daily_records, shadow_records = [], Counter(), [], []
    # Council raw and learned arms see the same genuine offers, including
    # eligible Goblins with no available standard comparator. The existing
    # paired standard/Goblin experiment still requires a standard comparator.
    council_records=[r for group in goblins.values() for r in group]
    for k, group in sorted(standards.items()):
        # An ambiguous center line must not be chosen by its ease.
        if len({(r["candidate"]["line"], r["candidate"]["side"], signature(r)) for r in group}) != 1:
            holds["ambiguous_standard"] += 1
            continue
        b = min(group, key=lambda r: r["id"])
        council_records.append(b)
        alts = goblins.get(k, [])
        selected = select(b, alts)
        daily_records.append((k, b, selected))
        # Train and rank only the same genuine comparable offer universe.
        shadow_records.extend([b, *(a for a in alts if signature(a)==signature(b))])
        c = b["candidate"]
        public = dict(id=k, player=c["player"], player_id=c["player_id"], team=c["team"],
                      game_id=c["game_id"], start=c["start"], fixture=c["fixture"], stat=c["stat"],
                      observed_at=c["observed_at"], baseline_line=c["line"], baseline_side=c["side"],
                      baseline_probability=c["probability"]["value"], selected=None)
        if selected:
            sc = selected["candidate"]
            public["selected"] = dict(tier=sc["tier"], line=sc["line"], side=sc["side"],
                                      estimate=sc["probability"]["value"], projection=sc["projection"])
        else:
            holds["below_research_threshold"] += 1
        current.append(public)
        if k not in trials and LOCK <= model.when(c["start"])-now <= WINDOW:
            row = dict(id=k, frozen_at=now.isoformat(), baseline=copy.deepcopy(b),
                       selected=copy.deepcopy(selected), policy=SCHEMA)
            row["sha256"] = digest(row)
            trials[k] = row
    if trials:
        ledger["hit_rate_trials"] = sorted(trials.values(), key=lambda r:r["id"])
    baseline_outcomes, selected_outcomes, pairs = [], [], []
    for row in trials.values():
        b = {**row["baseline"], "frozen_at":row["frozen_at"]}
        bo = settle(b, finals, game_ids, now, departures)
        baseline_outcomes.append(bo)
        so = None
        if row["selected"] is not None:
            s = {**row["selected"], "frozen_at":row["frozen_at"]}
            so = settle(s, finals, game_ids, now, departures)
            selected_outcomes.append(so)
        pairs.append(dict(id=row["id"], baseline=bo, selected=so,
                          tier=row["selected"]["candidate"]["tier"] if so else None))
    same_sample = [p for p in pairs if p["selected"] is not None
                   and p["baseline"]["status"] in ("win","loss","push")
                   and p["selected"]["status"] in ("win","loss","push")]
    by_tier = {tier:summarize([p["selected"] for p in pairs if p["tier"] == tier])
               for tier in ("standard","goblin")}
    current.sort(key=lambda r: (r["selected"] is None, -(r["selected"] or {}).get("estimate",0), r["id"]))
    from iphone_bot import hit_rate_daily
    daily_ranks = hit_rate_daily.build(ledger, daily_records, schedule, now,
        lambda record: settle(record, finals, game_ids, now, departures), summarize)
    from learning import hit_rate_learning
    learned_daily=hit_rate_learning.daily_shadow(ledger, shadow_records, schedule, now, profiles or {},
        lambda record: settle(record, finals, game_ids, now, departures))
    from learning import model_council
    council=model_council.build(ledger,council_records,schedule,now,profiles or {},learning_report,
        lambda record: settle(record, finals, game_ids, now, departures))
    return dict(schema=SCHEMA, validated=False, research_only=True, sport="NBA",
                daily_ranks=daily_ranks, learned_daily=learned_daily, model_council=council,
                minimum_raw_estimate=MIN_CHANCE, freeze_window_minutes=120,
                current=current, withheld=dict(holds), trials=len(trials),
                passes=sum(r["selected"] is None for r in trials.values()),
                baseline_all=summarize(baseline_outcomes), selected_all=summarize(selected_outcomes),
                paired_baseline=summarize([p["baseline"] for p in same_sample]),
                paired_selected=summarize([p["selected"] for p in same_sample]),
                selected_by_tier=by_tier, outcomes=pairs,
                additional_provider_requests=0, automatic_wagers=False,
                nfl_status="No verified current NFL alternate-side source; NFL not enrolled",
                note="Uncalibrated paper research, conditional on playing. Original standard comparator and first selection are frozen per player/game/stat. No payout or real-money recommendation.")
