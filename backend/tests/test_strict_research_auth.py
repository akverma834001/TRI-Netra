import pytest
from fastapi.testclient import TestClient
from backend.app.auth import hash_password
from backend.app.config import settings
from backend.app.database import init_db, SessionLocal, User
from backend.app.main import app


@pytest.mark.skipif(not settings.AUTH_REQUIRED, reason="Dedicated strict local API test")
def test_strict_auth_guards():
    init_db()
    with SessionLocal() as db:
        db.add(User(username="test-research", full_name="Test Researcher", role="phc_operator",
                    password_hash=hash_password("test-password-for-research")))
        db.commit()
    client = TestClient(app)
    assert client.get("/screenings").status_code == 401
    assert client.post("/auth/switch-role?role=ophthalmologist").status_code == 401
    auth = client.post("/auth/login", json={"username": "test-research", "password": "test-password-for-research"})
    assert auth.status_code == 200
    headers = {"Authorization": "Bearer " + auth.json()["access_token"]}
    assert client.get("/screenings", headers=headers).status_code == 200
    assert client.post("/auth/switch-role?role=ophthalmologist", headers=headers).status_code == 403
    assert client.post("/reviews/SCR-DEMO-01", json={"decision": "CONFIRM"}, headers=headers).status_code == 403
    assert client.get("/storage/original/not-real.jpg").status_code == 401

    assert client.get("/research/status").status_code == 401
    assert client.get("/research/status", headers=headers).status_code == 200
    assert client.get("/health").json()["auth_required"] is True
    assert client.post("/research/observations", headers=headers, json={"event_id":"00000000-0000-0000-0000-000000000000","screening_id":"SCR-DEMO-01","eye":"OD","reason":"QUALITY"}).status_code == 403
