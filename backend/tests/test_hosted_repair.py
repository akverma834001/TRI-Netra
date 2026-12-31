"""Run against a fresh synthetic database: TRINETRA_PUBLIC_DEMO=1 pytest this file."""
import pytest
from fastapi.testclient import TestClient
from backend.app.main import app
from backend.app.public_demo import PUBLIC_DEMO


@pytest.mark.skipif(not PUBLIC_DEMO, reason="Dedicated hosted-demo integration test")
def test_hosted_demo_end_to_end():
    with TestClient(app) as client:
        health = client.get("/health").json()
        assert health["status"] == "healthy" and health["public_demo"]
        assert health["model"]["weight_source"] == "UNTRAINED_PROTOTYPE"
        summary = client.get("/screenings/summary")
        assert summary.status_code == 200
        assert summary.json()["unique_patients"] == 10
        assert summary.json()["bilaterally_analyzed"] == 10
        cases = client.get("/screenings").json()
        assert len(cases) == 10
        detail = client.get("/screenings/SCR-DEMO-03").json()
        assert len(detail["images"]) == 2
        for image in detail["images"]:
            assert client.get(image["original_path"]).status_code == 200
            assert "calibrated_confidence" in image["ai_result"]
        report = client.get("/validation/metrics").json()
        assert report["observed_count"] == report["reference_count"] == 10
        assert report["clinical_validation_status"] == "NOT_VALIDATED"
        assert sum(sum(row["preds"]) for row in report["confusion_matrix"]) == 10
        assert client.get("/training/experiments").json() == []
        assert client.get("/training/models").json()[0]["metrics"] is None
        assert client.post("/patients", json={}).status_code == 403
        assert client.post("/screenings/SCR-DEMO-03/upload-eye").status_code == 403
        assert client.post("/auth/switch-role?role=ophthalmologist").status_code == 200
        assert client.get("/sync/status").json()["sync_scope"] == "SIMULATED_LOCAL_QUEUE"

        from uuid import uuid4
        research = client.get("/research/status").json()
        assert research["research_model"]["deployment"] == "NOT_DEPLOYED_FOR_SCREENING"
        assert research["research_model"]["smoke_test"]["scope"] == "synthetic_smoke"
        event = {"event_id": str(uuid4()), "screening_id": "SCR-DEMO-03", "eye": "OD", "reason": "QUALITY"}
        receipt = client.post("/research/observations", json=event)
        assert receipt.status_code == 200 and receipt.json()["received"]
        assert client.post("/research/observations", json=event).json() == receipt.json()
        assert client.post("/research/observations", json={**event, "screening_id": "REAL"}).status_code == 400
        assert client.get("/research/screenings/SCR-DEMO-03/report").json()["scope"] == "SYNTHETIC"
