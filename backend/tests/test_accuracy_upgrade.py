"""Validate the published experiment, without touching licensed image files."""
from pathlib import Path
import json
import math
from fastapi.testclient import TestClient
from backend.app.main import app

def test_accuracy_experiment_report():
    response=TestClient(app).get("/research/status")
    assert response.status_code==200
    body=response.json()
    baseline=body["real_benchmark"]
    candidate=body["accuracy_upgrade"]
    assert baseline["schema_version"]==3 and candidate["schema_version"]==4
    assert candidate["clinical_validation"]=="NOT_VALIDATED"
    assert candidate["deployment"]=="NOT_PROMOTED_TO_SCREENING"
    assert candidate["split_counts"]==baseline["split_counts"]
    assert candidate["dataset_sha256"]==baseline["dataset_sha256"]
    assert "not an independent" in candidate["test_reuse"]
    m=candidate["test_metrics"]; cm=m["confusion_matrix"]
    assert len(cm)==5 and all(len(row)==5 for row in cm)
    assert sum(map(sum,cm))==400
    assert math.isclose(sum(cm[i][i] for i in range(5))/400,m["accuracy"])
    for i,row in enumerate(cm):
        assert math.isclose(m["per_class_recall"][i],row[i]/sum(row))
    assert candidate["target_accuracy"]==.90
    assert candidate["target_reached"]==(m["accuracy"]>=.90)
    assert math.isclose(sum(candidate["ensemble_weights"]),1.)
    assert candidate["export_parity_verified"] and len(candidate["artifact_sha256"])==64
    assert len(candidate["pretraining_sources"])==2
