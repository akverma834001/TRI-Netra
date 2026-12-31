"""Engineering checks on generated reference cases, never clinical validation."""
from math import isfinite

GRADES = ("0", "1", "2", "3", "4", "U")
# Only cases A–E have an explicit severity reference; F–J test different behavior.
REFERENCE_GRADES = {
    f"IMG-DEMO-{index:02d}-{eye}": str(index - 1)
    for index in range(1, 6) for eye in ("OD", "OS")
}


def summarize_predictions(predictions):
    """Summarize observed stored results; missing and abstained are distinct."""
    matrix = [[0] * len(GRADES) for _ in range(5)]
    errors = []
    observed = matched = abstained = 0
    for image_id, expected in REFERENCE_GRADES.items():
        result = predictions.get(image_id)
        if result is None:
            continue
        grade = str(result.get("grade"))
        if grade not in GRADES:
            continue
        observed += 1
        matrix[int(expected)][GRADES.index(grade)] += 1
        matched += int(grade == expected)
        abstained += int(grade == "U")
        if grade != expected:
            errors.append({
                "case_id": image_id,
                "ground_truth": expected,
                "model_prediction": grade,
                "type": "Assessment withheld" if grade == "U" else "Synthetic reference mismatch",
                "confidence": result.get("confidence"),
                "epistemic_uncertainty": result.get("uncertainty"),
            })
    expected_count = len(REFERENCE_GRADES)
    return {
        "schema_version": 2,
        "benchmark_label": "Generated retinal reference cases A–E (synthetic only)",
        "clinical_validation_status": "NOT_VALIDATED",
        "reference_count": expected_count,
        "observed_count": observed,
        "missing_count": expected_count - observed,
        "matched_count": matched,
        "withheld_count": abstained,
        "coverage": (observed - abstained) / observed if observed else None,
        "exact_match_rate": matched / observed if observed else None,
        "prediction_labels": list(GRADES),
        "confusion_matrix": [
            {"true_label": str(i), "preds": row} for i, row in enumerate(matrix)
        ],
        "errors": errors,
    }


def uncertainty_rejected(value, cutoff=0.65):
    """Reject non-finite or excessive uncertainty in the prototype rule."""
    try:
        return not isfinite(value) or value > cutoff
    except (TypeError, ValueError):
        return True
