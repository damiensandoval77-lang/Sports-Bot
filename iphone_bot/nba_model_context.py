"""Auditable evidence for the inputs actually consumed by a new forecast."""
import hashlib
import json
import numpy as np
import pandas as pd
try:
    from .nba_advanced_features import SCHEMA
except ImportError:
    from nba_advanced_features import SCHEMA

VISIBLE_FEATURES = ("MIN_L10", "PRIOR_MIN_BLEND", "MIN_SD_L10", "MIN_TREND_L3_L10",
    "PTS_PER_MIN_L10", "REB_PER_MIN_L10", "AST_PER_MIN_L10", "EFG_L10", "TS_L10",
    "BOX_ACTION_SHARE_L10", "TEAM_POSS_PROXY_L10", "OPP_POSS_PROXY_L10",
    "OPP_PTS_ALLOWED_PER100_L10", "OPP_REB_ALLOWED_PER100_L10", "OPP_AST_ALLOWED_PER100_L10",
    "TEAM_BOX_CONTEXT_GAMES", "OPP_BOX_CONTEXT_GAMES", "DAYS_REST", "IS_HOME")


def model_input(model, features):
    columns = list(model.get("features", []))
    fill = model.get("fill_values", {})
    x = pd.DataFrame([{name: features.get(name, np.nan) for name in columns}], columns=columns)
    x = x.apply(pd.to_numeric, errors="coerce").replace([np.inf, -np.inf], np.nan)
    missing = [name for name in columns if pd.isna(x.iloc[0][name])]
    # The exact training-only medians, including advanced missing context,
    # must be reused. Zero is only the final all-training-missing fallback.
    x = x.fillna(fill).fillna(0)
    values = {name: float(x.iloc[0][name]) for name in columns}
    digest = hashlib.sha256(json.dumps(values, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
    advanced = model.get("feature_schema") == SCHEMA
    context = {"feature_schema": model.get("feature_schema", "NBA_LEGACY_FEATURES_V1"),
        "feature_count": len(columns), "input_sha256": digest,
        "feature_groups": ["prior_player_team_season_box_scores", "prior_workload_rest_home"] + (
            ["box_derived_opportunity_rates", "shooting_efficiency_and_mix", "observed_full_team_shares",
             "reciprocal_team_possession_proxy", "opponent_box_allowances"] if advanced else []),
        "used_values": {name: values[name] for name in VISIBLE_FEATURES if name in values},
        "imputed_features": missing, "genuine_tracking_features_used": False,
        "historical_injury_uplift_used": False}
    return x, context
