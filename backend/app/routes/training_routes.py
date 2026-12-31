import json
from datetime import datetime
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from ..database import get_db, ModelRegistryEntry, AuditLog, User, ScreeningSession
from ..auth import get_current_user
from ..config import DATASETS_DIR, settings
from ..public_demo import PUBLIC_DEMO

router = APIRouter(prefix="/training", tags=["AI Training & Model Center"])

# Dataset references are not evidence of a download, import, or model training.
@router.get("/datasets")
def list_datasets():
    return [
        {"id": "DS-IDRID", "name": "IDRiD", "status": "REFERENCE_ONLY"},
        {"id": "DS-MESSIDOR2", "name": "Messidor-2", "status": "REFERENCE_ONLY"},
        {"id": "DS-TRINETRA-DEMO", "name": "Generated synthetic demonstration cases",
         "image_count": 20, "status": "SYNTHETIC_REFERENCE_ONLY"}
    ]


@router.get("/experiments")
def list_experiments():
    # No verified experiment artifacts are bundled with this repository.
    return []


@router.get("/models")
def list_models():
    from ..ai.models import model_provenance
    return [{"model_name": "TrinetraNet-v1.0", "version": "1.0.0-neuro-symbolic",
             "architecture": "ResConv + 12-D BioMLP Fusion", "trained_at": None,
             "metrics": None, "clinical_validation": "NOT_VALIDATED",
             "active": True, **model_provenance()}]


@router.post("/flag-active-learning/{screening_id}")
def flag_case_for_active_learning(
    screening_id: str,
    reason: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Flags a challenging or borderline case for research dataset de-identification and future training."""
    if settings.AUTH_REQUIRED and current_user.role not in {"ophthalmologist", "ml_admin"}:
        raise HTTPException(status_code=403, detail="Research or specialist role required")
    if not db.get(ScreeningSession, screening_id):
        raise HTTPException(status_code=404, detail="Screening not found")
    if not reason.strip() or len(reason) > 250:
        raise HTTPException(status_code=400, detail="Provide a short research reason")
    audit = AuditLog(
        user_id=str(current_user.id),
        username=current_user.username,
        role=current_user.role,
        action="ACTIVE_LEARNING_FLAG",
        target_type="screening",
        target_id=screening_id,
        metadata_json=json.dumps({"reason": reason, "flagged_by": current_user.full_name})
    )
    db.add(audit)
    db.commit()
    return {"message": "Case safely flagged for governance review and active learning curation."}

@router.get("/curation-queue")
def list_curation_queue(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    if PUBLIC_DEMO:
        return []
    if settings.AUTH_REQUIRED and current_user.role not in {"ophthalmologist", "ml_admin"}:
        raise HTTPException(status_code=403, detail="Research or specialist role required")
    flags = db.query(AuditLog).filter(AuditLog.action == "ACTIVE_LEARNING_FLAG").order_by(AuditLog.created_at.desc()).limit(50).all()
    # No patient identifiers, images or free-text reviewer notes are exported.
    return [{"screening_id": f.target_id, "flagged_at": f.created_at.isoformat(), "status": "PENDING_GOVERNANCE_REVIEW"} for f in flags]
