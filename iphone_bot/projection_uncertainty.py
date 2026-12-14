"""Publish the trained model's actual chronological residuals without inventing odds.

References are distributions of held-out box-score prediction errors. They are
not calibrated betting probabilities. A consumer must combine the matching
forecast with its exact observed line and keep integer pushes separate.
"""
import hashlib
import io
import json
import math
from datetime import date, datetime, timezone

METHOD = "CHRONOLOGICAL_VALIDATION_EMPIRICAL_RESIDUALS_UNCALIBRATED"
STATS = {"PTS", "REB", "AST", "PRA"}


def content_hash(reference):
    payload={key:value for key,value in reference.items() if key not in {"reference_id","generated_at"}}
    return hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()


def parsed(value):
    try:
        result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return result.astimezone(timezone.utc) if result.tzinfo else None
    except (TypeError, ValueError):
        return None


def valid_reference(reference, captured_at=None):
    if not isinstance(reference, dict):
        return False
    try:
        values = reference["sorted_residuals"]
        created = parsed(reference["generated_at"])
        boundary = parsed(captured_at) if captured_at is not None else created
        dates = [date.fromisoformat(reference[key]) for key in
                 ("calibration_train_before", "calibration_from", "calibration_through", "training_cutoff")]
        return (reference["method"] == METHOD and reference["stat"] in STATS
                and reference["calibrated"] is False
                and reference["support"] == "nonnegative_integer"
                and reference["rounding"] == "nearest_integer_half_up"
                and all(isinstance(reference[key], str) and len(reference[key]) == 64
                        and all(c in "0123456789abcdef" for c in reference[key])
                        for key in ("reference_id", "model_reference", "source_sha256"))
                and created is not None and boundary is not None and created <= boundary
                and dates[0] <= dates[1] <= dates[2] < dates[3] <= boundary.date()
                and isinstance(values, list) and len(values) >= 1000
                and reference["sample_size"] == len(values)
                and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in values)
                and all(a <= b for a, b in zip(values, values[1:]))
                and reference["reference_id"] == content_hash(reference))
    except (KeyError, TypeError, ValueError):
        return False


def build_reference(model, stat, now):
    """Return a reference only for an actual compatible trained-model bundle."""
    import joblib
    if not isinstance(model, dict) or stat not in STATS or model.get("target") != stat:
        return None
    try:
        metadata = model["residual_calibration"]
        if metadata.get("method") != METHOD or metadata.get("real_market_calibrated") is not False:
            return None
        values=model["experimental_residuals"]
        if not isinstance(values,(list,tuple)) or not all(
                isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value) for value in values):
            return None
        residuals = sorted(float(value) for value in values)
        if metadata["calibration_rows"] != len(residuals):
            return None
        predictor = {key: model[key] for key in ("model", "features", "fill_values", "target", "cutoff")}
        predictor["feature_schema"]=model.get("feature_schema","NBA_LEGACY_FEATURES_V1")
        raw = io.BytesIO()
        joblib.dump(predictor, raw)
        model_reference = hashlib.sha256(raw.getvalue()).hexdigest()
        raw = io.BytesIO()
        joblib.dump(model, raw)
        reference = {
            "model_reference": model_reference,
            "source_sha256": hashlib.sha256(raw.getvalue()).hexdigest(),
            "model_version": predictor["feature_schema"],
            "training_source_sha256": model.get("training_source_sha256"),
            "training_cohort": model.get("training_cohort"),
            "stat": stat, "method": METHOD, "support": "nonnegative_integer",
            "rounding": "nearest_integer_half_up", "calibrated": False,
            "training_cutoff": model["cutoff"],
            "calibration_train_before": metadata["train_before"],
            "calibration_from": metadata["calibration_from"],
            "calibration_through": metadata["calibration_through"],
            "sample_size": len(residuals), "sorted_residuals": residuals,
        }
        reference["reference_id"] = content_hash(reference)
        reference["generated_at"] = now.isoformat()
        return reference if valid_reference(reference, now.isoformat()) else None
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def merge_references(*reports):
    """Retain the earliest publication of identical model/reference content."""
    references = {}
    for report in reports:
        for key, reference in report.get("error_references", {}).items():
            if key != reference.get("reference_id") or not valid_reference(reference):
                continue
            current = references.get(key)
            if current is None or parsed(reference["generated_at"]) < parsed(current["generated_at"]):
                references[key] = reference
    return references
