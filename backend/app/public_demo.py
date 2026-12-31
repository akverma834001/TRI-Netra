"""Hosted portfolio demo boundary. Local/private operation remains unchanged."""
import os
import re
import asyncio
import time
from collections import deque
from starlette.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

PUBLIC_DEMO = os.environ.get("TRINETRA_PUBLIC_DEMO") == "1"
DEMO_SCREENING = r"SCR-DEMO-(?:0[1-9]|10)"
DEMO_IMAGE = r"IMG-DEMO-(?:0[1-9]|10)-(?:OD|OS)"

def allowed_demo_request(method: str, path: str) -> bool:
    if method in {"GET", "HEAD", "OPTIONS"}:
        if path.startswith("/storage/"):
            return bool(re.fullmatch(
                rf"/storage/(?:original/case_(?:a_normal|b_mild_dr|c_moderate_dr|d_severe_dr|e_pdr|f_macular_risk|g_poor_image|h_uncertainty|i_ood|j_other_abnormality)_(?:od|os)\.jpg|processed/{DEMO_IMAGE}_enhanced\.jpg|masks/{DEMO_IMAGE}_(?:vessels|lesions)\.png|heatmaps/{DEMO_IMAGE}_(?:gradcam|illum)\.jpg)",
                path,
            ))
        return path != "/patients/lookup"
    if method == "POST":
        if path in {"/auth/switch-role", "/simulation/network", "/simulation/operational", "/sync/trigger", "/research/observations"}:
            return True
        return bool(re.fullmatch(rf"/(?:reviews|referrals/generate|sync/enqueue|ai/analyze-screening)/{DEMO_SCREENING}|/ai/analyze-image/{DEMO_IMAGE}", path))
    if method == "PATCH":
        return bool(re.fullmatch(r"/referrals/REF-2026-[A-F0-9]{6}/status", path))
    return False

class PublicDemoMiddleware(BaseHTTPMiddleware):
    def __init__(self, app):
        super().__init__(app)
        self.write_lock = asyncio.Lock()
        self.write_times = deque()

    async def dispatch(self, request, call_next):
        if PUBLIC_DEMO and not allowed_demo_request(request.method, request.url.path.rstrip("/") or "/"):
            return JSONResponse(status_code=403, content={"detail": "Hosted research demo only. Use the local installation for patient registration, uploads, and real-data workflows."})
        if not PUBLIC_DEMO or request.method in {"GET", "HEAD", "OPTIONS"}:
            return await call_next(request)
        # The one shared synthetic database and model may only be mutated by one request at a time.
        now = time.monotonic()
        while self.write_times and now - self.write_times[0] > 60:
            self.write_times.popleft()
        if self.write_lock.locked() or len(self.write_times) >= 40:
            return JSONResponse(status_code=429, content={"detail": "Demo is busy; retry shortly."})
        length = request.headers.get("content-length")
        if length is not None and (not length.isdigit() or int(length) > 16384):
            return JSONResponse(status_code=413, content={"detail": "Demo request is too large."})
        async with self.write_lock:
            self.write_times.append(now)
            return await call_next(request)
