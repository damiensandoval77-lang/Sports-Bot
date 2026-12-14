"""Fit only chronologically validated NBA market models for publication.

V3 adds real prior-box opportunity, efficiency and matchup features only for
markets that pass the committed overall AND high-pregame-minute gates.
Other markets retain the V2 model. Neither is a calibrated betting model.
"""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
import sklearn
try:
    from .nba_pregame_features import FEATURES, SCHEMA, build_training_frame
    from .nba_advanced_features import FEATURES as ADVANCED_FEATURES, SCHEMA as ADVANCED_SCHEMA, advanced_training_frame
    from .nba_archive_minutes import normalize_archive_minutes
    from .nba_model_training import fit_bundle, model_code_sha256
    from .projection_uncertainty import CONDITIONING_SCHEMA
except ImportError:
    from nba_pregame_features import FEATURES, SCHEMA, build_training_frame
    from nba_advanced_features import FEATURES as ADVANCED_FEATURES, SCHEMA as ADVANCED_SCHEMA, advanced_training_frame
    from nba_archive_minutes import normalize_archive_minutes
    from nba_model_training import fit_bundle, model_code_sha256
    from projection_uncertainty import CONDITIONING_SCHEMA

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT/"data/nba/processed/training_dataset.csv"
RAW = ROOT/"data/nba/raw/raw_game_logs.csv"
OUT = ROOT/"models/nba/provisional"
VALIDATION = ROOT/"docs/nba_advanced_model_validation.json"
UNCERTAINTY_VALIDATION = ROOT/"docs/nba_conditional_uncertainty_validation.json"
TARGETS = ("PTS", "REB", "AST", "PRA")


def approved_markets(report, source_hash, calibration_start=None, cutoff=None):
    """A failed, stale-source or incompatible benchmark cannot promote V3."""
    versions = {"numpy": np.__version__, "pandas": pd.__version__, "sklearn": sklearn.__version__, "joblib": joblib.__version__}
    if (not isinstance(report, dict)
            or report.get("status") != "RETROSPECTIVE_CHRONOLOGICAL_ADVANCED_MODEL_VALIDATION"
            or report.get("historical_source_sha256") != source_hash
            or report.get("candidate_schema") != ADVANCED_SCHEMA
            or report.get("model_code_sha256") != model_code_sha256()
            or report.get("features") != list(ADVANCED_FEATURES)
            or report.get("versions") != versions):
        return set()
    if ((calibration_start is not None and report.get("calibration_training_before") != str(calibration_start.date()))
            or (cutoff is not None and report.get("production_training_before") != str(cutoff.date()))):
        return set()
    accepted = set()
    for stat in TARGETS:
        metric = report.get("metrics", {}).get(stat, {})
        try:
            intervals = [metric["date_clustered_delta_ci95"], metric["by_pregame_minutes"]["24plus"]["date_clustered_delta_ci95"]]
            if (stat in report.get("promoted_markets", [])
                    and metric.get("accepted_by_predeclared_gate") is True
                    and all(len(interval) == 2 and np.isfinite(interval).all() and interval[1] < 0 for interval in intervals)):
                accepted.add(stat)
        except (ValueError, TypeError, KeyError):
            continue
    return accepted


def uncertainty_code_sha256():
    return {name: hashlib.sha256((ROOT/"iphone_bot"/name).read_bytes()).hexdigest()
            for name in ("projection_uncertainty.py", "evaluate_conditional_uncertainty.py")}


def approved_conditioning(report, stat, bundle, point_validation_sha256):
    """A stat's new uncertainty method must match its measured point model."""
    versions = {"numpy": np.__version__, "pandas": pd.__version__, "sklearn": sklearn.__version__, "joblib": joblib.__version__}
    if (not isinstance(report, dict)
            or report.get("status") != "RETROSPECTIVE_FIXED_CONDITIONAL_DISTRIBUTION_COMPARISON"
            or report.get("training_source_sha256") != bundle.get("training_source_sha256")
            or report.get("point_validation_sha256") != point_validation_sha256
            or report.get("point_model_code_sha256") != model_code_sha256()
            or report.get("versions") != versions
            or report.get("real_market_calibrated") is not False
            or report.get("uncertainty_code_sha256") != uncertainty_code_sha256()
            or report.get("model_variants", {}).get(stat) != bundle.get("feature_schema")):
        return False
    metric = report.get("metrics", {}).get(stat, {})
    calibration = bundle.get("residual_calibration", {})
    try:
        intervals = [metric["cohorts"][cohort]["delta_ci95"]
                     for cohort in ("overall", "prior_minutes_24plus")]
        return (metric.get("accepted") is True
                and metric["calibration_rows"] == len(bundle["calibration_predictions"]) == len(bundle["experimental_residuals"])
                and metric["calibration_from"] == calibration["calibration_from"]
                and metric["calibration_through"] == calibration["calibration_through"]
                and metric["holdout_from"] == bundle["cutoff"]
                and all(len(interval) == 2 and np.isfinite(interval).all() and interval[1] < 0 for interval in intervals))
    except (KeyError, TypeError, ValueError):
        return False


def main():
    dates = pd.to_datetime(pd.read_csv(DATA, usecols=["GAME_DATE"]).GAME_DATE, errors="raise").drop_duplicates().sort_values().to_numpy()
    if len(dates) < 150:
        raise ValueError("Not enough historical game dates")
    calibration_start, cutoff = (pd.Timestamp(dates[int(len(dates)*fraction)]) for fraction in (.6, .8))
    source_hash = hashlib.sha256(RAW.read_bytes()).hexdigest()
    raw = pd.read_csv(RAW, low_memory=False)
    print("Building prior-only NBA baseline features from", len(raw), "archive rows", flush=True)
    baseline = build_training_frame(raw)
    try:
        validation = json.loads(VALIDATION.read_text())
    except (OSError, ValueError):
        validation = {}
    promoted = approved_markets(validation, source_hash, calibration_start, cutoff)
    try:
        uncertainty_validation = json.loads(UNCERTAINTY_VALIDATION.read_text())
    except (OSError, ValueError):
        uncertainty_validation = {}
    point_validation_sha256 = hashlib.sha256(VALIDATION.read_bytes()).hexdigest() if validation else None
    uncertainty_validation_sha256 = hashlib.sha256(UNCERTAINTY_VALIDATION.read_bytes()).hexdigest() if uncertainty_validation else None
    advanced = None
    minute_audit, box_audit = {}, {}
    if promoted:
        print("Normalizing verified minute formats and building advanced matchup features", flush=True)
        normalized, minute_audit = normalize_archive_minutes(raw)
        advanced, box_audit = advanced_training_frame(normalized)
    print("Validated V3 markets:", sorted(promoted), "; V2 retained:", sorted(set(TARGETS)-promoted), flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    results = []
    for target in TARGETS:
        is_advanced = target in promoted
        data = advanced if is_advanced else baseline
        columns = ADVANCED_FEATURES if is_advanced else FEATURES
        schema = ADVANCED_SCHEMA if is_advanced else SCHEMA
        bundle, records = fit_bundle(data, columns, target, calibration_start, cutoff, schema, source_hash)
        bundle["model_selection"] = {"status": "VALIDATED_ADVANCED_MARKET" if is_advanced else "V2_RETAINED",
            "validation_artifact": "docs/nba_advanced_model_validation.json",
            "validation_sha256": hashlib.sha256(VALIDATION.read_bytes()).hexdigest() if validation else None,
            "overall_and_high_minutes_gate_passed": is_advanced,
            "prospective_accuracy_improvement_verified": False}
        conditional = approved_conditioning(uncertainty_validation, target, bundle, point_validation_sha256)
        bundle["residual_conditioning"] = {"schema": CONDITIONING_SCHEMA, "enabled": conditional,
            "selection_evidence_sha256": uncertainty_validation_sha256,
            "validation_status": "VALIDATED_OVERALL_AND_HIGH_MINUTES_CRPS" if conditional else "GLOBAL_RESIDUALS_RETAINED"}
        if is_advanced:
            bundle["historical_minutes_normalization"] = minute_audit["method"]
        joblib.dump(bundle, OUT/f"{target}_model.joblib", compress=3)
        test = records.loc[records.split == "holdout"]
        error = test.prediction-test.actual
        result = {"target": target, "feature_schema": schema, "feature_count": len(columns),
            "train_rows": int((data.GAME_DATE < cutoff).sum()), "test_rows": len(test),
            "mae": round(float(np.abs(error).mean()), 6), "rmse": round(float(np.sqrt((error**2).mean())), 6),
            "bias": round(float(error.mean()), 6), "calibration_rows": len(bundle["calibration_predictions"]),
            "advanced_gate_passed": is_advanced, "conditional_distribution_gate_passed": conditional}
        results.append(result)
        print(result, flush=True)
    report = {"created_at": datetime.now(timezone.utc).isoformat(), "train_through": str(baseline.loc[baseline.GAME_DATE < cutoff, "GAME_DATE"].max().date()),
        "holdout_from": str(cutoff.date()), "holdout_through": str(baseline.GAME_DATE.max().date()),
        "training_source_sha256": source_hash, "metrics": results,
        "advanced_markets": sorted(promoted), "v2_retained_markets": sorted(set(TARGETS)-promoted),
        "versions": {"numpy": np.__version__, "pandas": pd.__version__, "sklearn": sklearn.__version__, "joblib": joblib.__version__},
        "minute_source_audit": minute_audit, "team_context_audit": box_audit,
        "status": "RESEARCH_ONLY", "limitations": [
            "Market-specific improvements are retrospective chronological evidence from previously inspected seasons.",
            "Residuals and aligned predictions come from a separate earlier60%-80% date slice, never same-fit errors.",
            "No genuine tracking chances or historical pretip injury/WOWY labels; no fabricated replacements.",
            "Box-score possession and action shares are proxies, not official pace or on-court usage.",
            "No calibrated market hit-rate or profitability claim; actual target minutes never select a pregame cohort."]}
    (OUT/"evaluation.json").write_text(json.dumps(report, indent=2, allow_nan=False)+"\n")


if __name__ == "__main__":
    main()
