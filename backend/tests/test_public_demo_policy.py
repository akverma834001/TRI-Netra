from backend.app.public_demo import allowed_demo_request

def test_public_demo_allows_synthetic_workflows():
    for method, path in [
        ("GET", "/health"), ("GET", "/screenings/SCR-DEMO-03"),
        ("POST", "/auth/switch-role"), ("POST", "/sync/trigger"),
        ("POST", "/simulation/operational"), ("POST", "/reviews/SCR-DEMO-03"),
        ("POST", "/referrals/generate/SCR-DEMO-03"),
        ("POST", "/ai/analyze-image/IMG-DEMO-03-OD")
    ]:
        assert allowed_demo_request(method, path)

def test_public_demo_blocks_sensitive_and_destructive_paths():
    for method, path in [
        ("POST", "/patients"), ("PUT", "/patients/PAT-DEMO-03"),
        ("POST", "/screenings"), ("GET", "/patients/lookup"),
        ("POST", "/screenings/SCR-DEMO-03/upload-eye"),
        ("POST", "/realtime/auto-capture"), ("POST", "/demo/clear"),
        ("POST", "/reviews/SCR-2026-ABC123"), ("DELETE", "/patients/PAT-DEMO-03"),
    ]:
        assert not allowed_demo_request(method, path)
