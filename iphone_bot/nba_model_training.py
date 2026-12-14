"""Fixed chronological fitting shared by evaluation and production publication."""
import numpy as np
import pandas as pd
import hashlib
from pathlib import Path
from sklearn.ensemble import HistGradientBoostingRegressor
from threadpoolctl import threadpool_limits

PARAMETERS = {"max_iter": 180, "max_leaf_nodes": 21, "max_depth": 5,
    "min_samples_leaf": 65, "learning_rate": .055, "l2_regularization": 4.,
    "early_stopping": False, "random_state": 42}


def model_code_sha256():
    root = Path(__file__).resolve().parent
    return {name: hashlib.sha256((root/name).read_bytes()).hexdigest() for name in (
        "nba_model_training.py", "nba_pregame_features.py", "nba_advanced_features.py", "nba_archive_minutes.py")}


def fit_bundle(data, features, target, calibration_start, cutoff, schema, source_hash):
    """Earlier 60% fitting -> 60–80% residuals; 80% fitting -> later holdout.

    Calibration predictions stay aligned with actual residuals in original date
    order. They are never derived from the later production fit or sorted
    independently, so conditional error distributions can be audited safely.
    """
    features = list(features)
    day = pd.to_datetime(data.GAME_DATE)
    x_raw = data[features].apply(pd.to_numeric, errors="coerce").replace([np.inf, -np.inf], np.nan)
    y = pd.to_numeric(data[target], errors="raise")
    if not np.isfinite(y).all():
        raise ValueError("Nonfinite target values")
    train = day < cutoff
    holdout = ~train
    cal_train = day < calibration_start
    cal_eval = (day >= calibration_start) & (day < cutoff)
    if train.sum() < 5000 or holdout.sum() < 1000 or cal_train.sum() < 5000 or cal_eval.sum() < 2000:
        raise ValueError("Insufficient chronological fitting/calibration/holdout observations")
    fill = x_raw.loc[train].median().fillna(0)
    calibration_fill = x_raw.loc[cal_train].median().fillna(0)
    with threadpool_limits(limits=1):
        earlier_model = HistGradientBoostingRegressor(**PARAMETERS)
        earlier_model.fit(x_raw.loc[cal_train].fillna(calibration_fill), y.loc[cal_train])
        cal_pred = np.maximum(0, earlier_model.predict(x_raw.loc[cal_eval].fillna(calibration_fill)))
        model = HistGradientBoostingRegressor(**PARAMETERS)
        model.fit(x_raw.loc[train].fillna(fill), y.loc[train])
        prediction = np.maximum(0, model.predict(x_raw.loc[holdout].fillna(fill)))
    residuals = y.loc[cal_eval].to_numpy(dtype=float)-cal_pred
    if len(cal_pred) != len(residuals) or not np.isfinite(cal_pred).all() or not np.isfinite(residuals).all():
        raise ValueError("Misaligned or nonfinite chronological calibration values")
    bundle = {"model": model, "features": features, "feature_schema": schema,
        "training_source_sha256": source_hash,
        "training_cohort": "PRIOR_PLAYER_TEAM_SEASON_PLAYED_GAMES_MIN1",
        "fill_values": fill.to_dict(), "target": target, "cutoff": str(cutoff.date()),
        "experimental_residuals": residuals.tolist(),
        "calibration_predictions": cal_pred.tolist(),
        "calibration_prior_minutes": data.loc[cal_eval, "MIN_L10"].to_numpy(dtype=float).tolist(),
        "residual_calibration": {"method": "CHRONOLOGICAL_VALIDATION_EMPIRICAL_RESIDUALS_UNCALIBRATED",
            "train_before": str(calibration_start.date()), "calibration_from": str(calibration_start.date()),
            "calibration_through": str(day.loc[cal_eval].max().date()),
            "calibration_rows": int(cal_eval.sum()), "real_market_calibrated": False}}
    records = []
    for split, mask, pred in (("calibration", cal_eval, cal_pred), ("holdout", holdout, prediction)):
        record = data.loc[mask, ["PLAYER_ID", "GAME_DATE", "MIN", "MIN_L10", target]].rename(columns={
            "PLAYER_ID": "player_id", "GAME_DATE": "date", "MIN": "actual_minutes", "MIN_L10": "prior_minutes", target: "actual"}).copy()
        record["date"] = pd.to_datetime(record["date"]).dt.strftime("%Y-%m-%d")
        record["prediction"] = pred
        record["stat"] = target
        record["split"] = split
        record["model_variant"] = schema
        records.append(record)
    return bundle, pd.concat(records, ignore_index=True)
