"""Evaluate a fixed, predeclared NBA conditional residual distribution.

Four bins are defined ONLY by earlier chronological calibration predictions.
The subsequent report compares each distribution with the existing global
residual distribution at the SAME point forecast. CRPS evaluates complete
integer outcome distributions; there are no invented sportsbook lines or
claims about betting hit rates. Previously inspected history is retrospective.
"""
import argparse
import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from iphone_bot.nba_pregame_features import build_training_frame

ROOT = Path(__file__).resolve().parents[1]
STATS = ("PTS", "REB", "AST", "PRA")
MIN_BIN = 1000
PLAN = {
    "candidate": "Four earlier-calibration-prediction quartiles; empirical errors within each bin",
    "minimum_bin_rows": MIN_BIN,
    "target_support": "nonnegative integers, nearest integer half up",
    "point_forecast": "Identical for candidate and baseline",
    "baseline": "All earlier chronological calibration errors pooled within stat",
    "gate": "Date-clustered 95% upper CRPS delta < 0 both overall and prior MIN_L10 >= 24",
    "line_policy": "No synthetic market lines and no historical betting hit-rate claim",
}


def conditional_bins(predictions, residuals):
    predicted = np.asarray(predictions, dtype=float)
    errors = np.asarray(residuals, dtype=float)
    if (predicted.ndim != 1 or errors.shape != predicted.shape or len(errors) < 4 * MIN_BIN
            or not np.isfinite(predicted).all() or not np.isfinite(errors).all()
            or (predicted < 0).any()):
        return None
    cuts = np.quantile(predicted, [.25, .5, .75]).tolist()
    if not 0 < cuts[0] < cuts[1] < cuts[2]:
        return None
    assignment = np.searchsorted(cuts, predicted, side="right")
    bins = []
    for i in range(4):
        selected = np.sort(errors[assignment == i])
        if len(selected) < MIN_BIN:
            return None
        bins.append({"index": i, "lower": 0.0 if i == 0 else cuts[i - 1],
                     "upper": cuts[i] if i < 3 else None,
                     "sample_size": len(selected), "sorted_residuals": selected.tolist()})
    return {"feature": "model_projection", "boundary_rule": "lower_inclusive_upper_exclusive",
            "cuts": cuts, "sample_size": len(errors), "bins": bins}


def discrete_scores(predictions, actual, residuals):
    """Exact discrete CRPS and central intervals; independent of any prop line."""
    predicted = np.asarray(predictions, dtype=float)
    observed = np.asarray(actual, dtype=float)
    errors = np.sort(np.asarray(residuals, dtype=float))
    if (predicted.shape != observed.shape or predicted.ndim != 1 or errors.ndim != 1
            or not len(errors) or not np.isfinite(predicted).all()
            or not np.isfinite(observed).all() or not np.isfinite(errors).all()
            or (predicted < 0).any() or (observed < 0).any()
            or not np.equal(observed, np.floor(observed)).all()):
        raise ValueError("Expected finite nonnegative predictions and integer observations")
    scores = np.empty(len(predicted), dtype=float)
    for start in range(0, len(predicted), 512):
        p = predicted[start:start + 512]
        y = observed[start:start + 512]
        top = int(max(np.max(y), np.max(np.floor(p + errors[-1] + .5)), 0))
        if top > 1000:
            raise ValueError("Implausible NBA outcome support")
        grid = np.arange(top + 1, dtype=float)
        # X=max(0,floor(prediction+error+.5)); P(X<=k)=P(error<k+.5-p).
        cdf = np.searchsorted(errors, grid[None, :] + .5 - p[:, None], side="left") / len(errors)
        target = y[:, None] <= grid[None, :]
        scores[start:start + len(p)] = np.square(cdf - target).sum(axis=1)
    intervals = {}
    for mass in (.5, .8, .9):
        tail = (1 - mass) / 2
        indices = [max(0, math.ceil(q * len(errors)) - 1) for q in (tail, 1 - tail)]
        lower = np.maximum(0, np.floor(predicted + errors[indices[0]] + .5))
        upper = np.maximum(0, np.floor(predicted + errors[indices[1]] + .5))
        intervals[str(mass)] = {"covered": (observed >= lower) & (observed <= upper),
                                "width": upper - lower}
    return scores, intervals


def cluster_interval(delta, dates):
    groups = pd.DataFrame({"delta": delta, "date": dates}).groupby("date").delta.agg(["sum", "count"])
    if len(groups) < 20:
        return None
    rng = np.random.default_rng(20261214)
    chosen = rng.integers(len(groups), size=(2000, len(groups)))
    means = groups["sum"].to_numpy()[chosen].sum(axis=1) / groups["count"].to_numpy()[chosen].sum(axis=1)
    return np.quantile(means, [.025, .975]).tolist()


def evaluate(frame):
    required = {"stat", "split", "date", "row_id", "prediction", "actual", "prior_minutes"}
    if not required.issubset(frame.columns):
        raise ValueError("Missing required aligned prediction fields")
    if frame.duplicated(["stat", "split", "row_id"]).any():
        raise ValueError("Duplicate prediction rows or mixed model variants")
    if "player_id" in frame and frame.duplicated(["stat", "split", "date", "player_id"]).any():
        raise ValueError("Repeated player/game outcomes cannot inflate the sample")
    if frame[["prediction", "actual", "prior_minutes"]].isna().any().any():
        raise ValueError("Missing prediction, actual, or prior minutes")
    if set(frame["split"]) != {"calibration", "holdout"}:
        raise ValueError("Only explicit calibration and later holdout rows are accepted")
    if not len(frame) or not set(frame.stat).issubset(STATS):
        raise ValueError("Unsupported or empty stat set")
    output = {}
    for stat in (value for value in STATS if value in set(frame.stat)):
        rows = frame[frame.stat == stat].copy()
        cal = rows[rows.split == "calibration"].sort_values(["date", "row_id"])
        held = rows[rows.split == "holdout"].sort_values(["date", "row_id"])
        if cal.empty or held.empty or cal.date.max() >= held.date.min():
            raise ValueError(f"Invalid chronological boundary for {stat}")
        error = (cal.actual - cal.prediction).to_numpy()
        definition = conditional_bins(cal.prediction.to_numpy(), error)
        if definition is None:
            output[stat] = {"accepted": False, "reason": "Insufficient separated conditional bins"}
            continue
        predicted, actual = held.prediction.to_numpy(), held.actual.to_numpy()
        baseline, base_intervals = discrete_scores(predicted, actual, error)
        conditional = np.empty(len(held), dtype=float)
        conditional_intervals = {mass: {"covered": np.zeros(len(held), dtype=bool),
                                       "width": np.zeros(len(held))} for mass in base_intervals}
        membership = np.searchsorted(definition["cuts"], predicted, side="right")
        for group in definition["bins"]:
            mask = membership == group["index"]
            if not mask.any():
                continue
            scores, intervals = discrete_scores(predicted[mask], actual[mask], group["sorted_residuals"])
            conditional[mask] = scores
            for mass, values in intervals.items():
                for key, value in values.items():
                    conditional_intervals[mass][key][mask] = value
        cohorts = {}
        minutes = held.prior_minutes.to_numpy()
        for label, mask in {"overall": np.ones(len(held), dtype=bool), "prior_minutes_24plus": minutes >= 24,
                            "prior_minutes_under15": minutes < 15,
                            "prior_minutes_15to24": (minutes >= 15) & (minutes < 24)}.items():
            if not mask.any():
                continue
            delta = conditional[mask] - baseline[mask]
            cohorts[label] = {
                "rows": int(mask.sum()), "dates": int(held.loc[mask, "date"].nunique()),
                "global_crps": float(baseline[mask].mean()), "conditional_crps": float(conditional[mask].mean()),
                "crps_delta": float(delta.mean()), "delta_ci95": cluster_interval(delta, held.loc[mask, "date"].to_numpy()),
                "intervals": {mass: {
                    "global_coverage": float(base_intervals[mass]["covered"][mask].mean()),
                    "conditional_coverage": float(conditional_intervals[mass]["covered"][mask].mean()),
                    "global_width": float(base_intervals[mass]["width"][mask].mean()),
                    "conditional_width": float(conditional_intervals[mass]["width"][mask].mean()),
                } for mass in base_intervals}}
        accepted = all(cohorts.get(name, {}).get("delta_ci95") and cohorts[name]["delta_ci95"][1] < 0
                       for name in ("overall", "prior_minutes_24plus"))
        output[stat] = {"accepted": bool(accepted), "calibration_rows": len(cal), "holdout_rows": len(held),
            "calibration_from": str(cal.date.min()), "calibration_through": str(cal.date.max()),
            "holdout_from": str(held.date.min()), "holdout_through": str(held.date.max()),
            "cuts": definition["cuts"], "bin_rows": [b["sample_size"] for b in definition["bins"]], "cohorts": cohorts}
        print(stat, json.dumps({"accepted": bool(accepted), "overall": cohorts["overall"],
                                "prior_minutes_24plus": cohorts["prior_minutes_24plus"]}), flush=True)
    return output


def existing_predictions(model_directory, source=None):
    source = source or ROOT / "data/nba/raw/raw_game_logs.csv"
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    data = build_training_frame(pd.read_csv(source, low_memory=False))
    data["row_id"] = np.arange(len(data))
    outputs = []
    with threadpool_limits(limits=1):
        for stat in STATS:
            bundle = joblib.load(model_directory / f"{stat}_model.joblib")
            if bundle.get("training_source_sha256") != source_hash:
                raise ValueError("Model and current raw source do not match")
            meta = bundle["residual_calibration"]
            calibration = data.GAME_DATE.between(pd.Timestamp(meta["calibration_from"]), pd.Timestamp(meta["calibration_through"]))
            heldout = data.GAME_DATE >= pd.Timestamp(bundle["cutoff"])
            errors = np.asarray(bundle["experimental_residuals"], dtype=float)
            if calibration.sum() != len(errors):
                raise ValueError("Cannot reconstruct the original aligned calibration predictions")
            cal_predictions = data.loc[calibration, stat].to_numpy() - errors
            held_x = data.loc[heldout, bundle["features"]].fillna(bundle["fill_values"]).replace([np.inf, -np.inf], 0)
            held_predictions = np.maximum(0, bundle["model"].predict(held_x))
            for split, mask, predicted in (("calibration", calibration, cal_predictions), ("holdout", heldout, held_predictions)):
                outputs.append(pd.DataFrame({"stat": stat, "split": split,
                    "date": data.loc[mask, "GAME_DATE"].dt.strftime("%Y-%m-%d"),
                    "row_id": data.loc[mask, "row_id"], "prediction": predicted,
                    "actual": data.loc[mask, stat], "prior_minutes": data.loc[mask, "MIN_L10"]}))
    return pd.concat(outputs, ignore_index=True), source_hash


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=Path)
    parser.add_argument("--predictions", type=Path)
    parser.add_argument("--raw-games", type=Path, help="Actual training archive when using --models")
    parser.add_argument("--model-variant", help="One explicit model variant from a combined predictions file")
    parser.add_argument("--selection-report", type=Path, help="Use each stat's already selected point model from the advanced validation report")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if bool(args.models) == bool(args.predictions):
        parser.error("Provide exactly one of --models or --predictions")
    selected_variants = None
    if args.model_variant and args.selection_report:
        parser.error("Choose one explicit variant or a per-stat selection report")
    if args.models:
        frame, digest = existing_predictions(args.models, args.raw_games)
    else:
        frame = pd.read_csv(args.predictions)
        if "model_variant" in frame:
            variants = frame.model_variant.dropna().unique().tolist()
            if args.selection_report:
                selection = json.loads(args.selection_report.read_text())
                selected_variants = {stat: selection["candidate_schema"] if stat in selection["promoted_markets"]
                                     else selection["baseline_schema"] for stat in set(frame.stat)}
                frame = frame.loc[frame.apply(lambda row: row.model_variant == selected_variants[row.stat], axis=1)].copy()
                if set(frame.stat) != set(selected_variants):
                    raise ValueError("A selected point-model variant is missing")
            elif args.model_variant:
                if args.model_variant not in variants:
                    raise ValueError("Requested model variant is absent")
                frame = frame.loc[frame.model_variant == args.model_variant].copy()
            elif len(variants) != 1:
                raise ValueError("Choose one --model-variant; never mix predictions")
        if "row_id" not in frame:
            frame["row_id"] = np.arange(len(frame))
        digest = hashlib.sha256(args.predictions.read_bytes()).hexdigest()
    report = {"schema": "NBA_CONDITIONAL_DISTRIBUTION_EVALUATION_V1", "plan": PLAN,
        "generated_at": datetime.now(timezone.utc).isoformat(), "source_sha256": digest,
        "model_variant": args.model_variant,
        "model_variants": selected_variants,
        "metrics": evaluate(frame), "real_market_calibrated": False,
        "limitations": ["Previously inspected historical seasons; retrospective comparison only.",
            "Point forecasts are held identical; no claim of reduced point-estimate error.",
            "The same-game actual is used only as an evaluation outcome.",
            "No actual pregame sportsbook lines are present; no prop hit-rate or wagering-edge claim."]}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
