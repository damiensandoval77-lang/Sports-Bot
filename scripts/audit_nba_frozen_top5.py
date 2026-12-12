"""Retrospective NBA Top 5 replay with strict league-slate lock and frozen inputs."""
import argparse
import hashlib
import json
import re
import subprocess
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from audit_frozen_standard_cluster_calibration import NBA_BASELINE, NY, normalize_nba, number, timestamp
from audit_nba_frozen_misses import count_outcomes, dedup

# Original workflow-published current-form objects. Git timestamp and content
# timestamp are checked independently, and both must precede the quote.
FORM_COMMITS = (
    "96d54728fb8871c5aec65e51652fc63a91606498", "3e895020b81c436af04ee5a5f86f39edc775a310",
    "32cb8896a2556f3d65e74b0a6a64f6ed85208382", "ffa4c8997dc774984990d5f1ad44e246948d8509",
    "79d97a93362c665a2e1107d5a58a539bad7bce97", "f993068776a17c714a20f864246d0d3a52d5e41b",
    "84f2c7295a57d7309f936acd741df35277cce938", "bd04362bc7f55563d0924b4a8ea46621695319df",
)
FORM_SOURCE = "Public NBA player-game CSV published by xtheredshirtx/fanduel-player-data"
MARKETS = {"PTS", "REB", "AST", "PRA"}
SIZE = 5


def iso_day(s):
    try:
        return date.fromisoformat(s).isoformat() if isinstance(s, str) and len(s) == 10 else None
    except ValueError:
        return None


def fixture_index(schedule):
    if (schedule.get("season") != "2026-27" or not schedule.get("games")
            or schedule.get("total_games") != len(schedule["games"])):
        raise ValueError("Need an exact 2026–27 season schedule")
    result = defaultdict(dict)
    for r in schedule["games"]:
        tip = timestamp(r.get("start"))
        day = iso_day(r.get("date_eastern"))
        away, home, game_id = r.get("away_abbreviation"), r.get("home_abbreviation"), str(r.get("id") or "")
        label = r.get("game")
        if not tip or not day or tip.astimezone(NY).date().isoformat() != day or not away or not home or away == home or not game_id or not label:
            raise ValueError("Invalid season fixture")
        key = (tip.isoformat(), tuple(sorted((away, home))))
        payload = (tip, game_id, away, home, label)
        if result[day].setdefault(key, payload) != payload:
            raise ValueError("Conflicting exact season fixture")
    return result


def form_index(document, committed_at, commit_sha, sha256):
    updated = timestamp(document.get("updated_at"))
    latest_day = iso_day(document.get("latest_game_date"))
    if (document.get("source") != FORM_SOURCE or document.get("season") != "2026-27"
            or document.get("is_ai") is not False or document.get("is_prizepicks") is not False
            or not updated or not committed_at or not latest_day
            or latest_day > updated.astimezone(NY).date().isoformat()
            or abs((updated - committed_at).total_seconds()) > 300):
        raise ValueError("Unexpected or unreconciled publication timestamps")
    available = max(committed_at, updated)
    by_player = defaultdict(set)
    for r in document["players"]:
        key = str(r.get("player_id") or ""), r.get("team")
        last, games = iso_day(r.get("latest_game")), number(r.get("games"))
        if not all(key) or last is None or last > latest_day or games is None or games < 5:
            continue
        for stat in sorted(MARKETS):
            l5 = number(((r.get("metrics") or {}).get(stat) or {}).get("l5"))
            if l5 is not None and 0 <= l5 <= 250:
                by_player[(*key, stat)].add((last, l5))
    return {"available": available, "updated": updated, "latest_game_date": latest_day,
            "commit": commit_sha, "sha256": sha256, "players": by_player}


def prior_form(r, forms):
    """Latest published L5 strictly before original quote, never date's future results."""
    eligible = [s for s in forms if s["available"] < r["quote"]
                and s["latest_game_date"] < r["quote"].astimezone(NY).date().isoformat()]
    if not eligible:
        return None
    s = max(eligible, key=lambda s: s["available"])
    _, player_id, market, line, side = r["key"]
    values = s["players"].get((player_id, r["team"], market), set())
    if len(values) != 1:
        return None
    last_day, l5 = next(iter(values))
    direction = 1 if side == "MORE" else -1
    return {"l5": l5, "latest_game": last_day, "source_commit": s["commit"],
            "source_available_at": s["available"].isoformat(),
            "score": direction * (l5 - line) / max(1., line)}


def numeric_rows(ledger, schedule, excluded):
    if ledger.get("status") != "FROZEN_NEW_AI_ALL_MARKET":
        raise ValueError("Need the original frozen NBA standard ledger")
    verified = []
    for raw in ledger["records"]:
        for r in normalize_nba({"status": ledger["status"], "records": [raw]}, excluded):
            if r["version"] != NBA_BASELINE or r["p"] is None or r["market"] not in MARKETS:
                excluded["not_original_rankable_probability"] += 1
                continue
            fixture = schedule.get(r["day"], {}).get(r["game"])
            if not fixture or raw.get("game") != fixture[4]:
                excluded["schedule_ambiguous_or_unmatched"] += 1
                continue
            verified.append({
                **r, "label": raw.get("player"), "quote": timestamp(raw.get("market_updated")),
                "game_id": fixture[1], "opponent": raw.get("opponent"),
                "source": raw.get("final_source"), "source_game_id": str(raw.get("source_game_id") or ""),
            })
    return verified


def earliest_market(records):
    """One threshold per exact game/player/market, from the first freeze."""
    frozen = {}
    for r in sorted(dedup(records).values(), key=lambda r: (r["capture"], r["quote"], r["key"])):
        reduced = r["key"][:3]
        old = frozen.setdefault(reduced, r)
        if (old["capture"] == r["capture"] and old["quote"] == r["quote"]
                and old["key"] != r["key"]):
            raise ValueError("Conflicting standard market at same observation time")
    return list(frozen.values())


def chosen_rows(rows, score, cap=SIZE, unique=False):
    selected = []
    seen = set()
    ranked = sorted(rows, key=lambda r: (-score(r), r["key"]))
    for r in ranked:
        player = r["key"][1]
        if unique and player in seen:
            continue
        selected.append(r)
        seen.add(player)
        if len(selected) == cap:
            break
    return selected if cap else []


def receipt(r):
    _, pid, market, line, side = r["key"]
    return {
        "game": r["game_id"], "player_id": pid, "player": r["label"], "team": r["team"],
        "opponent": r["opponent"], "market": market, "line": line, "direction": side, "original_p": r["p"],
        "quoted_at": r["quote"].isoformat(), "captured_at": r["capture"].isoformat(),
        "final_outcome": r["outcome"], "final_stat": r["actual"], "final_source": r["source"],
        "form_evidence": r.get("form"),
    }


def summarize_selection(selections, total_slots):
    result = count_outcomes(selections)
    result["unused_slots"] = total_slots - len(selections)
    result["slot_win_rate"] = result["wins"] / total_slots if total_slots else None
    return result


def mode_audit(rows, schedule, forms, days, strict):
    dags = []
    selections = defaultdict(list)
    all_markets = []
    all_unique_players = []
    for day in sorted(days):
        first_tip = min(f[0] for f in schedule[day].values())
        own_tip_rows = [r for r in rows if r["day"] == day]
        pool = earliest_market([r for r in own_tip_rows if not strict or r["capture"] < first_tip])
        all_markets.extend(pool)
        unique_pool = chosen_rows(pool, lambda r: r["p"], cap=len(pool), unique=True)
        all_unique_players.extend(unique_pool)
        common = []
        for r in pool:
            hint = prior_form(r, forms)
            if hint is not None:
                common.append({**r, "form": hint})
        p_score = lambda r: r["p"]
        f_score = lambda r: r["form"]["score"]
        arms = {
            "original": chosen_rows(pool, p_score),
            "original_one_pick_per_player": chosen_rows(pool, p_score, unique=True),
            "original_on_form_common_pool": chosen_rows(common, p_score),
            "last_five_on_form_common_pool": chosen_rows(common, f_score),
        }
        detail = {}
        for k, picks in arms.items():
            selections[k].extend(picks)
            detail[k] = {**summarize_selection(picks, SIZE), "picks_detail": [receipt(r) for r in picks]}
        dags.append({
            "date": day, "league_first_tip": first_tip.isoformat(), "scheduled_games": len(schedule[day]),
            "valid_raw_rows": len(own_tip_rows), "late_after_first_tip_rows": sum(r["capture"] >= first_tip for r in own_tip_rows),
            "pool": count_outcomes(pool), "pool_one_pick_per_player": count_outcomes(unique_pool),
            "exact_games_covered": len({r["game"] for r in pool}),
            "form_common_pool": count_outcomes(common), "form_common_games": len({r["game"] for r in common}),
            "arms": detail,
        })
    return {"slates": dags, "full_earliest_market": count_outcomes(all_markets),
            "full_earliest_market_one_pick_per_player": count_outcomes(all_unique_players),
            "arms": {k: summarize_selection(v, len(days) * SIZE) for k, v in selections.items()}}


def build(ledger, schedule, forms):
    fixtures = fixture_index(schedule)
    excluded = Counter()
    rows = numeric_rows(ledger, fixtures, excluded)
    # Preserve empty dates if all candidate rows for a represented slate fail validation.
    starts = [timestamp(raw.get("start")) for raw in ledger["records"]]
    days = sorted({t.astimezone(NY).date().isoformat() for t in starts if t}
                  & fixtures.keys())
    return {
        "schema": "NBA_FROZEN_TOP5_SENSITIVITY_V1", "research_only": True, "source_exclusions": dict(excluded),
        "primary_no_post_first_tip": mode_audit(rows, fixtures, forms, days, strict=True),
        "diagnostic_rolling_own_tip_not_slate_lock": mode_audit(rows, fixtures, forms, days, strict=False),
        "comparison": "Exact standard lines and original sides, earliest freeze per game/player/market, fixed score/ties, no outcomes used to select. Original probabilities are uncalibrated archived numbers, not the current live publication or confidence gate.",
        "form": "Same original sides. Signed last-five average distance from line divided by max(1,line), using pinned archived player/team publication strictly before quote. Results are not comparable beyond the explicitly matched universe.",
    }


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=Path("."))
    p.add_argument("--form-git-repo", type=Path, help="Full-history repo containing the pinned form blobs; root by default")
    args = p.parse_args(argv)
    root = args.form_git_repo or args.root
    forms, missing = [], []
    for ref in FORM_COMMITS:
        if not re.fullmatch(r"[0-9a-f]{40}", ref):
            raise ValueError("Pin commits by full lowercase SHA")
        try:
            at = timestamp(git(root, "show", "-s", "--format=%cI", ref).decode().strip())
            blob = git(root, "show", f"{ref}:docs/current_form.json")
        except subprocess.CalledProcessError:
            missing.append(ref)
            continue
        forms.append(form_index(json.loads(blob), at, ref, hashlib.sha256(blob).hexdigest()))
    paths = ("docs/lagged_matchup_all_market_ledger.json", "docs/nba_season_schedule_2026_27.json")
    source = [(args.root / f).read_bytes() for f in paths]
    result = build(*(json.loads(v) for v in source), forms)
    result["source_sha256"] = {f:hashlib.sha256(v).hexdigest() for f,v in zip(paths,source)}
    result["form_pins_missing"] = missing
    result["form_provenance"] = [{**{k:r[k] for k in ("commit", "sha256", "latest_game_date")},
                                  "available": r["available"].isoformat()} for r in forms]
    print(json.dumps(result, allow_nan=False, sort_keys=True))


if __name__ == "__main__":
    main()
