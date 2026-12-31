import csv
from uuid import uuid4
import cv2
import numpy as np
import pytest
import torch
from fastapi.testclient import TestClient

from backend.app.ai.quality import evaluate_image_quality
from backend.app.ai.generator import generate_procedural_fundus
from backend.app.main import app
from backend.app.database import init_db, SessionLocal, Patient, ScreeningSession, EyeImage
from backend.app.auth import seed_users
from backend.app.public_demo import PUBLIC_DEMO
from backend.app.config import settings
from backend.research.train import TASKS, SPLITS, load_manifest, train, metrics
from backend.research.edge import predict
from backend.research.synthetic_smoke import generate


def test_exposure_and_aperture_fail_closed():
    img = np.full((384, 384, 3), 255, dtype=np.uint8)
    q = evaluate_image_quality(img)
    assert not q["passed"] and q["glare_fraction"] == 1.0
    img = np.zeros((384, 384, 3), dtype=np.uint8)
    rng = np.random.default_rng(5)
    img[150:210, 150:210] = rng.integers(45, 200, (60, 60, 3), dtype=np.uint8)
    q = evaluate_image_quality(img)
    assert q["fov_ratio"] < .35 and not q["passed"]


def test_procedural_generator_stable():
    a, _ = generate_procedural_fundus("CASE_C_MODERATE_DR")
    b, _ = generate_procedural_fundus("CASE_C_MODERATE_DR")
    assert np.array_equal(a, b)


def test_metrics_perfect_and_missing_labels():
    logits = torch.tensor([[6., 0.], [0., 6.]])
    report = metrics(logits, torch.tensor([0, 1]), 1.)
    assert report["accuracy"] == report["ovr_auroc"] == 1.0
    assert report["confusion_matrix"] == [[1, 0], [0, 1]]


def test_training_export_and_split_leakage(tmp_path):
    root = tmp_path / "data"
    manifest = generate(root, n=2)
    rows, tasks = load_manifest(manifest, root)
    assert len(rows) == 30 and tasks == ["dr_grade"]
    artifact = tmp_path / "model"
    card = train(manifest, root, artifact, "synthetic_smoke", epochs=1)
    assert card["test_metrics"]["dr_grade"]["count"] == 10
    assert card["clinical_validation"] == "NOT_VALIDATED"
    assert (artifact / "edge.pt").exists()
    check = predict(artifact, root / "fixture-test-0-0.png")
    assert check["outputs"]["glaucoma"] is None
    assert check["scope"] == "synthetic_smoke"
    # A high-quality fixture at the original capture size exercises offline inference.
    img, _ = generate_procedural_fundus("CASE_A_NORMAL", size=512)
    image = tmp_path / "normal.png"
    cv2.imwrite(str(image), img)
    check = predict(artifact, image)
    assert check["status"] == "EXPERIMENTAL_OUTPUT"
    assert abs(sum(check["outputs"]["dr_grade"]) - 1) < 1e-5
    with manifest.open() as fp:
        entries = list(csv.DictReader(fp))
    entries[-1]["patient_key"] = entries[0]["patient_key"]
    with manifest.open("w", newline="") as fp:
        writer = csv.DictWriter(fp, fieldnames=entries[0].keys())
        writer.writeheader(); writer.writerows(entries)
    with pytest.raises(ValueError, match="Patient leakage"):
        load_manifest(manifest, root)


def test_multitask_labels_missing_are_not_negatives(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    manifest = root / "manifest.csv"
    rng = np.random.default_rng(3)
    with manifest.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["image", "patient_key", "split", "source", *TASKS])
        writer.writeheader()
        for split in SPLITS:
            for i in range(5):
                name = f"{split}-{i}"
                cv2.imwrite(str(root / (name+".png")), rng.integers(0, 255, (96,96,3), dtype=np.uint8))
                writer.writerow({"image":name+".png", "patient_key":name, "split":split, "source":"RANDOM_TEST_FIXTURE",
                                 "dr_grade":i, "glaucoma":i%2, "amd":i%2 if i<2 else "", "hypertensive_retinopathy":i%2})
    card = train(manifest, root, tmp_path/"artifact", "synthetic_smoke", epochs=1)
    assert card["tasks"] == list(TASKS)
    assert card["test_metrics"]["amd"]["count"] == 2
    assert card["test_metrics"]["hypertensive_retinopathy"]["count"] == 5


@pytest.mark.skipif(settings.AUTH_REQUIRED or PUBLIC_DEMO, reason="Local research API fixture")
def test_research_delivery_and_timeline():
    init_db()
    with SessionLocal() as db:
        seed_users(db)
        if db.get(ScreeningSession, "SCR-DEMO-01") is None:
            if db.get(Patient, "PAT-DEMO-01") is None:
                db.add(Patient(id="PAT-DEMO-01", full_name="Fixture", age=50, sex="Other"))
            db.add(ScreeningSession(id="SCR-DEMO-01", patient_id="PAT-DEMO-01"))
            db.add(EyeImage(id="IMG-DEMO-01-OD", screening_id="SCR-DEMO-01", eye="OD", original_path="/storage/original/fixture.jpg"))
            db.commit()
    client = TestClient(app)
    status = client.get("/research/status")
    assert status.status_code == 200 and status.json()["clinical_validation"] == "NOT_VALIDATED"
    request = {"event_id": str(uuid4()), "screening_id": "SCR-DEMO-01", "eye": "OD", "reason": "QUALITY"}
    result = client.post("/research/observations", json=request)
    assert result.status_code == 200 and result.json()["received"]
    assert client.post("/research/observations", json=request).json() == result.json()
    assert client.post("/research/observations", json={**request, "reason": "DISAGREEMENT"}).status_code == 409
    assert client.post("/research/observations", json={**request, "screening_id": "REAL-01"}).status_code == 400
    assert client.post("/research/observations", json={**request, "notes": "not permitted"}).status_code == 422
    report = client.get("/research/screenings/SCR-DEMO-01/report").json()
    assert report["scope"] == "SYNTHETIC" and report["timeline"]
    assert report["clinical_validation"] == "NOT_VALIDATED"
    assert "patient" not in report
    with SessionLocal() as db:
        sc = db.get(ScreeningSession, "SCR-DEMO-01")
        second = "SCR-RESEARCH-TEST-2"
        if db.get(ScreeningSession, second) is None:
            db.add(ScreeningSession(id=second, patient_id=sc.patient_id))
            db.add(EyeImage(id="IMG-RESEARCH-TEST-2", screening_id=second, eye="OD", original_path="/storage/original/fixture2.jpg"))
            db.commit()
    timeline = client.get("/research/screenings/SCR-DEMO-01/report").json()["timeline"]
    assert len({v["screening_id"] for v in timeline if any(e["eye"] == "OD" for e in v["eyes"])}) >= 2
    assert client.post("/training/flag-active-learning/SCR-DEMO-01?reason=ANNOTATION_REVIEW").status_code == 200
    assert any(x["screening_id"] == "SCR-DEMO-01" for x in client.get("/training/curation-queue").json())
