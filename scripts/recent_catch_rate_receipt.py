"""Point-only REC_YDS receipt; shared contract with the public relay."""
from datetime import datetime, timedelta
import math
import re
import json

PIN = "86b136d57abbb1c357552a11d3e99ac5b8205055"
METHOD = "NFL_RECENT_CATCH_RATE_ONLY_V1"
KEY = "recent_catch_rate_only"
SOURCE_NAMES = ("players.csv", "snap_counts_2026.csv", "stats_player_week_2026.csv", "stats_team_week_2026.csv")


def instant(value):
    try:
        x = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return x if x.tzinfo is not None else None
    except (ValueError, TypeError, OverflowError):
        return None


def finite(value):
    try:
        x = float(value)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError, OverflowError):
        return None


def blank(value):
    return value is None or str(value).strip().lower() in ("", "nan", "<na>")


def same(a, b):
    x, y = finite(a), finite(b)
    return x is not None and y is not None and math.isclose(x, y, rel_tol=1e-10, abs_tol=1e-8)


def side(point, line, baseline):
    return "More" if point > line else "Less" if point < line else baseline


def valid_point_only(row, evidence=None):
    """Allow absent candidate probability ONLY for a fully identified pinned receipt."""
    try:
        e = json.loads(row.get("matchup_evidence") or "null") if evidence is None else evidence
        r = e[KEY]
        if (e["method"] != METHOD or e["model_id"] != METHOD or e["schema"] != "NFL_OPPONENT_FEATURES_V2"
                or e["calibrated"] is not False or e["research_only"] is not True
                or e["probability_method"] != "WITHHELD_POINT_ONLY" or r["pin"] != PIN
                or r["status"] != "applied" or row["target"] != "REC_YDS"
                or row["odds_type"] != "standard" or str(row["season"]) != "2026"):
            return False
        if any(e.get(k) != row.get(k) or not row.get(k) for k in ("game_id", "player_id", "team", "opponent", "target")):
            return False
        if e["provider_team"] != row["team"] or not e["provider_game_id"] or row["team"] == row["opponent"]:
            return False
        observed, captured, kick, received = map(instant, (e["observed_at"], row["captured_at"], e["provider_start_time"], r["source_received_at"]))
        if not all((observed, captured, kick, received)) or not observed <= captured or not received <= captured:
            return False
        if not timedelta(minutes=5) < kick - captured <= timedelta(hours=36) or instant(e["captured_at"]) != captured:
            return False
        if captured - received > timedelta(hours=2):
            return False
        if set(r["source_sha256"]) != set(SOURCE_NAMES) or any(not re.fullmatch("[0-9a-f]{64}", x) for x in r["source_sha256"].values()):
            return False
        if not re.fullmatch("[0-9a-f]{64}", e["artifact_sha256"]):
            return False
        if not all(blank(row.get(k)) for k in ("p_more", "p_less", "p_push", "model_pct")):
            return False
        if any(k in e for k in ("modeled_more_probability", "modeled_less_probability", "modeled_push_probability", "selected_probability", "predictive_distribution")):
            return False
        p = r["long"]
        a,t,c,y = [finite(p[k]) for k in ("pass_volume","target_share","catch_rate","yards_per_catch")]
        short=finite(r["recent_catch_rate"])
        base=finite(r["baseline_projection"])
        line=finite(row["line"])
        if None in (a,t,c,y,short,base,line) or not 0<a<=100 or not 0<=t<=1 or not 0<=c<=1 or not 0<=short<=1 or min(y,base,line)<0:
            return False
        if r["baseline_pick"] not in ("More","Less") or not same(r["line"],line) or not same(e["original_line"],line):
            return False
        old=a*t*c*y
        new=a*t*short*y
        return (same(r["long_projection"],old) and same(r["recent_projection"],new)
                and same(row["proj"],new) and r["long_pick"]==side(old,line,r["baseline_pick"])
                and r["recent_pick"]==side(new,line,r["baseline_pick"])==row["pick"]
                and e["direction"]==row["pick"].upper())
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return False
