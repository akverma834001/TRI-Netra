"""Explicit research mode route policy and bounded login throttling.

Single trusted research organization, not a multi-tenant healthcare authorization system.
"""
from collections import OrderedDict, deque
from threading import Lock
from time import monotonic
from .database import Patient, ScreeningSession, EyeImage

DEMO_PATIENTS = {f"PAT-DEMO-{n:02d}" for n in range(1, 11)}
DEMO_SCREENINGS = {f"SCR-DEMO-{n:02d}" for n in range(1, 11)}
DEMO_IMAGES = {f"IMG-DEMO-{n:02d}-{eye}" for n in range(1, 11) for eye in ("OD", "OS")}

def ensure_demo_database(db):
    for model, allowed in ((Patient, DEMO_PATIENTS), (ScreeningSession, DEMO_SCREENINGS), (EyeImage, DEMO_IMAGES)):
        if db.query(model.id).filter(~model.id.in_(allowed)).first():
            raise RuntimeError("Public demo refused to start with non-demo patient, screening or image records")

def role_allows(role, method, path):
    path = path.rstrip("/") or "/"
    if path.startswith("/demo/") and method not in {"GET", "HEAD"}:
        return False
    if path.startswith("/training/"):
        return role in {"ml_admin", "ophthalmologist"}
    if path.startswith("/audit/"):
        return role in {"sysadmin", "district_admin"}
    if path.startswith("/reviews/"):
        return role == "ophthalmologist"
    if path.startswith("/validation/"):
        return role in {"ml_admin", "ophthalmologist", "district_admin"}
    if path.startswith("/simulation/"):
        return role in {"sysadmin", "district_admin"}
    if path.startswith("/devices") and method not in {"GET", "HEAD"}:
        return role == "sysadmin"
    if path.startswith(("/patients", "/screenings", "/realtime", "/ai/", "/storage/", "/referrals", "/telemedicine", "/research/screenings")):
        return role in {"phc_operator", "ophthalmologist", "district_admin"} or (
            role == "ml_admin" and method in {"GET", "HEAD"} and path.startswith(("/screenings", "/research/screenings"))
        )
    if path.startswith("/sync/"):
        return role in {"phc_operator", "sysadmin", "district_admin"}
    return True

class LoginThrottle:
    def __init__(self, limit=10, window=60, max_keys=1024):
        self.limit, self.window, self.max_keys = limit, window, max_keys
        self.times = OrderedDict()
        self.lock = Lock()
    def allow(self, key):
        now = monotonic()
        with self.lock:
            events = self.times.get(key)
            if events is None:
                if len(self.times) >= self.max_keys:
                    self.times.popitem(last=False)
                events = self.times[key] = deque()
            self.times.move_to_end(key)
            while events and now - events[0] >= self.window:
                events.popleft()
            if len(events) >= self.limit:
                return False
            events.append(now)
            return True
