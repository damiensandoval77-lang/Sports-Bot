"""Publish the trained model's actual chronological residuals without inventing odds.

References are distributions of held-out box-score prediction errors. They are
not calibrated betting probabilities. A consumer must combine the matching
forecast with its exact observed line and keep integer pushes separate.
"""
import hashlib
import io
import json
import math
from bisect import bisect_right
from datetime import date, datetime, timezone

METHOD = "CHRONOLOGICAL_VALIDATION_EMPIRICAL_RESIDUALS_UNCALIBRATED"
CONDITIONAL_METHOD = "CHRONOLOGICAL_PROJECTION_BIN_EMPIRICAL_RESIDUALS_UNCALIBRATED"
CONDITIONING_SCHEMA = "MODEL_PROJECTION_QUARTILES_V1"
MIN_CONDITIONAL_BIN = 1000
STATS = {"PTS", "REB", "AST", "PRA"}


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def sha256_text(value):
    return (isinstance(value, str) and len(value) == 64
            and all(c in "0123456789abcdef" for c in value))


def valid_conditioning(conditioning, sample_size=None, projection=None):
    """Validate one real calibration subset and its exact forecast boundary."""
    if not isinstance(conditioning, dict):
        return False
    try:
        cuts = conditioning["cuts"]
        sizes = conditioning["bin_sample_sizes"]
        index = conditioning["bin_index"]
        if (conditioning["schema"] != CONDITIONING_SCHEMA
                or conditioning["feature"] != "model_projection"
                or conditioning["boundary_rule"] != "lower_inclusive_upper_exclusive"
                or type(index) is not int or not 0 <= index < 4
                or not isinstance(cuts, list) or len(cuts) != 3
                or not all(finite(value) for value in cuts) or not 0 < cuts[0] < cuts[1] < cuts[2]
                or not isinstance(sizes, list) or len(sizes) != 4
                or not all(type(value) is int and value >= MIN_CONDITIONAL_BIN for value in sizes)
                or type(conditioning["population_sample_size"]) is not int
                or sum(sizes) != conditioning["population_sample_size"]
                or not sha256_text(conditioning["parent_reference_id"])
                or not sha256_text(conditioning["selection_evidence_sha256"])):
            return False
        lower = 0.0 if index == 0 else cuts[index - 1]
        upper = cuts[index] if index < 3 else None
        if (not finite(conditioning["lower"]) or conditioning["lower"] != lower
                or (upper is not None and not finite(conditioning["upper"]))
                or conditioning["upper"] != upper
                or (sample_size is not None and (type(sample_size) is not int or sizes[index] != sample_size))):
            return False
        if projection is not None and (not finite(projection) or projection < lower
                                      or (upper is not None and projection >= upper)):
            return False
        return True
    except (KeyError, TypeError, ValueError, OverflowError):
        return False


def reference_applies(reference, projection):
    if not isinstance(reference, dict) or not finite(projection) or projection < 0:
        return False
    if reference.get("method") == METHOD:
        return "conditioning" not in reference
    return (reference.get("method") == CONDITIONAL_METHOD
            and valid_conditioning(reference.get("conditioning"), reference.get("sample_size"), projection))


def conditional_bins(predictions, residuals):
    """Partition actual earlier errors by fixed prediction quartiles, once."""
    if (not isinstance(predictions, (list, tuple)) or not isinstance(residuals, (list, tuple))
            or len(predictions) != len(residuals) or len(residuals) < 4 * MIN_CONDITIONAL_BIN
            or not all(finite(value) and value >= 0 for value in predictions)
            or not all(finite(value) for value in residuals)):
        return None
    ordered = sorted(predictions)
    cuts = []
    for quantile in (.25, .5, .75):
        at = (len(ordered) - 1) * quantile
        lo, hi = math.floor(at), math.ceil(at)
        cuts.append(float(ordered[lo] + (ordered[hi] - ordered[lo]) * (at - lo)))
    if not 0 < cuts[0] < cuts[1] < cuts[2]:
        return None
    errors = [[], [], [], []]
    for predicted, residual in zip(predictions, residuals):
        errors[bisect_right(cuts, predicted)].append(float(residual))
    if any(len(group) < MIN_CONDITIONAL_BIN for group in errors):
        return None
    return {"feature": "model_projection", "boundary_rule": "lower_inclusive_upper_exclusive",
            "cuts": cuts, "sample_size": len(residuals), "bins": [
                {"index": i, "lower": 0.0 if i == 0 else cuts[i - 1],
                 "upper": cuts[i] if i < 3 else None, "sample_size": len(group),
                 "sorted_residuals": sorted(group)} for i, group in enumerate(errors)]}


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
        conditioning_ok = (reference.get("method") == METHOD and "conditioning" not in reference) or (
            reference.get("method") == CONDITIONAL_METHOD
            and valid_conditioning(reference.get("conditioning"), reference.get("sample_size")))
        return (conditioning_ok and reference["stat"] in STATS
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


def build_reference_family(model, stat, now):
    """Keep legacy evidence intact; opt in only after a recorded validation gate.

    Each conditional reference contains actual unweighted errors from one bin.
    Its probability proof therefore retains exact integer counts, including
    pushes. Missing or insufficient conditional evidence keeps the global
    reference; it never invents a distribution or alters a prior capture.
    """
    global_reference = build_reference(model, stat, now)
    if global_reference is None:
        return []
    family = [global_reference]
    policy = model.get("residual_conditioning", {})
    if (not isinstance(policy, dict) or policy.get("schema") != CONDITIONING_SCHEMA
            or policy.get("enabled") is not True
            or not sha256_text(policy.get("selection_evidence_sha256"))):
        return family
    definition = conditional_bins(model.get("calibration_predictions"), model.get("experimental_residuals"))
    if definition is None:
        return family
    sizes = [group["sample_size"] for group in definition["bins"]]
    for group in definition["bins"]:
        reference = {**global_reference,
            "method": CONDITIONAL_METHOD, "sample_size": group["sample_size"],
            "sorted_residuals": group["sorted_residuals"],
            "conditioning": {"schema": CONDITIONING_SCHEMA, "feature": "model_projection",
                "boundary_rule": definition["boundary_rule"], "bin_index": group["index"],
                "cuts": definition["cuts"], "lower": group["lower"], "upper": group["upper"],
                "population_sample_size": definition["sample_size"], "bin_sample_sizes": sizes,
                "parent_reference_id": global_reference["reference_id"],
                "selection_evidence_sha256": policy["selection_evidence_sha256"]}}
        reference["reference_id"] = content_hash(reference)
        if not valid_reference(reference, now.isoformat()):
            return [global_reference]
        family.append(reference)
    return family


def select_reference(family, projection):
    """A forecast belongs to exactly one validated interval or the global pool."""
    matches = [reference for reference in family
               if reference.get("method") == CONDITIONAL_METHOD and reference_applies(reference, projection)]
    if len(matches) == 1:
        return matches[0]
    if matches:
        return None
    global_matches = [reference for reference in family
                      if reference.get("method") == METHOD and reference_applies(reference, projection)]
    return global_matches[0] if len(global_matches) == 1 else None
