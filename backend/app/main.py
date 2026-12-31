import os
import sys
from time import perf_counter
from pathlib import Path

# Add backend directory to sys.path so app modules can be imported anywhere
BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse

from .config import settings, STORAGE_DIR
from .public_demo import PUBLIC_DEMO, PublicDemoMiddleware
from .database import init_db, SessionLocal, Patient, User
from .auth import seed_users, decode_access_token
from .demo_cases import seed_demo_cases
from .security_policy import ensure_demo_database, role_allows, LoginThrottle
from .operations import record_request
from .ai.models import model_provenance

# Import Routers
from .routes import (
    auth_routes,
    patient_routes,
    screening_routes,
    workflow_routes,
    demo_routes,
    ai_routes,
    review_routes,
    referral_routes,
    telemedicine_routes,
    sync_routes,
    simulation_routes,
    training_routes,
    validation_routes,
    device_routes,
    audit_routes,
    realtime_routes,
    research_routes
)

app = FastAPI(
    title=settings.PROJECT_NAME,
    description="Distributed, Explainable Retinal Screening & Telemedicine Operational Engine",
    version=settings.VERSION,
    docs_url="/docs",
    redoc_url="/redoc"
)

if PUBLIC_DEMO:
    app.add_middleware(PublicDemoMiddleware)

@app.middleware("http")
async def telemetry(request: Request, call_next):
    start = perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        record_request(500, perf_counter() - start)
        raise
    record_request(response.status_code, perf_counter() - start)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response

if settings.AUTH_REQUIRED:
    login_throttle = LoginThrottle()
    @app.middleware("http")
    async def require_research_token(request: Request, call_next):
        path = request.url.path.rstrip("/") or "/"
        if path == "/auth/login" and request.method == "POST":
            if not login_throttle.allow(request.client.host if request.client else "unknown"):
                return JSONResponse(status_code=429, content={"detail": "Too many login attempts; retry in one minute"}, headers={"Retry-After": "60", "Cache-Control": "no-store"})
        if request.method == "OPTIONS" or path in {"/health", "/auth/login", "/docs", "/redoc", "/openapi.json", "/"} or path.startswith("/assets/"):
            return await call_next(request)
        header = request.headers.get("authorization", "")
        token = header[7:] if header.lower().startswith("bearer ") else ""
        payload = decode_access_token(token) if token else None
        if not payload or not payload.get("sub"):
            return JSONResponse(status_code=401, content={"detail": "A research API token is required"})
        with SessionLocal() as db:
            account = db.query(User).filter(User.username == payload["sub"]).first()
            if account is None or account.role != payload.get("role"):
                return JSONResponse(status_code=401, content={"detail": "Unknown research account"})
            if not role_allows(account.role, request.method, path):
                return JSONResponse(status_code=403, content={"detail": "Role is not authorized for this operation"}, headers={"Cache-Control": "no-store"})
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response


# CORS Middleware - allows frontend from Vercel, Render, or localhost
cors_origins_env = os.environ.get("CORS_ORIGINS", "*")
allowed_origins = [orig.strip() for orig in cors_origins_env.split(",") if orig.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins if allowed_origins else ["*"],
    allow_credentials="*" not in allowed_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount Static Storage Directory for retinal image and mask serving
for media_kind in ("original", "processed", "masks", "heatmaps", "reports"):
    app.mount(f"/storage/{media_kind}", StaticFiles(directory=str(STORAGE_DIR / media_kind)), name=f"storage-{media_kind}")

# Include Modular Routers
app.include_router(auth_routes.router)
app.include_router(patient_routes.router)
app.include_router(screening_routes.router)
app.include_router(workflow_routes.router)
app.include_router(demo_routes.router)
app.include_router(ai_routes.router)
app.include_router(review_routes.router)
app.include_router(referral_routes.router)
app.include_router(telemedicine_routes.router)
app.include_router(sync_routes.router)
app.include_router(simulation_routes.router)
app.include_router(training_routes.router)
app.include_router(validation_routes.router)
app.include_router(device_routes.router)
app.include_router(audit_routes.router)
app.include_router(realtime_routes.router)
app.include_router(research_routes.router)

@app.on_event("startup")
def on_startup():
    if PUBLIC_DEMO:
        import cv2
        import torch
        cv2.setNumThreads(1)
        torch.set_num_threads(1)
    print(f"[*] Initializing {settings.PROJECT_NAME} database...")
    init_db()
    db = SessionLocal()
    try:
        if PUBLIC_DEMO:
            ensure_demo_database(db)
        print("[*] Seeding default RBAC users...")
        seed_users(db)
        
        # Check if demo cases exist; if not, stage benchmark demo cases so prototype is immediately operational
        demo_count = db.query(Patient).filter(Patient.id.like("PAT-DEMO-%")).count()
        if demo_count == 0:
            print("[*] Staging benchmark clinical demonstration cases...")
            seed_demo_cases(db)
            print("[*] Clinical demo cases staged successfully.")
        else:
            print(f"[*] Clinical demo cases ready: {demo_count} cases staged.")
            
        print("[*] Project Trinetra Backend Ready.")
    finally:
        db.close()

@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "public_demo": PUBLIC_DEMO,
        "auth_required": settings.AUTH_REQUIRED,
        "data_scope": "synthetic demonstration only" if PUBLIC_DEMO else "local prototype",
        "project": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "model": model_provenance(),
        "persistent_data_configured": bool(os.environ.get("TRINETRA_DATA_DIR") or os.environ.get("TRINETRA_DATABASE_URL")),
        "database_engine": "postgresql" if settings.DATABASE_URL.startswith("postgresql") else "sqlite",
        "benchmark_scope": "PUBLIC_BENCHMARK_RESEARCH",
        "disclaimer": settings.DISCLAIMER,
        "engine_architecture": "SEE (Optical Gatekeeper) • UNDERSTAND (Anatomy & Neuro-Symbolic AI) • ACT (Review & Telemedicine)"
    }

# Unified Fullstack Serving: Check for built frontend in dist directory
FRONTEND_DIST = (BACKEND_DIR.parent / "frontend" / "dist").resolve()
if not FRONTEND_DIST.exists():
    alt_dist = Path("frontend/dist").resolve()
    if alt_dist.exists():
        FRONTEND_DIST = alt_dist

if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

    @app.get("/{full_path:path}")
    async def serve_spa_frontend(full_path: str):
        # Don't intercept API or docs routes
        if full_path.startswith(("docs", "redoc", "openapi.json")):
            return {"detail": "Not Found"}
        target_file = (FRONTEND_DIST / full_path).resolve()
        if not target_file.is_relative_to(FRONTEND_DIST):
            return JSONResponse(status_code=404, content={"detail": "Not found"})
        if full_path and target_file.exists() and target_file.is_file():
            return FileResponse(target_file)
        index_file = FRONTEND_DIST / "index.html"
        if index_file.exists():
            return FileResponse(index_file)
        return {"detail": "Frontend index.html not found"}

if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", 8000))
    uvicorn.run("backend.app.main:app", host="0.0.0.0", port=port, reload=False)
