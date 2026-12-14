"""Read-only evidence for the scheduler actually enabled on Dame's Picks.

The GitHub clock deliberately does not touch D1. A retired D1 heartbeat is not
its liveness signal. Match an actual recent completed Actions run to its
Cloudflare wake slot instead; database availability remains a separate check.
"""
import datetime as dt
import json
import os
import re
import urllib.request

UTC = dt.timezone.utc
WORKFLOW = ".github/workflows/nba-odds-github-collector.yml"
RUNS_URL = ("https://api.github.com/repos/damiensandoval77-lang/Sports-Bot/"
            "actions/workflows/nba-odds-github-collector.yml/runs?branch=main&per_page=20")
WAKE = re.compile(r"(?:^| )cloudflare-cron:(\d{4}-\d\d-\d\dT\d\d:\d\d:00\.000Z)$")
MAX_AGE = dt.timedelta(minutes=45)


def timestamp(value):
    try:
        result = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return result.astimezone(UTC) if result.tzinfo is not None else None
    except (ValueError, TypeError, OverflowError):
        return None


def fetch_clock_runs():
    headers = {"Accept": "application/vnd.github+json",
               "User-Agent": "DamesPicks-Scheduler-Evidence",
               "X-GitHub-Api-Version": "2022-11-28"}
    token = os.getenv("GH_TOKEN") or os.getenv("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = "Bearer " + token
    # A fixed GitHub destination and no redirects prevent forwarding a token.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None
    request = urllib.request.Request(RUNS_URL, headers=headers)
    with urllib.request.build_opener(NoRedirect).open(request, timeout=20) as response:
        if response.status != 200:
            raise ValueError("GitHub run evidence unavailable")
        raw = response.read(500001)
        if len(raw) > 500000:
            raise ValueError("GitHub run evidence exceeds bound")
        return json.loads(raw)


def scheduler_evidence(health, status, *, now=None, runs=None):
    now = now or dt.datetime.now(UTC)
    if now.tzinfo is None:
        raise ValueError("Timezone-aware verification time required")
    mode = health.get("scheduler_mode")
    evidence = {"mode": mode, "verified": False, "errors": [],
                "legacy_d1_heartbeat": status.get("scheduled_heartbeat"),
                "scope": "Scheduler execution; not line coverage or model accuracy."}
    if mode == "cloudflare_cron_github_actions":
        wake = health.get("github_actions_wake") or {}
        if (wake.get("configured") is not True or wake.get("enabled") is not True
                or wake.get("collection_runtime") != "github_actions"
                or wake.get("provider_calls") != "disabled"):
            evidence["errors"].append("GITHUB_CLOCK_CONFIGURATION_INVALID")
            return evidence
        try:
            payload = fetch_clock_runs() if runs is None else runs
            rows = payload.get("workflow_runs") if isinstance(payload, dict) else None
            if not isinstance(rows, list) or len(rows) > 20:
                raise ValueError("Invalid workflow run evidence")
        except Exception:
            evidence["errors"].append("GITHUB_CLOCK_RUN_EVIDENCE_UNAVAILABLE")
            return evidence
        candidates = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            match = WAKE.search(str(row.get("display_title") or ""))
            slot = timestamp(match[1]) if match else None
            created, completed = timestamp(row.get("created_at")), timestamp(row.get("updated_at"))
            if (row.get("path") != WORKFLOW or row.get("head_branch") != "main"
                    or row.get("event") != "workflow_dispatch" or slot is None
                    or slot.minute % 15 or created is None or completed is None
                    or type(row.get("id")) is not int or row["id"] <= 0
                    or not re.fullmatch(r"[a-f0-9]{40}", str(row.get("head_sha") or ""))
                    or not slot <= created <= completed <= now
                    or not dt.timedelta() <= now-slot <= MAX_AGE):
                continue
            candidates.append((slot, completed, row))
        if not candidates:
            evidence["errors"].append("NO_RECENT_CLOUDFLARE_DISPATCH_EVIDENCE")
            return evidence
        # A newer failed/active run must not be hidden behind an older success.
        slot, completed, row = max(candidates, key=lambda item: (item[0], item[1]))
        evidence.update(run_id=row["id"], wake_slot="cloudflare-cron:" + slot.isoformat(),
                        completed_at=completed.isoformat(), conclusion=row.get("conclusion"),
                        run_status=row.get("status"), head_sha=row["head_sha"],
                        run_url="https://github.com/damiensandoval77-lang/Sports-Bot/actions/runs/" + str(row["id"]),
                        legacy_heartbeat_required=False)
        if row.get("status") != "completed" or row.get("conclusion") != "success":
            evidence["errors"].append("LATEST_CLOUDFLARE_DISPATCH_NOT_SUCCESSFUL")
        evidence["verified"] = not evidence["errors"]
        return evidence
    if mode != "cloudflare_cron_d1_heartbeat":
        evidence["errors"].append("UNKNOWN_SCHEDULER_MODE")
        return evidence
    heartbeat = status.get("scheduled_heartbeat")
    if not isinstance(heartbeat, dict):
        evidence["errors"].append("D1_HEARTBEAT_MISSING")
    else:
        observed = timestamp(heartbeat.get("completed_at") or heartbeat.get("scheduled_at"))
        if (heartbeat.get("job") != "staging-heartbeat" or heartbeat.get("outcome") != "success"
                or observed is None or not dt.timedelta() <= now-observed <= MAX_AGE):
            evidence["errors"].append("D1_HEARTBEAT_INVALID_OR_STALE")
    evidence["verified"] = not evidence["errors"]
    return evidence
