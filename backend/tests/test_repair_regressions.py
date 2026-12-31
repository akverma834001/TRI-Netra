from types import SimpleNamespace
from backend.app.ai.synthetic_validation import summarize_predictions, uncertainty_rejected
from backend.app.capture_state import invalidate_capture_analysis
from backend.app.auth import hash_password, verify_password


def test_synthetic_metrics_count_missing_and_withheld():
    report = summarize_predictions({
        "IMG-DEMO-01-OD": {"grade": "0"},
        "IMG-DEMO-01-OS": {"grade": "U"},
        "IMG-DEMO-02-OD": {"grade": "3"},
        "non-demo": {"grade": "1"},
    })
    assert report["reference_count"] == 10
    assert report["observed_count"] == 3 and report["missing_count"] == 7
    assert report["matched_count"] == 1 and report["withheld_count"] == 1
    assert report["coverage"] == 2 / 3
    assert sum(sum(row["preds"]) for row in report["confusion_matrix"]) == 3
    assert len(report["errors"]) == 2
    assert report["clinical_validation_status"] == "NOT_VALIDATED"


def test_no_imagined_metrics_when_no_results():
    report = summarize_predictions({})
    assert report["coverage"] is None
    assert report["exact_match_rate"] is None
    assert report["missing_count"] == 10


def test_uncertainty_gate():
    assert not uncertainty_rejected(0.65)
    for value in (0.66, float("nan"), float("inf"), None):
        assert uncertainty_rejected(value)


def test_recapture_clears_previous_analysis():
    image = SimpleNamespace(eye="OD", processed_path="old", ai_result=object(), biomarkers=object())
    screening = SimpleNamespace(status="completed", bilateral_summary="old", completed_at=object())
    invalidate_capture_analysis(screening, image)
    assert image.ai_result is None and image.biomarkers is None and image.processed_path is None
    assert screening.status == "in_progress" and screening.bilateral_summary is None
    assert screening.current_step == "RIGHT_EYE_CAPTURE"


def test_new_password_hash_uses_unique_salts():
    password = "test-only-password"
    a, b = hash_password(password), hash_password(password)
    assert a != b and len(a) <= 128
    assert verify_password(password, a)
    assert not verify_password("wrong-password", b)
