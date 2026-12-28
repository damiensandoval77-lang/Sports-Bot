"""Run after a price, forecast or grade update. Only writes separate model records."""

import csv
import hashlib
import json
import os
from collections import defaultdict, Counter
from .feeds import CACHE, DOCS, dt, UTC, read, save, stamp
from . import nba, nfl, policy, memory, shadow, nba_sparse_shadow, market_reference, quote_currentness, validation
from iphone_bot.nba_prospective_comparisons import valid_comparison, finite
from iphone_bot import nba_prospective_comparisons as comparison
from scripts.audit_nfl_prospective_calibration import observation, number
from scripts.nfl_csv_storage import open_csv
from scripts.recent_catch_rate_receipt import valid_point_only


def key(q):
    return (
        q["sport"],
        q.get("fixture", q["game"]),
        stamp(q["start"]),
        q["team"],
        q["pid"],
        q["stat"],
    )


def market(q):
    return q["sport"] + " " + q["stat"]


def identity(q):
    return hashlib.sha256(
        json.dumps([q["game"], *key(q)], default=str).encode()
    ).hexdigest()[:32]


def nba_offers(now, board=None):
    schedule = read(DOCS / "nba_schedule.json")["games"]
    games = {
        (g["game"], stamp(g["start"])): g
        for g in schedule
        if g["game_state"] == "pre" and now < stamp(g["start"])
    }
    for r in read(DOCS / "ai_projection_fallback.json")["predictions"]:
        g = games.get((r["game"], stamp(r["start"])))
        if (
            not g
            or r.get("line") is not None
            or r["stat"] not in nba.STATS
            or r.get("is_pregame_prediction") is not True
            or not finite(r.get("projection"))
            or r["team"] not in (g["home_abbreviation"], g["away_abbreviation"])
            or not stamp(r.get("captured_at"))
            or stamp(r["captured_at"]) > now
        ):
            continue
        yield (
            dict(
                sport="NBA",
                game=str(g["id"]),
                fixture=r["game"],
                team=r["team"],
                start=r["start"],
                pid=str(r["player_id"]),
                player=r["player"],
                stat=r["stat"],
                line=None,
                base=r["projection"],
                capture=r["captured_at"],
                source_forecast_reference=r.get("model_reference"),
                source_forecast_captured_at=r["captured_at"],
            ),
            g,
        )
    board = read(DOCS / "nba_odds_github_board.json") if board is None else board
    for r in board["quotes"]:
        if not valid_comparison(r, now):
            continue
        m = r["model_attachment"]
        g = games.get((m["forecast_game"], stamp(m["forecast_start"])))
        if not g or str(g["id"]) != str(r["canonical_game_id"]):
            continue
        yield (
            dict(
                sport="NBA",
                game=str(g["id"]),
                fixture=g["game"],
                team=m["team"],
                start=g["start"],
                pid=str(m["player_id"]),
                player=m["forecast_player"],
                stat=m["stat"],
                line=r["line"],
                base=m["projection"],
                capture=r["captured_at"],
                source_forecast_reference=m.get("model_reference"),
                source_forecast_captured_at=m.get("forecast_captured_at"),
                observed=r["observed_at"],
                research_only=True,
                provider_start=r["event_start"],
                provider_event_id=r.get("event_id"),
                provider_player_id=r.get("provider_player_id"),
                provider_player=r.get("player"),
                provider_opponent=r.get("provider_opponent"),
                bookmaker=r.get("bookmaker"),
                source=r.get("source"),
                is_standard=r.get("is_standard") is True and r.get("odds_type") == "standard" and r.get("is_promo") is not True,
                quote_id=str(r.get("provider_projection_id") or comparison.digest(r)),
                period="full_game" if r.get("duration", "Full") == "Full" else "unsupported",
            ),
            g,
        )


def review_frozen_probabilities(archive, finals, ids, now, departure_evidence=None):
    """Score the actual pretip distribution independently of challenger residuals.

    Never assign today's fit to an older line. Each game/player/stat supplies
    at most its first durable observation. Select before seeing any outcome.
    """
    records = comparison.validate_archive(archive)
    first = {}
    for r in records.values():
        if comparison.moment(r["frozen_at"])>now:
            raise ValueError("future research evidence")
        q=r["quote"]
        x=q["model_attachment"]
        k=(q["canonical_game_id"],x["player_id"],x["stat"])
        t=comparison.moment(r["frozen_at"])
        if k not in first or t < first[k][0]:
            first[k]=(t,r)
        elif t == first[k][0]:
            first[k]=(t,None)
    counts=Counter()
    groups=defaultdict(list)
    from . import hit_rate_learning
    hit_rate_rows=[]
    for _,r in first.values():
        if r is None:
            counts["ambiguous"]+=1
            continue
        q=r["quote"]
        x=q["model_attachment"]
        p=x.get("probability")
        if not p:
            counts["no_original_probability"]+=1
            continue
        if r["side"]=="PASS":
            counts["no_selected_side"]+=1
            continue
        # Per-publication hashes vary with generation time. Use the stable
        # residual family, retaining separate methods and predictor versions.
        family=p.get("conditioning",{}).get("parent_reference_id",p["reference_id"])
        k="|".join((x["stat"],p["method"],p["model_reference"],family))
        group=groups[k]
        result=comparison.resolve_final(r,finals,ids,now,departure_evidence)
        counts[result["status"]]+=1
        hit_rate_rows.append(hit_rate_learning.sample(
            "standard", r["comparison_id"], q["canonical_game_id"], x["forecast_start"],
            r["side"], q["line"], x, r["frozen_at"], result, now))
        if result["status"]!="GRADED_RESEARCH":
            continue
        group.append(dict(game=q["canonical_game_id"],start=x["forecast_start"],
                          p=result["selected_probability"],win=result["selected_won"]))
    return dict(research_only=True, applied_to_picks=False, archive_sha256=comparison.digest(archive),
                records=len(records), repeated_observations=len(records)-len(first),
                counts=dict(counts), groups={k:policy.calibration(v)[0] for k,v in sorted(groups.items())},
                hit_rate_learning=hit_rate_learning.analyze(hit_rate_rows, "standard", now))



def select_nfl_calibration(selected, key, evidence, kickoff):
    """Choose the first eligible frozen decision, independent of CSV row order.

    Selection uses only identity, pregame capture and attestations, never
    the final outcome. Conflicting same-time observations are withheld.
    """
    if (not evidence or evidence.get("evidence_cohort")!="event_attested/training_support_attested"):
        return
    capture=stamp(evidence.get("capture"))
    start=stamp(kickoff)
    if not capture or not start or capture>=start:
        raise ValueError("invalid attested NFL decision time")
    row=dict(evidence,start=kickoff)
    previous=selected.get(key)
    if previous is None or capture<previous[0]:
        selected[key]=(capture,row)
    elif capture==previous[0] and previous[1]!=row:
        selected[key]=(capture,None)

def nfl_calibration_cohorts(selected):
    groups=defaultdict(list)
    for _,row in sorted(selected.values(),key=lambda item:item[0]):
        if row is not None:
            groups["NFL "+row["market"]+"|"+row["model"]].append(row)
    return groups

def labels(games, groups, now, examples=None, final_market_state=None):
    """Exclude unverifiable finals, duplicate identities and DNPs from residual learning."""
    final = {}
    residuals = {}
    cohorts = defaultdict(list)
    actuals = {}
    inactive = set()
    nfl_calibration = {}
    for r in read(DOCS / "ai_forecast_actual_ledger.json")["records"]:
        capture, start = stamp(r["captured_at"]), stamp(r["start"])
        if not (
            capture
            and start
            and capture < start < now
            and r.get("final_source")
            and r["stat"] in nba.STATS
        ):
            continue
        k = ("NBA", r["game"], start, r["team"], str(r["player_id"]), r["stat"])
        if k in final:
            raise ValueError("duplicate NBA final")
        if r["status"] in ("EXCLUDED_VERIFIED_DNP", "EXCLUDED_VERIFIED_NONPARTICIPANT"):
            final[k] = "excluded"
        elif (
            r["status"] == "GRADED"
            and finite(r.get("actual"))
            and finite(r.get("projection"))
            and r.get("minutes")
            and r["minutes"] > 0
        ):
            final[k] = r["actual"]
            residuals[k] = r["actual"] - r["projection"]
    with open_csv(nfl.NFLDIR / "pp_graded_2026.csv") as f:
        for r in csv.DictReader(f):
            g = games.get(r["game_id"])
            if (
                not g
                or not stamp(g.get("kickoff_utc"))
                or stamp(g["kickoff_utc"]) >= now
            ):
                continue
            k = (
                "NFL",
                r["game_id"],
                stamp(g["kickoff_utc"]),
                r["team"],
                r["player_id"],
                r["target"],
            )
            # Respect existing independently verified void scopes, never infer a zero.
            if (
                r["odds_type"] == "standard"
                and g.get("status") == "final"
                and {r["team"], r["opponent"]} == {g["home"], g["away"]}
                and stamp(r["captured_at"])
                and stamp(r["captured_at"]) < k[2]
                and r.get("grade_status")
                in ("void_verified_inactive", "void_verified_no_offensive_snap")
                and r.get("result") == "Void"
                and not r["actual"]
                and not r["won"]
            ):
                final[k] = "excluded"
                inactive.add(k[:-1])
                continue
            x, reason = observation(r, games)
            if reason:
                # Point-only models have no probability. Accept verified actuals only
                # on the exact standard schedule, identity and original evidence.
                if (
                    reason != "point_only_no_candidate_probability"
                    or number(r["actual"]) is None
                ):
                    continue
                e = json.loads(r["matchup_evidence"])
                if (
                    not valid_point_only(r, e)
                    or any(
                        e.get(a) != r[a]
                        for a in ("game_id", "player_id", "team", "opponent", "target")
                    )
                    or {r["team"], r["opponent"]} != {g["home"], g["away"]}
                    or stamp(e.get("provider_start_time")) != k[2]
                    or not stamp(r["captured_at"])
                    or not stamp(r["captured_at"]) < k[2]
                    or number(e.get("original_line")) != number(r["line"])
                ):
                    continue
                actual, line = number(r["actual"]), number(r["line"])
                result = "Push" if actual == line else "More" if actual > line else "Less"
                if (r.get("result") != result or
                        (r.get("won") not in ("", None) if result == "Push" else
                         number(r.get("won")) != int(r.get("pick") == result))):
                    continue
            elif not x["evidence_cohort"].startswith("event_attested/"):
                continue
            # Grade de-duplication and calibration eligibility are independent.
            # A point-only/legacy row must not hide an eligible frozen decision.
            select_nfl_calibration(nfl_calibration,k,x,g["kickoff_utc"])
            if k in final:
                if final[k] != number(r["actual"]):
                    raise ValueError("conflicting NFL final")
                continue
            final[k] = number(r["actual"])
            if number(r["proj"]) is not None:
                residuals[k] = final[k] - number(r["proj"])
    for cohort, rows in nfl_calibration_cohorts(nfl_calibration).items():
        cohorts[cohort].extend(rows)
    for (team, pid), rows in groups.items():
        for p in rows:
            for stat, field in nfl.EXTRA.items():
                if field not in p:
                    continue
                if field in ("fg_made", "kicking") and (
                    p["pos"] != "K" or p["fg_att"] + p["pat_att"] <= 0
                ):
                    continue
                actuals["NFL", p["game"], stamp(p["kick"]), team, pid, stat] = p[field]
    for row in inactive:
        for stat in ("Longest Rush", "Longest Reception", "Longest Completion"):
            if (*row, stat) not in actuals:
                final[*row, stat] = "excluded"
    final.update(actuals)
    from .nfl_final_markets import final_actuals, final_no_play
    for k, value in final_actuals(final_market_state or {}, games, now).items():
        if k in final and final[k] != value:
            raise ValueError("Verified NFL extended final conflicts with existing outcome")
        final[k] = value
    from .nfl_passing_finals import final_actuals as passing_actuals
    for k, value in passing_actuals(final_market_state or {}, games, now).items():
        if k in final and final[k] != value:
            raise ValueError("Reconciled NFL passing final conflicts with existing outcome")
        final[k] = value
    for k in final_no_play(final_market_state or {}, games, now):
        final.setdefault(k, "excluded")
    from .nfl_reviewed_research_exclusions import reviewed_exclusions
    for k in reviewed_exclusions(games, now):
        final.setdefault(k, "excluded")
    prior = defaultdict(list)
    personal = defaultdict(list)
    for k in sorted(residuals, key=lambda k: k[2]):
        m = k[0] + " " + k[-1]
        if examples is not None:
            examples[m].append(dict(game=(k[1], k[2]), start=k[2].isoformat(),
                                    base=round(final[k] - residuals[k], 5), error=residuals[k]))
        prior[m].append(residuals[k])
        personal[m, k[3], k[4]].append(residuals[k])
    return final, prior, personal, cohorts


def settle(store, final, cohorts, now):
    scored = defaultdict(list)
    lines = defaultdict(list)
    counts = Counter()
    for uid, item in store.items():
        first = item["first"]
        k = key(first)
        if identity(first) != uid:
            raise ValueError("invalid saved identity")
        for r in [first] + item["quotes"]:
            if (
                identity(r) != uid
                or not stamp(r["capture"])
                <= stamp(r["saved"])
                < min(stamp(r["start"]), stamp(r.get("provider_start", r["start"])))
                or stamp(r["saved"]) > now
                or set(r["models"]) != set(policy.CANDIDATES)
            ):
                raise ValueError("invalid pregame freeze")
        if k[2] > now:
            counts["upcoming"] += 1
            continue
        if k not in final:
            counts["unresolved"] += 1
            if now - k[2] > dt.timedelta(hours=12):
                counts["overdue"] += 1
            continue
        if final[k] == "excluded":
            counts["excluded"] += 1
            continue
        counts["settled"] += 1
        m = market(first)
        scored[m].append(dict(first, actual=final[k]))
        if item["quotes"]:
            # One prospective decision per player/market, even after line movement.
            q = item["quotes"][0]
            lines[m].append(dict(q, actual=final[k]))
            if q["p"] is not None and q["cohort"].startswith("v1|"):
                cohorts[q["cohort"]].append(
                    dict(q, win=int(q["side"] * (final[k] - q["line"]) > 0))
                )
    return scored, lines, counts


def record(store, r):
    entry = store.setdefault(identity(r), dict(first=r, quotes=[]))
    if r["line"] is None:
        return None
    hist = entry["quotes"]
    if not hist or stamp(r["capture"]) > stamp(hist[-1]["capture"]):
        hist.append(r)
    elif (
        stamp(r["capture"]) < stamp(hist[-1]["capture"])
        or hist[-1]["line"] != r["line"]
    ):
        raise ValueError("regressing or conflicting quote")
    return dict(
        open=hist[0]["line"],
        latest=hist[-1]["line"],
        delta=round(hist[-1]["line"] - hist[0]["line"], 4),
        snapshots=len(hist),
        first_at=hist[0]["capture"],
        last_at=hist[-1]["capture"],
    )


def approved_calibrators(prospective, functions):
    groups = prospective.get("cohorts", {})
    return {cohort: apply for cohort, apply in functions.items()
            if callable(apply) and groups.get(cohort, {}).get("validated") is True
            and groups.get(cohort, {}).get("status") == "passed"}


def calibration_reports(diagnostics, prospective, functions):
    """Only an active, completed prospective trial can authorize a mapping.

    Earlier rolling tests remain available as diagnostics. They cannot supply a
    calibrated probability to the current cards or the Slip builder.
    """
    reports = {}
    functions = approved_calibrators(prospective, functions)
    for cohort, trial in prospective.get("cohorts", {}).items():
        if trial.get("active") is not True:
            continue
        row = dict(trial)
        row["validated"] = (trial.get("validated") is True
                            and callable(functions.get(cohort)))
        if trial.get("validated") is True and not row["validated"]:
            row["reason"] = "validated mapping unavailable"
        if cohort in diagnostics:
            row["retrospective"] = diagnostics[cohort]
        reports[cohort] = row
    return reports


def build(now, state, store, enabled=True, slip_context=None, market_quotes=None,
          validation_context=None):
    games = {g["game_id"]: g for g in read(nfl.NFLDIR / "schedule_2026.json")["games"]}
    nh = nfl.history(state, games, now)
    groups, names, defense = nh or ({}, {}, {})
    examples = defaultdict(list)
    final, prior, personal, cohorts = labels(games, groups, now, examples, state)
    if slip_context is not None:
        slip_context["finals"] = final
    scored, lines, counts = settle(store, final, cohorts, now)
    review = review_frozen_probabilities(
        read(DOCS.parent / comparison.ARCHIVE),
        read(DOCS / "verified_final_player_cache.json")["rows"],
        read(DOCS / "official_nba_game_ids.json")["games"], now,
        read(DOCS / "verified_nba_roster_departures.json", {}))
    rules = {}
    diagnostics = {}
    for c, obs in cohorts.items():
        diagnostics[c], _ = policy.calibration(obs)
        diagnostics[c]["shadow_challenger"] = shadow.calibration_challenger(obs, diagnostics[c])
    validation_context = {} if validation_context is None else validation_context
    trial_state, trial_report, functions = validation.advance(
        cohorts, [], final, now, state=validation_context.get("state"))
    functions = approved_calibrators(trial_report, functions)
    context = nba.build_context(now, state)
    board = read(DOCS / "nba_odds_github_board.json")
    observation_receipt = quote_currentness.snapshot(board, now)
    current_quotes = quote_currentness.index(observation_receipt, now)

    def stream():
        if context:
            for q, g in nba_offers(now, board):
                r = dict(
                    team=q["team"],
                    player_id=q["pid"],
                    stat=q["stat"],
                    start=q["start"],
                    projection=q["base"],
                )
                yield q, nba.make(r, g, context)
        if nh:
            for q in nfl.offers(games, now, groups, names):
                yield q, nfl.project(q, groups, defense, state, now)

    forecasts = {}
    conflicted = set()
    coverage = defaultdict(Counter)
    for q, result in stream():
        m = market(q)
        coverage[m]["inputs"] += 1
        if key(q) in final:
            raise ValueError("final leaked into pregame source")
        if not result:
            coverage[m]["unavailable_inputs"] += 1
            continue
        uid = identity(q)
        if uid in conflicted:
            continue
        if uid in forecasts:
            old = forecasts[uid][0]
            if (old["line"] is None) != (q["line"] is None):
                coverage[m]["matched_line_and_forecast"] += 1
            if old["line"] is not None and q["line"] is None:
                continue
            if (old["line"] is None) == (q["line"] is None):
                if stamp(old["capture"]) > stamp(q["capture"]):
                    continue
                if stamp(old["capture"]) == stamp(q["capture"]) and (
                    old["line"],
                    old.get("base"),
                ) != (q["line"], q.get("base")):
                    conflicted.add(uid)
                    forecasts.pop(uid)
                    coverage[m]["conflicts"] += 1
                    continue
        forecasts[uid] = (q, result)
    nba.allocate(forecasts)
    for m in sorted(set(scored) | set(coverage) | set(prior)):
        # Markets with no upstream forecast have their own historical-mean reference.
        if not prior[m] and scored[m]:
            for r in sorted(scored[m], key=lambda r: stamp(r["start"])):
                error = r["actual"] - r["models"]["A"]
                prior[m].append(error)
                personal[m, r["team"], r["pid"]].append(error)
        rules[m] = dict(
            policy.select(scored[m], enabled),
            memory=memory.fit(examples[m], scored[m]),
            comparison=policy.compare(lines[m]),
            disagreement_review=shadow.disagreement_review(lines[m]),
            errors=len(prior[m]),
            bias=round(nba.avg(prior[m][-600:]), 4) if prior[m] else None,
            breakdown=policy.breakdown(scored[m]),
        )
    cards = []
    for q, (values, ctx) in forecasts.values():
        m = market(q)
        prev = store.get(identity(q), {}).get("quotes", [])
        if prev and q["line"] is not None:
            last = prev[-1]
            if stamp(q["capture"]) < stamp(last["capture"]) or (
                stamp(q["capture"]) == stamp(last["capture"])
                and last["line"] != q["line"]
            ):
                coverage[m]["conflicts"] += 1
                continue
        rule = rules[m]
        chosen = rule["selected"]
        history = prior[m]
        models, shift, scale = policy.learn(
            values, rule["weights"], history, personal[m, q["team"], q["pid"]]
        )
        correction = memory.apply(rule["memory"], q["sport"], q["stat"], ctx,
                                  models, rule["weights"][0], scale)
        if chosen != "A":
            history = [
                r["actual"] - r["models"][chosen]
                for r in sorted(scored[m], key=lambda r: stamp(r["start"]))
                if chosen != "E" or r.get("revision") == memory.VERSION
            ]
        if not history and scored[m]:
            history = [r["actual"] - r["models"]["A"] for r in scored[m]]
        source = (
            chosen == "A"
            and q.get("raw") is not None
            and q["direction"] * (models["A"] - q["line"]) > 0
        )
        cohort = m + "|" + q["source_model"] if source else "v1|" + m + "|" + chosen
        if chosen == "E":
            cohort += "|" + memory.VERSION
        probability_revision = "grid_0p02_v1" if q["sport"] == "NFL" and q["stat"] == "FPTS" and not source else None
        if probability_revision:
            cohort += "|" + probability_revision
        verdict = policy.assess(
            q, now, ctx, models, chosen, history, scale, functions.get(cohort), current_quotes
        )
        if prev and q["line"] is not None:
            movement = (q["line"] - prev[0]["line"]) * verdict["side"]
            if movement > 0 and movement >= 0.5 * scale:
                verdict["reasons"].append("line moved against projection")
        if (
            q["line"] is not None
            and q["sport"] == "NBA"
            and ctx["script_low"] < q["line"] < ctx["script_high"]
        ):
            verdict["reasons"].append("game script changes lean")
        item = {
            k: v
            for k, v in q.items()
            if k not in ("raw", "direction", "uncertain", "last", "base",
                         "source_forecast_reference", "source_forecast_captured_at")
        }
        item.update(
            revision=memory.VERSION,
            saved=now.isoformat(),
            models=models,
            chosen=chosen,
            shift=shift,
            memory=correction,
            cohort=cohort,
            **verdict,
        )
        # Bind the probability to this selected model, side and exact threshold.
        # A different model's probability is not a substitute for this evidence.
        item.update(probability_model=chosen, probability_side=verdict["side"],
                    probability_line=q["line"], probability_cohort=cohort,
                    probability_revision=probability_revision)
        item["line_currentness"] = quote_currentness.observation(item, now, current_quotes)
        item["market_reference"] = market_reference.match(item, market_quotes or {}, now, current_quotes)
        # Snapshot context with the first forecast and each genuine provider observation.
        frozen = dict(item, context=ctx)
        movement = record(store, frozen)
        card=dict(item, context=ctx, movement=movement)
        if q["sport"]=="NBA":
            card.update(source_forecast_reference=q.get("source_forecast_reference"),
                        source_forecast_captured_at=q.get("source_forecast_captured_at"))
        cards.append(card)
        coverage[m]["forecasts"] += 1
        if q["line"] is not None:
            coverage[m]["lines"] += 1
            if item["calibrated"] is not None:
                coverage[m]["calibrated"] += 1
            if item["reasons"]:
                coverage[m]["passes"] += 1
    trial_state, validation_report, _ = validation.advance(
        cohorts, cards, final, now, state=trial_state, refresh_active=True)
    validation_context["state"] = trial_state
    cal = calibration_reports(diagnostics, validation_report, functions)
    counts["upcoming"] = sum(stamp(r["first"]["start"]) > now for r in store.values())
    return dict(
        schema="DAMES_LEARNING_V1",
        revision=memory.VERSION,
        generated=now.isoformat(),
        quote_currentness=observation_receipt,
        sources={
            k: state.get(k, {}).get("observed")
            for k in ("hoops", "football", "stadiums")
        },
        issues=state.get("errors", [])
        + ([] if context else ["NBA feed expired"])
        + ([] if nh else ["NFL feed expired"]),
        minutes=context[3] if context else None,
        held=[
            dict(
                sport=r["first"]["sport"],
                game=r["first"]["game"],
                start=r["first"]["start"],
                pid=r["first"]["pid"],
                team=r["first"]["team"],
                stat=r["first"]["stat"],
            )
            for r in store.values()
            if stamp(r["first"]["start"]) <= now and key(r["first"]) not in final
        ],
        coverage=coverage,
        markets=rules,
        calibration=cal,
        prediction_validation=validation_report,
        retrospective_calibration=diagnostics,
        nba_frozen_probability_review=review,
        nba_sparse_history_shadow=nba_sparse_shadow.evaluate(state.get('hoops',{}).get('data',{}),now) if context else None,
        counts=counts,
        cards=cards,
    )


def restore(now, folder):
    store = {}
    if not folder.is_dir():
        return store
    for path in sorted(folder.glob("*.json")):
        if dt.date.fromisoformat(path.stem) < nba.local(now) - dt.timedelta(days=90):
            continue
        part = read(path)
        if store.keys() & part.keys():
            raise ValueError("duplicate freeze")
        store.update(part)
    return store


def persist(store, folder):
    parts = defaultdict(dict)
    for uid, item in store.items():
        parts[str(nba.local(stamp(item["first"]["start"])))][uid] = item
    for day, data in parts.items():
        save(folder / (day + ".json"), data)


def restore_validation(path):
    """Allow the first run; never discard an unreadable existing trial ledger."""
    return read(path) if path.exists() else None


def comparison_reports(now, result, *, slip_ledger, market_ledger, finals,
                       market_quotes, payout_quotes, enabled=True):
    """Keep baseline research and current selected-method slips in one snapshot.

    Both slip evaluations start from the same saved ledger. The preliminary
    report supplies the market experiment's existing baseline paper allocator;
    only the final evaluation is persisted, so the preliminary pass cannot
    freeze a second set of new paper slips or replace original probabilities.
    """
    from . import slip_learning, market_learning, method_selection
    baseline_result = {key: value for key, value in result.items() if key != "method_selection"}
    _, baseline_slip = slip_learning.build(
        now, baseline_result, ledger=slip_ledger, finals=finals, payout_quotes=payout_quotes)
    market_state, market_report = market_learning.build(
        now, result, ledger=market_ledger, finals=finals,
        market_quotes=market_quotes, slip_report=baseline_slip)
    selection_state, selection_report = method_selection.build(
        now, result, market_state, finals=finals, market_quotes=market_quotes, enabled=enabled)
    market_state["method_selection"] = selection_state
    market_report["method_selection"] = selection_report
    market_report["research_only_scope"] = "experiments_diagnostics_and_paper_portfolio"
    market_report["safeguards"].pop("automatic_promotion", None)
    market_report["safeguards"].update(
        research_results_cannot_promote=True, controlled_method_selection_enabled=enabled,
        current_promoted_decisions=selection_report["summary"]["promoted_decisions"])
    market_report["portfolio"]["probability_scope"] = "calibrated_model_baseline"
    for sport in market_report["sports"].values():
        sport["portfolio"]["probability_scope"] = "calibrated_model_baseline"
    result["method_selection"] = selection_report
    slip_state, slip_report = slip_learning.build(
        now, result, ledger=slip_ledger, finals=finals, payout_quotes=payout_quotes)
    return slip_state, slip_report, market_state, market_report


if __name__ == "__main__":
    from . import evidence_audit, nba_model_persistence
    now = dt.datetime.now(UTC)
    state = read(CACHE / "feeds.json")
    store = restore(now, CACHE / "frozen_v2")
    slip_context = {}
    validation_context = {"state": restore_validation(CACHE / "calibration_trials.json")}
    saved_market_quotes = read(CACHE / "market_quotes.json", default={})
    enabled = os.getenv("BASELINE_ONLY") != "true"
    result = build(
        now, state, store, enabled, slip_context=slip_context,
        market_quotes=saved_market_quotes, validation_context=validation_context
    )
    result["evidence_audit"] = evidence_audit.from_repository(
        now, store, slip_context["finals"], report_counts=result["counts"],
        coverage=result["coverage"], validation_report=result["prediction_validation"],
        final_market_state=state
    )
    slip_state, slip_report, market_state, market_report = comparison_reports(
        now, result, slip_ledger=read(CACHE / "slips.json") if (CACHE / "slips.json").exists() else None,
        market_ledger=read(CACHE / "market_learning.json", default={}),
        finals=slip_context["finals"], market_quotes=saved_market_quotes,
        payout_quotes=read(CACHE / "payout_quotes.json", default=[]), enabled=enabled
    )
    collection = read(DOCS / "market_quote_collection.json", default={})
    if collection.get("schema") == "DAMES_MARKET_QUOTE_COLLECTION_V1":
        market_report["source"]["collection"] = collection
    else:
        market_report["source"]["collection"] = dict(
            schema="DAMES_MARKET_QUOTE_COLLECTION_V1", status="awaiting_collector_receipt",
            NBA=dict(status="awaiting_collection", coverage="limited_points_pilot",
                     reason="Points research collection is configured; no collection receipt has been saved yet"),
            NFL=dict(status="awaiting_collection", coverage="limited_receiving_yards_pilot",
                     reason="Receiving Yards research collection is configured; no collection receipt has been saved yet"))
    persist(store, CACHE / "frozen_v2")
    save(CACHE / "calibration_trials.json", validation_context["state"])
    save(CACHE / "slips.json", slip_state)
    save(DOCS / "slip_value.json", slip_report)
    save(CACHE / "market_learning.json", market_state)
    save(DOCS / "market_intelligence.json", market_report)
    save(DOCS / "model_learning.json", result)
    save(DOCS / "nba_model_persistence.json",
         nba_model_persistence.report(store,slip_context["finals"],now,key))
    print(result["issues"], result["counts"], len(result["cards"]), result["minutes"])
