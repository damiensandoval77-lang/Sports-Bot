"""Stage a delayed projection run against the latest published inputs."""
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

from iphone_bot.verified_roster_departures import when


def read(path):
    return json.loads(path.read_text()) if path.exists() else {}


def newer(candidate, current, field, now):
    stamp = when(candidate.get(field))
    previous = when(current.get(field))
    if not stamp or stamp > now:
        raise ValueError("Missing or future " + field)
    return not previous or stamp > previous


def stage(temp, docs, now):
    form = read(temp / "nba-form.json")
    prior = read(docs / "current_form.json")
    if (newer(form, prior, "updated_at", now)
            and form.get("players") and form.get("latest_game_date")
            and form["latest_game_date"] >= (prior.get("latest_game_date") or "")):
        shutil.copyfile(temp / "nba-form.json", docs / "current_form.json")

    schedule = read(temp / "nba-schedule.json")
    published = read(docs / "nba_schedule.json")
    if (newer(schedule, published, "generated_at", now)
            and schedule.get("coverage_complete") is True and schedule.get("games")):
        shutil.copyfile(temp / "nba-schedule.json", docs / "nba_schedule.json")
        shutil.copyfile(temp / "nba-schedule-status.json", docs / "nba_schedule_status.json")

    candidate = read(temp / "no-line-ai.json")
    target = docs / "ai_projection_fallback.json"
    if not newer(candidate, read(target), "generated_at", now):
        return
    if candidate.get("status") in {"UNAVAILABLE", "MODEL_OR_INPUT_UNAVAILABLE",
                                   "SCHEDULE_STALE", "PLAYER_HISTORY_STALE"}:
        raise ValueError("Refusing unavailable forecast input")
    injury = read(docs / "injury_context.json")
    issued = when(injury.get("report_issued_at"))
    applied = when(candidate.get("official_availability_observed_at"))
    if (issued and issued <= now and (not applied or issued > applied)
            and injury.get("status") == "OFFICIAL_NBA_REPORT_VERIFIED"
            and injury.get("injury_data_verified") is True):
        from iphone_bot.daily_projection_fallback import apply_official_out
        candidate = apply_official_out(candidate, injury, now)
    # Publish the exact form used by this forecast alongside its eligibility
    # exclusions even when a newer independent current_form has won the race.
    holds = candidate.get("history_exclusions") or []
    if holds:
        form_at = when(form.get("updated_at"))
        generated = when(candidate.get("generated_at"))
        if (not form_at or not generated or form_at > generated
                or not form.get("players")
                or any(when(h.get("form_at")) != form_at for h in holds)):
            raise ValueError("Forecast history exclusions lack their original form input")
        shutil.copyfile(temp / "nba-form.json", docs / "ai_projection_form_evidence.json")
    target.write_text(json.dumps(candidate, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    stage(Path(os.environ["RUNNER_TEMP"]), Path("docs"), datetime.now(timezone.utc))
