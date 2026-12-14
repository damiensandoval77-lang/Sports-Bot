"""Offline calibration of frozen standard lines; never changes picks or fits a model."""
import argparse
import csv
import hashlib
import io
import json
import random
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean
from zoneinfo import ZoneInfo

from audit_nfl_prospective_calibration import number, observation, timestamp

NBA_FINAL = {"NBA_CDN_FINAL", "ESPN_FINAL"}
NBA_VOID = NBA_FINAL | {"ESPN_FINAL_BOX_ABSENT_INJURY_LISTED",
                        "VERIFIED_FINAL_BOXSCORE_DNP_CROSSCHECKED",
                        "NBA_OFFICIAL_INACTIVE_CROSSCHECKED"}
NY = ZoneInfo("America/New_York")
BINS = (0, .5, .6, .7, .8, .9, 1)


NBA_BASELINE = "JOINT_2024_25_VALIDATION_RESIDUALS_20K_UNCALIBRATED"
NBA_SHADOW = "POSITION_V_POSITION_DEF_RATING_RESEARCH_ANALYTIC_V1"


def nba_probability(chance, direction):
    triple = [number(chance.get(f"modeled_{s}_probability")) for s in ("more", "less", "push")]
    selected = triple[direction == "LESS"]
    if (all(v is not None and 0 <= v <= 1 for v in triple)
            and abs(sum(triple) - 1) <= .0002
            and selected == number(chance.get("modeled_selected_probability"))):
        return selected
    return None


def normalize_nba(document, excluded):
    if document.get("status") != "FROZEN_NEW_AI_ALL_MARKET":
        raise ValueError("Not a frozen NBA standard-line ledger")
    for r in document["records"]:
        if r.get("pickem_tier") != "standard" or r.get("standard_line_two_sided_verified") is not True:
            excluded["not_exact_standard"] += 1
            continue
        start, capture, quote = map(timestamp, (r.get("start"), r.get("captured_at"), r.get("market_updated")))
        if not all((start, capture, quote)) or not quote <= capture < start:
            excluded["not_verified_pregame"] += 1
            continue
        chance = r.get("estimated_hit_chance") or {}
        direction = str(chance.get("modeled_direction") or "").upper()
        line = number(r.get("line"))
        teams = tuple(sorted((r.get("team") or "", r.get("opponent") or "")))
        if line is None or direction not in {"MORE", "LESS"} or not all((*teams, r.get("player_id"), r.get("stat"))) or teams[0] == teams[1]:
            excluded["identity_missing"] += 1
            continue
        grade, source, actual = r.get("grade"), r.get("final_source"), number(r.get("actual"))
        if grade == "GRADED" and source in NBA_FINAL and actual is not None and r.get("source_game_id"):
            outcome = "push" if actual == line else ("win" if (actual > line) == (direction == "MORE") else "loss")
            if outcome != "push" and r.get("direction_hit") is not (outcome == "win"):
                raise ValueError("NBA grade disagrees with exact line and side")
        elif grade == "EXCLUDED_VERIFIED_DNP" and source in NBA_VOID:
            outcome = "void"
        else:
            outcome = "pending"
        version = str(chance.get("method") or "unversioned")
        p = nba_probability(chance, direction) if version == NBA_BASELINE else None
        game = (start.isoformat(), teams)
        yield dict(sport="NBA", key=(game, str(r["player_id"]), r["stat"], line, direction),
                   game=game, team=r["team"], start=start, day=start.astimezone(NY).date().isoformat(), market=r["stat"],
                   version=version, capture=capture, outcome=outcome, p=p, actual=actual)


def normalize_nba_shadow(document, originals, excluded):
    if document.get("status") != "IMMUTABLE_PROSPECTIVE_MATCHUP_FORECAST_ARCHIVE" or document.get("version") != 1:
        raise ValueError("Not a prospective NBA shadow archive")
    by_key = defaultdict(list)
    for r in originals:
        by_key[r["key"], r["team"]].append(r)
    for row in document["forecasts"]:
        start, capture, archived = map(timestamp, (row.get("start"), row.get("captured_at"),
                                                 row.get("research_snapshot_captured_at")))
        chance = row.get("estimated_hit_chance") or {}
        provenance = chance.get("source_provenance") or {}
        when = [timestamp(provenance.get(k)) for k in
                ("position_observed_at","rating_observed_at","player_observed_at","minutes_snapshot_at")]
        if (not all((start, capture, archived, *when)) or not max(when) <= capture <= archived < start
                or chance.get("method") != NBA_SHADOW or chance.get("research_only") is not True
                or row.get("observed_as_prospective") is not True or not row.get("source_run_id")
                or row["source_run_id"] != chance.get("model_id")):
            excluded["shadow_unverified_provenance"] += 1
            continue
        teams = tuple(sorted((row.get("team") or "", row.get("opponent") or "")))
        direction = row.get("original_side")
        key = ((start.isoformat(), teams), str(row.get("player_id") or ""), row.get("stat"),
               number(row.get("line")), direction)
        matches = [r for r in by_key[key, row.get("team")] if r["capture"] <= capture]
        if not matches:
            excluded["shadow_no_original_frozen_pick"] += 1
            continue
        r = min(matches, key=lambda r: r["capture"])
        yield dict(r, capture=capture, version=f"{NBA_SHADOW}/{row['source_run_id']}",
                   p=nba_probability(chance, direction))


def normalize_nfl(rows, schedule, excluded):
    games = {g["game_id"]: g for g in schedule["games"]}
    for r in rows:
        if r.get("odds_type") != "standard":
            excluded["not_exact_standard"] += 1
            continue
        game_id = r.get("game_id")
        game = games.get(game_id, {})
        start, capture = timestamp(game.get("kickoff_utc")), timestamp(r.get("captured_at"))
        if not start or not capture or capture >= start:
            excluded["not_verified_pregame"] += 1
            continue
        direction, line = str(r.get("pick") or "").upper(), number(r.get("line"))
        if (line is None or direction not in {"MORE", "LESS"} or not r.get("player_id") or not r.get("target")
                or not r.get("team") or not r.get("opponent") or r["team"] == r["opponent"]
                or {r["team"], r["opponent"]} != {game.get("home"), game.get("away")}):
            excluded["identity_missing"] += 1
            continue
        actual, grade = number(r.get("actual")), r.get("grade_status")
        if grade == "graded" and game.get("status") == "final" and actual is not None:
            result = "Push" if actual == line else ("More" if actual > line else "Less")
            outcome = "push" if result == "Push" else ("win" if result.upper() == direction else "loss")
            if (r.get("result") != result or (outcome == "push" and r.get("won") not in ("", None))
                    or (outcome != "push" and number(r.get("won")) != int(outcome == "win"))):
                raise ValueError("NFL grade disagrees with exact line and side")
        elif grade == "void_verified_inactive" and game.get("status") == "final":
            outcome = "void"
        else:
            outcome = "pending"
        evidence, why = observation(r, games)
        if why in {"outcome_mismatch", "grade_mismatch"}:
            raise ValueError("NFL probability evidence disagrees with grade")
        p = None
        try:
            e = json.loads(r.get("matchup_evidence") or "{}")
            version = f"{e['model_id']}/{e['schema']}/{e['artifact_sha256']}/{e['method']}"
        except (KeyError, ValueError, TypeError):
            version = "unversioned"
        if evidence and version != "unversioned":
            p = evidence["p"]
        yield dict(sport="NFL", key=(game_id, r["player_id"], r["target"], line, direction),
                   game=game_id, day=start.astimezone(NY).date().isoformat(), market=r["target"],
                   version=version, capture=capture, outcome=outcome, p=p, actual=actual)


def cluster(values):
    """Each date, then each game within it, gets equal weight; bootstrap full dates."""
    by_day = defaultdict(lambda: defaultdict(list))
    for row, value in values:
        by_day[row["day"]][row["game"]].append(value)
    daily = [mean(mean(game) for game in by_day[d].values()) for d in sorted(by_day)]
    interval = None
    if len(daily) >= 7:
        rng = random.Random(919)
        draws = sorted(mean(rng.choices(daily, k=len(daily))) for _ in range(1000))
        interval = [draws[25], draws[974]]
    return {"rows": len(values), "games": sum(map(len, by_day.values())), "dates": len(daily),
            "date_game_weighted": mean(daily) if daily else None, "date_bootstrap_95": interval}


def scored(r):
    return r["p"] is not None and r["outcome"] in {"win", "loss", "push"}


def brier(r):
    return (r["p"] - (r["outcome"] == "win")) ** 2


def summarize(rows):
    counts = Counter(r["outcome"] for r in rows)
    eligible = [r for r in rows if scored(r)]
    settled = counts["win"] + counts["loss"]
    resolved = settled + counts["push"]
    bins = []
    for lo, hi in zip(BINS, BINS[1:]):
        items = [r for r in eligible if lo <= r["p"] < hi or hi == 1 and r["p"] == 1]
        observed = cluster([(r, int(r["outcome"] == "win")) for r in items])
        predicted = cluster([(r, r["p"]) for r in items])
        bins.append(dict(lower=lo, upper=hi, **observed,
                         share_of_probability_rows=len(items)/len(eligible) if eligible else None,
                         share_of_resolved_rows=len(items)/resolved if resolved else None,
                         predicted_date_game_weighted=predicted["date_game_weighted"]))
    return dict(rows=len(rows), outcomes={s: counts[s] for s in ("win", "loss", "push", "void", "pending")},
                settled_hit_rate=counts["win"]/settled if settled else None,
                probability_coverage=len(eligible)/resolved if resolved else None,
                brier=cluster([(r, brier(r)) for r in eligible]), bins=bins)


def compare(left, right):
    lmap = {r["key"]: r for r in left}
    rmap = {r["key"]: r for r in right}
    deltas = []
    for key in lmap.keys() & rmap.keys():
        a, b = lmap[key], rmap[key]
        if a["day"] != b["day"]:
            raise ValueError("Paired game disagrees on date")
        if scored(a) and scored(b):
            if a["outcome"] != b["outcome"] or a["actual"] != b["actual"]:
                raise ValueError("Paired versions disagree on verified grade")
            deltas.append((a, brier(b)-brier(a)))
    by_day = defaultdict(list)
    for pair in deltas:
        by_day[pair[0]["day"]].append(pair)
    # Progress strictly forward with complete Eastern dates; no model is fit and
    # no winning version is chosen using any date's holdout outcomes.
    folds = []
    for d in sorted(by_day):
        folds.append(dict(test_date=d, prior_paired_dates=len(folds),
                          delta_brier=cluster(by_day[d])))
    return dict(overlapping_exact_picks=len(lmap.keys() & rmap.keys()),
                union_exact_picks=len(lmap.keys() | rmap.keys()),
                paired_delta_brier=cluster(deltas), chronological_holdouts=folds)


def build(nba_documents, nfl_rows, schedule, nba_shadow=None):
    excluded = {"NBA": Counter(), "NFL": Counter()}
    observations = [r for doc in nba_documents for r in normalize_nba(doc, excluded["NBA"])]
    if nba_shadow is not None:
        observations += list(normalize_nba_shadow(nba_shadow, observations, excluded["NBA"]))
    observations += list(normalize_nfl(nfl_rows, schedule, excluded["NFL"]))
    grouped = defaultdict(dict)
    for r in sorted(observations, key=lambda r: r["capture"]):
        bucket = grouped[r["sport"], r["market"], r["version"]]
        prev = bucket.get(r["key"])
        if prev:
            if (prev["day"] != r["day"] or
                    prev["outcome"] == r["outcome"] and prev["outcome"] in {"win", "loss", "push"}
                    and prev["actual"] != r["actual"] or
                    prev["outcome"] != r["outcome"] and "pending" not in (prev["outcome"], r["outcome"]) or
                    prev["capture"] == r["capture"] and prev["p"] != r["p"]):
                raise ValueError("Conflicting frozen line observations")
            excluded[r["sport"]]["repeated_same_version_pick"] += 1
            if prev["outcome"] == "pending" and r["outcome"] != "pending":
                # Same exact pick can acquire final evidence later. Never replace
                # the earliest capture's probability with a later forecast.
                bucket[r["key"]] = {**prev, "outcome": r["outcome"], "actual": r["actual"]}
            continue
        bucket[r["key"]] = r
    cohorts = defaultdict(dict)
    for (sport, market, version), picks in sorted(grouped.items()):
        cohorts[sport, market][version] = list(picks.values())
    slices = []
    for (sport, market), versions in sorted(cohorts.items()):
        names = [v for v in versions if any(scored(r) for r in versions[v])]
        pairs = [{"baseline": a, "challenger": b, **compare(versions[a], versions[b])}
                 for i, a in enumerate(names) for b in names[i+1:]
                 if {r["key"] for r in versions[a] if scored(r)} &
                    {r["key"] for r in versions[b] if scored(r)}]
        slices.append(dict(sport=sport, market=market, versions={v: summarize(rows) for v, rows in versions.items()},
                           walk_forward_version_comparisons=pairs))
    return dict(schema="FROZEN_STANDARD_CLUSTER_CALIBRATION_V1",
                probability="Unconditional P(selected side wins); pushes are zeros only for Brier/reliability, not losses in settled hit rate",
                comparison="Paired identical sport/game/player/market/line/direction, chronological Eastern-date holdouts; positive delta favors first version; version order is lexical, not a promotion decision",
                exclusions={sport: dict(c) for sport,c in excluded.items()}, cohorts=slices)


def main(argv=None, *, read_bytes=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--nba-shadow", default="docs/matchup_shadow_archive.json", help="Use an empty value to omit the NBA shadow")
    parser.add_argument("--nba-ledger", action="append", help="Repeat for separately frozen native NBA ledgers")
    parser.add_argument("--nfl-ledger", action="append", help="Repeat for separately frozen NFL graded CSVs")
    args = parser.parse_args(argv)
    sources = {}
    def read(path):
        data = (read_bytes or Path.read_bytes)(args.root/path)
        sources[path] = hashlib.sha256(data).hexdigest()
        return data
    nba = [json.loads(read(path)) for path in (args.nba_ledger or ["docs/lagged_matchup_all_market_ledger.json"])]
    nfl = [row for path in (args.nfl_ledger or ["docs/nfl/data/pp_graded_2026.csv", "docs/nfl/data/pp_grading_pending_2026.csv"])
           for row in csv.DictReader(io.StringIO(read(path).decode("utf-8-sig")))]
    schedule = json.loads(read("docs/nfl/data/schedule_2026.json"))
    nba_shadow = json.loads(read(args.nba_shadow)) if args.nba_shadow else None
    print(json.dumps({**build(nba, nfl, schedule, nba_shadow), "source_sha256": sources}, allow_nan=False, sort_keys=True))


if __name__ == "__main__":
    main()
