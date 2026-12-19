"""Read saved evidence into an Orca work queue; never launch or promote anything.

Configured roles are job descriptions, not running LLM processes. Runtime counts
are withheld unless a fresh, complete, repository-scoped backend observation is
provided. Research waits remain waits rather than repeated repair jobs.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path

SCHEMA = "DAMES_ORCA_FLEET_STATUS_V1"
RUNTIME_SCHEMA = "DAMES_ORCA_RUNTIME_RECEIPT_V1"
REPOSITORY = "damiensandoval77-lang/Sports-Bot"
MAX_ACTIVE_WORKERS = 4
SOURCES = {
    "learning": ("docs/model_learning.json", "generated", 90, "DAMES_LEARNING_V1"),
    "markets": ("docs/market_intelligence.json", "generated", 90, "DAMES_MARKET_INTELLIGENCE_V1"),
    "collection": ("docs/market_quote_collection.json", "generated_at", 90, "DAMES_MARKET_QUOTE_COLLECTION_V1"),
    "games": ("docs/game_predictions.json", "generated_at", 90, "DAMES_GAME_PREDICTIONS_V1"),
}
WAIT_ACTIONS = {
    "collect_training", "collect_future_decisions", "collect_probability_support",
    "await_current_cards", "await_selected_finals", "wait_final_grace", "await_active_family",
}
RUNNING = {"running", "working", "busy", "in_progress"}
WORKER_STATES = RUNNING | {"idle", "completed", "stopped", "failed", "paused", "waiting", "queued"}


def _object(value):
    return value if isinstance(value, dict) else {}


def _count(value):
    return value if type(value) is int and value >= 0 else None


def _stamp(value):
    if not isinstance(value, str):
        raise ValueError("Missing timestamp")
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("Timestamp must include timezone")
    return result.astimezone(timezone.utc)


def _load(path, field, minutes, schema, now):
    meta = {"path": str(path), "usable": False, "status": "missing"}
    failure = "source_unreadable"
    try:
        raw = path.read_bytes()
        failure = "malformed_json"
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise ValueError("Expected an object")
        meta["sha256"] = sha256(raw).hexdigest()
        failure = "unexpected_schema"
        if schema is not None and value.get("schema") != schema:
            raise ValueError("Unexpected schema")
        failure = "missing_report_contract"
        contracts = {
            "DAMES_LEARNING_V1": (("counts",), ("prediction_validation", "cohorts"),
                                  ("prediction_validation", "summary"), ("evidence_audit",), ("method_selection",)),
            "DAMES_MARKET_INTELLIGENCE_V1": (("sports",), ("method_selection",)),
            "DAMES_MARKET_QUOTE_COLLECTION_V1": (("NBA",), ("NFL",)),
            "DAMES_GAME_PREDICTIONS_V1": (("evidence", "counts"), ("evidence", "validation", "cohorts")),
        }
        for keys in contracts.get(schema, ()):
            current = value
            for key in keys:
                current = current.get(key) if isinstance(current, dict) else None
            if not isinstance(current, dict):
                raise ValueError("Required report object is absent")
        failure = "invalid_or_naive_timestamp"
        observed = _stamp(value.get(field))
        age = (now - observed).total_seconds() / 60
        meta.update(observed_at=observed.isoformat(), age_minutes=round(age, 2))
        meta["status"] = "future" if age < -5 else "stale" if age > minutes else "current"
        meta["usable"] = meta["status"] == "current"
        meta["reason"] = {"future": "timestamp_ahead_of_clock_tolerance", "stale": "source_exceeded_freshness_window", "current": None}[meta["status"]]
        return value, meta
    except FileNotFoundError:
        meta["reason"] = "file_missing"
        return {}, meta
    except (OSError, ValueError, TypeError, OverflowError):
        meta["status"] = "invalid"
        meta["reason"] = failure
        return {}, meta


def runtime_status(receipt, now, max_active, expected_workspace=None):
    """Consume the CLI's live RPC receipt, never a role manifest.

    This is operational evidence from the collector, not a cryptographic proof.
    A stale receipt cannot certify current workers.
    """
    out = {"status": "unknown", "workers_running": None, "workers_observed": None,
           "worker_slots_occupied": None, "global_worker_slots_occupied": None,
           "workers_scope": "fleet_run", "capacity_scope": "all_local_orca_runs",
           "observation_at": None, "reason": "No verified live backend observation",
           "concurrency_limit": max_active, "concurrency_exceeded": None}
    if not isinstance(receipt, dict):
        return out
    try:
        observed = _stamp(receipt.get("observed_at"))
        age = (now - observed).total_seconds()
        out["observation_at"] = observed.isoformat()
        if not -300 <= age <= 300:
            out["reason"] = "Runtime observation is stale or future-dated"
            return out
        if (receipt.get("schema") != RUNTIME_SCHEMA or receipt.get("source") != "orca_rpc"
                or receipt.get("repository") != REPOSITORY
                or not isinstance(receipt.get("workspace_id"), str) or not receipt["workspace_id"]
                or (expected_workspace and receipt["workspace_id"] != expected_workspace)):
            raise ValueError("Runtime receipt identity is not verified")
        if receipt.get("connected") is False:
            out.update(status="disconnected", reason="Backend connection failed at the recorded observation")
            return out
        if (receipt.get("connected") is not True or receipt.get("backend_verified") is not True
                or receipt.get("worker_list_complete") is not True):
            raise ValueError("Backend and complete worker list were not verified")
        workers = receipt.get("workers")
        if not isinstance(workers, list):
            raise ValueError("Missing complete worker list")
        ids = []
        for worker in workers:
            if (not isinstance(worker, dict) or not isinstance(worker.get("id"), str)
                    or not worker["id"] or worker.get("status") not in WORKER_STATES):
                raise ValueError("Invalid worker observation")
            ids.append(worker["id"])
        if len(set(ids)) != len(ids):
            raise ValueError("Duplicate workers in observation")
        running = sum(worker["status"] in RUNNING for worker in workers)
        slot_evidence = all(type(worker.get("consumes_slot")) is bool for worker in workers)
        occupied = sum(worker["consumes_slot"] for worker in workers) if slot_evidence else None
        global_occupied = None
        if receipt.get("global_worker_list_complete") is True:
            global_occupied = _count(receipt.get("global_worker_slots_occupied"))
            if global_occupied is None or (occupied is not None and global_occupied < occupied):
                raise ValueError("Global worker occupancy is inconsistent")
        exceeded = global_occupied > max_active if global_occupied is not None else True if occupied is not None and occupied > max_active else None
        out.update(status="connected", workers_running=running, workers_observed=len(workers),
                   worker_slots_occupied=occupied, global_worker_slots_occupied=global_occupied,
                   workspace_id=receipt["workspace_id"], concurrency_exceeded=exceeded,
                   reason="Fresh complete backend worker observation" + ("; global slot occupancy unverified" if global_occupied is None else ""))
    except (ValueError, TypeError, OverflowError):
        out["reason"] = "Runtime receipt failed identity, completeness or timestamp checks"
    return out


def _cohort_market(cohort):
    parts = cohort.split("|")
    label = parts[1] if parts[0] == "v1" and len(parts) > 1 else parts[0]
    sport, _, market = label.partition(" ")
    return (sport if sport in ("NBA", "NFL") else None), market or None


def build_status(root, manifest, now=None, runtime_receipt=None, intelligence_path=None):
    """Build a bounded, deterministic queue from existing reports without writes."""
    root = Path(root)
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("now must include timezone")
    now = now.astimezone(timezone.utc)
    roles = manifest.get("roles")
    if not isinstance(roles, list) or any(not isinstance(r, dict) for r in roles):
        raise ValueError("Manifest requires a roles list")
    ids = [r.get("id") for r in roles]
    if any(not isinstance(i, str) or not i for i in ids) or len(ids) != len(set(ids)):
        raise ValueError("Role IDs must be nonempty and unique")
    if len(roles) != 200:
        raise ValueError("This fleet contract requires exactly 200 configured logical roles")
    cap = _object(manifest.get("execution")).get("max_active_workers")
    if type(cap) is not int or not 1 <= cap <= MAX_ACTIVE_WORKERS:
        raise ValueError("Invalid active-worker limit")
    runtime = runtime_status(runtime_receipt, now, cap, _object(manifest.get("orca")).get("workspace_id"))
    data, evidence, tasks = {}, {}, {}

    def add(key, priority, state, title, action, department, source, *, sport=None, market=None, details=None):
        task_id = "fleet-" + sha256(key.encode()).hexdigest()[:20]
        candidates = [r["id"] for r in roles if r.get("department") == department
                      and (not sport or r.get("sport") in (None, "ALL", sport))
                      and (not market or r.get("market") in (None, "ALL", market))]
        tasks[task_id] = dict(id=task_id, key=key, priority=priority, state=state, title=title,
                             action=action, department=department, sport=sport, market=market,
                             eligible_role_ids=candidates, evidence_sources=[source],
                             details=details or {}, automatic_dispatch=False,
                             production_promotion_authorized=False)

    for name, (relative, field, minutes, schema) in SOURCES.items():
        data[name], evidence[name] = _load(root / relative, field, minutes, schema, now)
        evidence[name]["path"] = relative
        if not evidence[name]["usable"]:
            add("source:" + name, "P0", "ready", "Restore current " + name + " evidence",
                "Inspect the existing publisher and saved inputs; verify a current report before assessing its models.",
                "Production Automation", relative, details={"source_status": evidence[name]["status"], "reason": evidence[name].get("reason")})
            data[name] = {}

    learning = data["learning"]
    validation = _object(learning.get("prediction_validation"))
    audit = _object(learning.get("evidence_audit"))
    if learning and (audit.get("status") != "reconciled" or audit.get("alerts")):
        add("props:evidence_reconciliation", "P0", "ready", "Reconcile prediction evidence",
            "Run the strict evidence audit and repair the named source or settlement discrepancy; preserve original decisions.",
            "Independent Validation", SOURCES["learning"][0], details={"status": audit.get("status"), "alerts": audit.get("alerts", [])})
    for cohort, row in sorted(_object(validation.get("cohorts")).items()):
        row = _object(row)
        if row.get("active") is not True:
            continue
        life = _object(row.get("lifecycle"))
        next_action = life.get("next_action", "inspect_missing_lifecycle")
        if not isinstance(next_action, str):
            next_action = "inspect_invalid_lifecycle"
        if next_action == "monitor_validated_mapping":
            continue
        sport, market = _cohort_market(cohort)
        waiting = next_action in WAIT_ACTIONS
        action = life.get("next_action_detail")
        if not isinstance(action, str) or not action:
            action = "Inspect the trial lifecycle and original evidence; retain all release gates."
        add("calibration:" + cohort, "P2" if waiting else "P1",
            "waiting_for_evidence" if waiting else "ready", "Calibration: " + cohort,
            action,
            "Independent Validation", SOURCES["learning"][0], sport=sport, market=market,
            details={"next_action": next_action, "status": row.get("status"),
                     "requirements": row.get("requirements", {}), "blocking_games": life.get("blocking_games", [])})

    markets = data["markets"]
    collection = data["collection"]
    for sport in ("NBA", "NFL"):
        sport_report = _object(_object(markets.get("sports")).get(sport))
        if not sport_report:
            continue
        coverage = _object(sport_report.get("coverage"))
        pilot = _object(collection.get(sport))
        market = pilot.get("pilot_market") or ("PTS" if sport == "NBA" else "REC_YDS")
        if not isinstance(market, str):
            market = "PTS" if sport == "NBA" else "REC_YDS"
        frozen, settled = _count(coverage.get("paired_frozen")), _count(coverage.get("paired_settled"))
        if frozen == 0:
            # A zero-pair history is useful evidence, not proof that the
            # latest collection should already have run.
            not_due = pilot.get("status") == "skipped" and pilot.get("reason") == "reference_not_due"
            add("market_capture:" + sport, "P2" if not_due else "P1",
                "waiting_for_evidence" if not_due else "ready", sport + " sportsbook pilot capture review",
                "Wait for the next eligible pregame collection; do not request paid prices." if not_due else
                "Check the recorded collector outcome, schedule and exact identities. Reuse saved receipts; do not independently request paid prices.",
                "Data Quality", SOURCES["collection"][0], sport=sport, market=market,
                details={"coverage": coverage, "collection_status": pilot.get("status"),
                         "collection_reason": pilot.get("reason"), "collection_checked_at": pilot.get("checked_at")})
        elif frozen is not None and settled is not None and settled < frozen:
            add("market_finals:" + sport, "P2", "waiting_for_evidence", sport + " paired sportsbook finals",
                "Let verified finals settle original paired decisions; investigate only overdue or conflicting finals.",
                "Independent Validation", SOURCES["markets"][0], sport=sport, market=market,
                details={"paired_frozen": frozen, "paired_settled": settled})

    methods = _object(learning.get("method_selection"))
    market_methods = _object(markets.get("method_selection"))
    if learning and markets and (not methods or methods != market_methods
                                or learning.get("generated") != markets.get("generated")
                                or methods.get("generated") != learning.get("generated")):
        add("methods:publication_consistency", "P0", "ready", "Reconcile method-policy publication",
            "Verify the model and market reports share one current atomic policy receipt; retain the incumbent or PASS.",
            "Independent Validation", SOURCES["learning"][0])

    games = data["games"]
    game_evidence = _object(games.get("evidence"))
    game_counts = _object(game_evidence.get("counts"))
    if (_count(game_counts.get("overdue")) or 0) > 0 or games.get("errors"):
        add("games:finals_or_inputs", "P1", "ready", "Repair game-forecast evidence gaps",
            "Use the bounded game collector and exact-fixture finals. Keep missing or contradictory outcomes pending.",
            "Data Quality", SOURCES["games"][0], details={"counts": game_counts, "errors": games.get("errors", [])})
    game_validation = _object(game_evidence.get("validation"))
    for cohort, row in sorted(_object(game_validation.get("cohorts")).items()):
        row = _object(row)
        if row.get("active") is not True or row.get("validated") is True:
            continue
        state = row.get("status")
        if not isinstance(state, str):
            state = "inspect_invalid_trial"
        waiting = state in {"collecting_training", "collecting_future", "collecting_future_games", "awaiting_finals", "awaiting_selected_finals", "awaiting_final_grace"}
        add("game_validation:" + cohort, "P2" if waiting else "P1",
            "waiting_for_evidence" if waiting else "ready", "Game study: " + cohort,
            row.get("reason") or "Inspect the fixed future study; never reuse failed outcomes or weaken its gate.",
            "Independent Validation", SOURCES["games"][0], sport=row.get("sport"), market=row.get("market"),
            details={k: row.get(k) for k in ("status", "model", "training_games_needed", "training_dates_needed", "future_games", "future_scoreable")})

    if intelligence_path is not None:
        intel, evidence["intelligence"] = _load(Path(intelligence_path), "checked_at", 60, None, now)
        if evidence["intelligence"]["usable"]:
            assignments = _object(intel.get("management")).get("assignments", [])
            for task in assignments if isinstance(assignments, list) else []:
                if not isinstance(task, dict) or task.get("state") not in ("OPEN", "UNVERIFIED") or not task.get("task_id"):
                    continue
                state = task["state"]
                priority = task.get("priority") if task.get("priority") in ("P0", "P1", "P2") else "P1"
                unverified = state == "UNVERIFIED"
                add("incident:" + str(task["task_id"]), "P2" if unverified else priority,
                    "waiting_for_evidence" if unverified else "ready",
                    ("Verify incident evidence: " if unverified else "Existing incident: ") + str(task["task_id"]),
                    "Await fresh independent closure evidence; do not infer closure or start a repair for an unverified incident."
                    if unverified else task.get("next_action") or "Inspect the existing incident and require fresh independent closure evidence.",
                    "Independent Validation" if unverified else "Production Automation", str(intelligence_path),
                    details={"incident_state": state, "owner": task.get("owner"), "episodes": task.get("episodes")})

    if runtime["concurrency_exceeded"] is True:
        add("runtime:concurrency", "P0", "ready", "Reconcile worker concurrency",
            "Inspect workspace workers and stop admitting tasks until the configured cap is respected.",
            "Coordination", "runtime_receipt", details={"observed_running": runtime["workers_running"], "global_occupied_slots": runtime["global_worker_slots_occupied"], "limit": cap})
    queue = sorted(tasks.values(), key=lambda task: (task["priority"], task["state"], task["key"]))
    source_ready = all(item["usable"] for name, item in evidence.items() if name in SOURCES)
    return dict(schema=SCHEMA, generated_at=now.isoformat(), repository=REPOSITORY,
                configured_roles=len(roles), roles_are_logical=True,
                departments=dict(sorted(Counter(str(r.get("department", "Unassigned")) for r in roles).items())),
                runtime=runtime, evidence=evidence,
                readiness={"manifest": "configured", "source_reports": "current" if source_ready else "needs_attention",
                           "runtime": runtime["status"], "prediction_improvement": "not_certified_by_fleet_configuration"},
                prediction_summary={"prop_counts": learning.get("counts"),
                                    "prop_validation": validation.get("summary"),
                                    "method_selection": methods.get("summary"),
                                    "game_counts": game_counts,
                                    "game_studies": {k: game_validation.get(k) for k in ("registered", "validated", "promotion_authorized")}},
                queue=queue, queue_summary=dict(Counter(task["state"] for task in queue)),
                provider_requests=0, automatic_dispatch=False, production_predictions_changed=False,
                note="Logical roles and review tasks are not running workers or evidence of prediction improvement. Existing prospective gates remain authoritative.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--manifest", type=Path, default=Path("company/orca/manifest.json"))
    parser.add_argument("--runtime-receipt", type=Path)
    parser.add_argument("--intelligence", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    manifest_path = args.manifest if args.manifest.is_absolute() else args.root / args.manifest
    manifest = json.loads(manifest_path.read_text())
    receipt = json.loads(args.runtime_receipt.read_text()) if args.runtime_receipt else None
    report = build_status(args.root, manifest, runtime_receipt=receipt, intelligence_path=args.intelligence)
    text = json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text)
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
