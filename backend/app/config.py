import os
import secrets
from .public_demo import PUBLIC_DEMO
from pathlib import Path
from dataclasses import dataclass

BASE_DIR = Path(__file__).resolve().parent.parent
# A private data root can be mounted as a Railway volume later. Keep the
# database outside all publicly served media directories.
DATA_DIR = Path(os.environ["TRINETRA_DATA_DIR"]).expanduser().resolve() if os.environ.get("TRINETRA_DATA_DIR") else BASE_DIR
STORAGE_DIR = DATA_DIR / "storage"
ORIGINAL_IMG_DIR = STORAGE_DIR / "original"
PROCESSED_IMG_DIR = STORAGE_DIR / "processed"
MASKS_DIR = STORAGE_DIR / "masks"
HEATMAPS_DIR = STORAGE_DIR / "heatmaps"
REPORTS_DIR = STORAGE_DIR / "reports"
MODELS_DIR = STORAGE_DIR / "models"
DATASETS_DIR = STORAGE_DIR / "datasets"

for d in [STORAGE_DIR, ORIGINAL_IMG_DIR, PROCESSED_IMG_DIR, MASKS_DIR, HEATMAPS_DIR, REPORTS_DIR, MODELS_DIR, DATASETS_DIR]:
    d.mkdir(parents=True, exist_ok=True)

class Settings:
    PROJECT_NAME: str = "Project Trinetra (त्रिनेत्र)"
    VERSION: str = "3.1.0-research"
    DISCLAIMER: str = "Research / Demonstration Prototype — Not a Clinically Validated Diagnostic Device"
    
    # Database
    DATABASE_URL: str = os.environ.get("TRINETRA_DATABASE_URL") or f"sqlite:///{DATA_DIR}/trinetra.db"
    AUTH_REQUIRED: bool = os.environ.get("TRINETRA_REQUIRE_AUTH") == "1" and not PUBLIC_DEMO
    
    # Eye 1: Optical Gatekeeper thresholds
    DEFAULT_FOCUS_THRESHOLD: float = 110.0      # Laplacian variance threshold
    DEFAULT_ILLUM_STD_MAX: float = 18.0        # Max allowed std dev across 8x8 L* grid
    DEFAULT_FOV_MIN_RATIO: float = 0.35        # Minimum retina area ratio
    
    # Eye 2: AI & Uncertainty thresholds
    MC_DROPOUT_PASSES: int = 10
    MC_DROPOUT_RATE: float = 0.20
    OOD_THRESHOLD: float = 4.20                # Mahalanobis distance cutoff
    CALIBRATION_TEMPERATURE: float = 1.15
    
    # Referral Rules Engine
    MACULAR_RISK_DIST_CUTOFF: float = 1.0      # Hard exudates within 1 Disc Diameter from fovea
    ROUTINE_DR_MAX_GRADE: int = 0              # Grade 0 -> Routine
    PRIORITY_DR_MAX_GRADE: int = 1             # Grade 1 -> Priority (e.g. 6-12 mo follow-up)
    URGENT_DR_MAX_GRADE: int = 2               # Grade 2-3 -> Urgent specialist evaluation
    # Grade 4 or PDR evidence or Macular risk -> Emergency / Immediate escalation
    
    # Secret Key for prototype session tokens
    SECRET_KEY: str = os.environ.get("TRINETRA_SECRET_KEY") or secrets.token_urlsafe(48)
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 if AUTH_REQUIRED else 60 * 24

settings = Settings()
if os.environ.get("TRINETRA_DATABASE_URL"):
    if PUBLIC_DEMO or not settings.AUTH_REQUIRED:
        raise RuntimeError("An external database requires authenticated private research mode")
    if not settings.DATABASE_URL.startswith("postgresql+psycopg://"):
        raise RuntimeError("Use a postgresql+psycopg:// URL for an optional external database")



def resolve_storage_path(url: str) -> Path:
    """Translate a stored media URL to the configured root without traversal."""
    if not url.startswith("/storage/"):
        raise ValueError("Invalid storage path")
    target = (STORAGE_DIR / url[len("/storage/"):]).resolve()
    if not target.is_relative_to(STORAGE_DIR.resolve()):
        raise ValueError("Invalid storage path")
    return target
