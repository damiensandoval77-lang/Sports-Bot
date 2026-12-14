"""Report published forecast readiness separately from this checkout's files."""
from pathlib import Path
import json
import math
from datetime import datetime, timezone, timedelta

ROOT=Path(__file__).resolve().parents[1]
STATS={"PTS","REB","AST","PRA"}


def parsed(value):
    try:
        result=datetime.fromisoformat(str(value).replace("Z","+00:00"))
        return result.astimezone(timezone.utc) if result.tzinfo else None
    except (TypeError,ValueError):return None


def report(root=ROOT,now=None):
    now=now or datetime.now(timezone.utc)
    def read(name):
        try:
            value=json.loads((root/"docs"/name).read_text())
            return value if isinstance(value,dict) else {}
        except (OSError,ValueError):return {}
    feed=read("ai_projection_fallback.json")
    archive=read("ai_no_line_pregame_archive.json")
    def usable(row,stamp,upcoming):
        try:
            created=parsed(row.get("captured_at") or stamp);tip=parsed(row.get("start"))
            projection=float(row["projection"])
            return (created is not None and tip is not None and created<tip and created<=now
                and now-timedelta(hours=48)<=tip<=now+timedelta(hours=48)
                and (not upcoming or now<tip) and row.get("is_pregame_prediction") is True
                and row.get("stat") in STATS and row.get("player_id") and row.get("team")
                and row.get("line") is None and row.get("direction") is None
                and math.isfinite(projection) and 0<=projection<=300)
        except (KeyError,TypeError,ValueError):return False
    feed_time=parsed(feed.get("generated_at"))
    fresh=bool(feed_time and timedelta(0)<=now-feed_time<=timedelta(hours=48))
    upcoming=[row for row in feed.get("predictions",[]) if isinstance(row,dict)
              and fresh and feed.get("status")=="PREGAME_PROJECTIONS_NO_LINES"
              and usable(row,feed.get("generated_at"),True)]
    frozen=[row for row in archive.get("predictions",[]) if isinstance(row,dict)
            and archive.get("status")=="IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE"
            and usable(row,archive.get("generated_at"),False)]
    files={stat:(root/"models/nba/provisional"/f"{stat}_model.joblib").is_file() for stat in sorted(STATS)}
    published=bool(upcoming or frozen)
    return {"checked_at":now.isoformat(),"status":"PUBLISHED_FORECASTS_AVAILABLE" if published else "NO_VERIFIED_RECENT_FORECASTS",
        "model_family":"NBA_PROVISIONAL_HGB","model_files_present":files,
        "training_dataset_present":(root/"data/nba/processed/training_dataset.csv").is_file(),
        "ready_for_inference":all(files.values()),"inference_readiness_scope":"THIS_CHECKOUT_ONLY",
        "generation_runtime":"Models are rebuilt in the NBA no-line generation workflow.",
        "published_forecasts_available":published,"published_upcoming_rows":len(upcoming),
        "original_frozen_pretip_rows":len(frozen),"forecast_generated_at":feed.get("generated_at"),
        "published_upcoming_games":len({(row.get("game"),row.get("start")) for row in upcoming}),
        "message":"Verified published pretip projections are available; local artifact presence is reported separately."
            if published else "No verified recent published forecast is available; inspect generation and source freshness."}


def main():
    status=report()
    (ROOT/"docs/model_status.json").write_text(json.dumps(status,indent=2)+"\n")
    print(status["status"],status["published_upcoming_rows"],"upcoming rows")


if __name__=="__main__":main()
