"""One fixed advanced candidate, paired later-date evaluation and market gates.

The seasons have been examined previously. This is retrospective chronological
validation, not untouched prospective evidence or a sportsbook hit-rate claim.
"""
import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import HistGradientBoostingRegressor
from threadpoolctl import threadpool_limits
try:
    from .nba_pregame_features import FEATURES as BASE_FEATURES, SCHEMA as BASE_SCHEMA, build_training_frame
    from .nba_advanced_features import FEATURES, SCHEMA, advanced_training_frame
    from .nba_archive_minutes import normalize_archive_minutes
    from .nba_model_training import PARAMETERS, fit_bundle, model_code_sha256
    from .evaluate_feature_parity import interval
except ImportError:
    from nba_pregame_features import FEATURES as BASE_FEATURES, SCHEMA as BASE_SCHEMA, build_training_frame
    from nba_advanced_features import FEATURES, SCHEMA, advanced_training_frame
    from nba_archive_minutes import normalize_archive_minutes
    from nba_model_training import PARAMETERS, fit_bundle, model_code_sha256
    from evaluate_feature_parity import interval

ROOT = Path(__file__).resolve().parents[1]
STATS = ("PTS", "REB", "AST", "PRA")


def normalization_only_diagnostic(candidate, baseline_records, stat, cutoff):
    """Fixed attribution check, never used to search or reselect a candidate."""
    train = candidate.GAME_DATE < cutoff
    x = candidate[list(BASE_FEATURES)]
    fill = x.loc[train].median().fillna(0)
    with threadpool_limits(limits=1):
        model = HistGradientBoostingRegressor(**PARAMETERS)
        model.fit(x.loc[train].fillna(fill), candidate.loc[train, stat])
        prediction = np.maximum(0, model.predict(x.loc[~train].fillna(fill)))
    record = candidate.loc[~train, ["PLAYER_ID", "GAME_DATE", "MIN", "MIN_L10", stat]].rename(columns={
        "PLAYER_ID": "player_id", "GAME_DATE": "date", "MIN": "actual_minutes", "MIN_L10": "prior_minutes", stat: "actual"}).copy()
    record["date"] = pd.to_datetime(record.date).dt.strftime("%Y-%m-%d")
    record["prediction"] = prediction
    record["stat"] = stat
    record["split"] = "holdout"
    result = comparison(baseline_records[baseline_records.split == "holdout"], record)
    result.pop("accepted_by_predeclared_gate")
    return {"purpose": "Attribution diagnostic only; not a promotion candidate or tuning result.", **result}


def comparison(baseline, candidate):
    paired = baseline.merge(candidate, on=["player_id", "date", "stat", "split"], suffixes=("_base", "_candidate"), validate="one_to_one")
    if not np.allclose(paired.actual_base, paired.actual_candidate):
        raise ValueError("Candidate and baseline outcomes differ")
    old = np.abs(paired.prediction_base-paired.actual_base).to_numpy()
    new = np.abs(paired.prediction_candidate-paired.actual_candidate).to_numpy()
    dates = paired.date.to_numpy()
    delta = new-old
    # Group membership is the existing pregame baseline workload, fixed for
    # both models. Actual outcome minutes never select a promotion cohort.
    minutes = paired.prior_minutes_base.to_numpy()
    high = minutes >= 24
    overall_ci = interval(delta, dates)
    high_ci = interval(delta[high], dates[high])
    result = {"n": len(paired), "dates": int(paired.date.nunique()), "baseline_mae": float(old.mean()),
        "candidate_mae": float(new.mean()), "mae_delta": float(delta.mean()),
        "date_clustered_delta_ci95": overall_ci,
        "baseline_bias": float((paired.prediction_base-paired.actual_base).mean()),
        "candidate_bias": float((paired.prediction_candidate-paired.actual_candidate).mean()),
        "accepted_by_predeclared_gate": bool(overall_ci[1] < 0 and high_ci[1] < 0),
        "by_pregame_minutes": {}, "by_observed_minutes_diagnostic_only": {}}
    for name, mask in {"under15": minutes < 15, "15_to24": (minutes >= 15)&(minutes < 24), "24plus": high, "30plus": minutes >= 30}.items():
        result["by_pregame_minutes"][name] = {"n": int(mask.sum()), "baseline_mae": float(old[mask].mean()),
            "candidate_mae": float(new[mask].mean()), "mae_delta": float(delta[mask].mean()),
            "baseline_bias": float((paired.prediction_base-paired.actual_base).to_numpy()[mask].mean()),
            "candidate_bias": float((paired.prediction_candidate-paired.actual_candidate).to_numpy()[mask].mean()),
            "date_clustered_delta_ci95": interval(delta[mask], dates[mask])}
    observed = paired.actual_minutes_candidate.to_numpy()
    for name, mask in {"under10": observed < 10, "10_to24": (observed >= 10)&(observed < 24), "24plus": observed >= 24}.items():
        result["by_observed_minutes_diagnostic_only"][name] = {"n": int(mask.sum()),
            "baseline_mae": float(old[mask].mean()), "candidate_mae": float(new[mask].mean()), "mae_delta": float(delta[mask].mean())}
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-root", type=Path, default=ROOT)
    parser.add_argument("--output-dir", type=Path, default=ROOT/"data/nba/advanced_validation")
    args = parser.parse_args()
    raw_path = args.source_root/"data/nba/raw/raw_game_logs.csv"
    legacy_path = args.source_root/"data/nba/processed/training_dataset.csv"
    source_hash = hashlib.sha256(raw_path.read_bytes()).hexdigest()
    raw = pd.read_csv(raw_path, low_memory=False)
    days = pd.to_datetime(pd.read_csv(legacy_path, usecols=["GAME_DATE"]).GAME_DATE).drop_duplicates().sort_values().to_numpy()
    calibration_start, cutoff = (pd.Timestamp(days[int(len(days)*fraction)]) for fraction in (.6, .8))
    print("Building unchanged V2 baseline", flush=True)
    baseline = build_training_frame(raw)
    normalized, minute_audit = normalize_archive_minutes(raw)
    print("Building fixed V3 opportunity/context candidate", flush=True)
    candidate, box_audit = advanced_training_frame(normalized)
    print("Prepared", len(baseline), len(candidate), box_audit, flush=True)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    candidate.to_pickle(args.output_dir/"candidate_features.pkl")
    baseline.to_pickle(args.output_dir/"baseline_features.pkl")
    report = {"status": "RETROSPECTIVE_CHRONOLOGICAL_ADVANCED_MODEL_VALIDATION", "generated_at": datetime.now(timezone.utc).isoformat(),
        "candidate_schema": SCHEMA, "baseline_schema": BASE_SCHEMA, "historical_source_sha256": source_hash,
        "model_code_sha256": model_code_sha256(),
        "versions": {"numpy": np.__version__, "pandas": pd.__version__, "sklearn": sklearn.__version__, "joblib": joblib.__version__},
        "fixed_estimator_parameters": PARAMETERS, "calibration_training_before": str(calibration_start.date()),
        "calibration_from": str(calibration_start.date()), "calibration_through": str(candidate.loc[candidate.GAME_DATE < cutoff, "GAME_DATE"].max().date()),
        "production_training_before": str(cutoff.date()), "holdout_from": str(cutoff.date()),
        "holdout_through": str(candidate.GAME_DATE.max().date()),
        "baseline_rows": len(baseline), "candidate_rows": len(candidate), "minute_source_audit": minute_audit,
        "team_context_audit": box_audit, "features": list(FEATURES), "feature_count": len(FEATURES), "metrics": {},
        "gate": "Per market: paired later-date MAE delta upper95% date-cluster bootstrap bound below0 overall AND prior baseline MIN_L10>=24. Fixed candidate; no hyperparameter or feature search on holdout.",
        "calibrated": False, "prospective_accuracy_improvement_verified": False,
        "metric_definition_sources": [
            {"url": "https://www.nba.com/stats/help/glossary", "use": "NBA metric definitions; box-derived possession/action proxies are explicitly distinguished from official tracking and on-court metrics."},
            {"url": "https://www.nba.com/stats/help/faq", "use": "Effective field goal percentage weights made three-pointers by their additional point."}],
        "limitations": ["Previously inspected historical seasons; retrospective chronological evidence only.",
            "Conditional on playing at least one minute; DNPs are not a predicted zero.",
            "No genuine tracking chances, defender assignments, historical pretip injury states or teammate OUT effects available.",
            "Possession and full-team offensive-action shares are box-score proxies, not official pace or on-court usage.",
            "Old seasons have integer-truncated minute precision; source-normalized recent MM.SS is audited separately.",
            "No real market-line hit-rate, profitability or future accuracy claim."]}
    combined = []
    for stat in STATS:
        records = {}
        for name, frame, features, schema in (("baseline", baseline, BASE_FEATURES, BASE_SCHEMA), ("candidate", candidate, FEATURES, SCHEMA)):
            print("Fitting", stat, name, flush=True)
            bundle, values = fit_bundle(frame, features, stat, calibration_start, cutoff, schema, source_hash)
            joblib.dump(bundle, args.output_dir/f"{stat}_{name}.joblib", compress=3)
            records[name] = values
            combined.append(values)
        pd.concat(records.values(), ignore_index=True).to_csv(args.output_dir/f"{stat}_predictions.csv", index=False)
        report["metrics"][stat] = comparison(*(records[name].loc[records[name].split == "holdout"] for name in ("baseline", "candidate")))
        report["metrics"][stat]["calibration_diagnostic"] = comparison(*(records[name].loc[records[name].split == "calibration"] for name in ("baseline", "candidate")))
        report["metrics"][stat]["calibration_diagnostic"].pop("accepted_by_predeclared_gate")
        report["metrics"][stat]["normalization_only_diagnostic"] = normalization_only_diagnostic(candidate, records["baseline"], stat, cutoff)
        report["metrics"][stat]["prediction_records_sha256"] = hashlib.sha256((args.output_dir/f"{stat}_predictions.csv").read_bytes()).hexdigest()
        (ROOT/"docs/nba_advanced_model_validation.json").write_text(json.dumps(report, indent=2, allow_nan=False)+"\n")
        print(stat, json.dumps({key: report["metrics"][stat][key] for key in ("n", "baseline_mae", "candidate_mae", "mae_delta", "accepted_by_predeclared_gate")}), flush=True)
        print("PREDICTIONS_READY", args.output_dir/f"{stat}_predictions.csv", flush=True)
    pd.concat(combined, ignore_index=True).to_csv(args.output_dir/"predictions.csv", index=False)
    report["promoted_markets"] = [stat for stat in STATS if report["metrics"][stat]["accepted_by_predeclared_gate"]]
    report["shadow_only_markets"] = [stat for stat in STATS if stat not in report["promoted_markets"]]
    (ROOT/"docs/nba_advanced_model_validation.json").write_text(json.dumps(report, indent=2, allow_nan=False)+"\n")
    print("FINISHED", report["promoted_markets"], flush=True)


if __name__ == "__main__":
    main()
