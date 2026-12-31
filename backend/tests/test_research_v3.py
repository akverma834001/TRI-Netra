import json
import sqlite3
from pathlib import Path
from uuid import uuid4
import runpy
import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.operations import operational_snapshot, record_request
from backend.app.public_demo import allowed_demo_request
from backend.app.security_policy import LoginThrottle, role_allows, ensure_demo_database
from backend.app.database import SessionLocal, Patient
from backend.research.sync_observations import transfer

def test_real_benchmark_card_integrity():
    client = TestClient(app)
    card = client.get("/research/status").json()["real_benchmark"]
    metrics = card["test_metrics"]
    cm = metrics["confusion_matrix"]
    assert sum(map(sum, cm)) == 400
    assert sum(row[i] for i,row in enumerate(cm))/400 == metrics["accuracy"]
    assert card["clinical_validation"] == "NOT_VALIDATED"
    assert card["deployment"] == "NOT_PROMOTED_TO_SCREENING"
    assert len(card["artifact_sha256"]) == 64 and card["export_parity_verified"]

def test_operational_metrics_bounded():
    for _ in range(2100):
        record_request(200, .01)
    record_request(503, .2)
    result = operational_snapshot()
    assert result["sample_count"] == result["max_samples"] == 2048
    assert result["server_errors"] == 1
    assert result["p95_ms"] == 10
    assert "NOT_MEASURABLE" in result["clinical_drift"]

def test_public_demo_media_guard_and_private_startup_guard():
    assert allowed_demo_request("GET", "/storage/original/case_a_normal_od.jpg")
    assert allowed_demo_request("GET", "/storage/masks/IMG-DEMO-01-OD_lesions.png")
    assert not allowed_demo_request("GET", "/storage/original/private.jpg")
    assert not allowed_demo_request("GET", "/storage/reports/private.pdf")
    with SessionLocal() as db:
        try:
            db.add(Patient(id="PRIVATE-TEST", full_name="Synthetic regression", age=20, sex="Other"))
            db.flush()
            with pytest.raises(RuntimeError, match="non-demo"):
                ensure_demo_database(db)
        finally:
            db.rollback()

def test_roles_and_login_throttle():
    assert not role_allows("phc_operator", "POST", "/demo/clear")
    assert not role_allows("phc_operator", "GET", "/audit/logs")
    assert not role_allows("sysadmin", "GET", "/patients")
    assert not role_allows("phc_operator", "POST", "/reviews/SCR-DEMO-01")
    assert role_allows("ophthalmologist", "POST", "/reviews/SCR-DEMO-01")
    throttle = LoginThrottle(limit=2, max_keys=2)
    assert throttle.allow("a") and throttle.allow("a") and not throttle.allow("a")
    assert throttle.allow("b") and throttle.allow("c")
    assert len(throttle.times) == 2

def test_sqlite_backup(tmp_path):
    cfg = runpy.run_path(str(Path(__file__).resolve().parents[2]/"scripts"/"backup-sqlite.py"))
    source = tmp_path/"source.db"; target = tmp_path/"snapshot.db"
    with sqlite3.connect(source) as db:
        db.execute("CREATE TABLE sample (n INTEGER)")
        db.execute("INSERT INTO sample VALUES (42)")
    cfg["backup"](source, target)
    with sqlite3.connect(target) as db:
        assert db.execute("SELECT n FROM sample").fetchone() == (42,)
    with pytest.raises(ValueError):
        cfg["backup"](source, target)

def test_synthetic_transfer_and_replay(tmp_path):
    event = dict(event_id=str(uuid4()), screening_id="SCR-DEMO-01", eye="OD", reason="QUALITY")
    packet = tmp_path/"packet.json"
    packet.write_text(json.dumps([event]))
    def verify(req):
        assert req.url.host == "research.example"
        assert req.url.path == "/research/observations"
        assert json.loads(req.content) == event
        return httpx.Response(200, json={"event_id":event["event_id"], "received":True, "scope":"SYNTHETIC_OBSERVATION_ONLY"})
    for _ in range(2):
        assert len(transfer(packet, "https://research.example", transport=httpx.MockTransport(verify))) == 1
    packet.write_text(json.dumps([{**event, "name":"not allowed"}]))
    with pytest.raises(ValueError):
        transfer(packet, "https://research.example", transport=httpx.MockTransport(verify))
    with pytest.raises(ValueError):
        transfer(packet, "http://research.example", transport=httpx.MockTransport(verify))
