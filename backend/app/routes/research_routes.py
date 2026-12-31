"""Research engineering endpoints. Never supply a new clinical diagnosis."""
import json
from pathlib import Path
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..auth import get_current_user
from ..config import settings
from ..database import ResearchObservation, ScreeningSession, User, get_db
from ..public_demo import PUBLIC_DEMO
from ..ai.models import model_provenance
from ..operations import operational_snapshot

router = APIRouter(prefix="/research", tags=["TRI-Netra Research Lab"])


@router.get("/status")
def research_status(db: Session = Depends(get_db)):
    path = Path(__file__).resolve().parents[1] / "research_smoke_result.json"
    smoke = json.loads(path.read_text()) if path.is_file() else None
    benchmark_path = path.with_name("research_benchmark_card.json")
    benchmark = json.loads(benchmark_path.read_text()) if benchmark_path.is_file() else None
    upgrade_path = path.with_name("research_accuracy_card.json")
    upgrade = json.loads(upgrade_path.read_text()) if upgrade_path.is_file() else None
    highres_path = path.with_name("research_highres_card.json")
    highres = json.loads(highres_path.read_text()) if highres_path.is_file() else None
    fdr_path = path.with_name("research_fdr26_plan.json")
    fdr = json.loads(fdr_path.read_text()) if fdr_path.is_file() else None
    return {
        "version": settings.VERSION,
        "public_demo": PUBLIC_DEMO,
        "clinical_validation": "NOT_VALIDATED",
        "screening_model": model_provenance(),
        "research_model": {"name": "CompactRetinaNet", "runtime": "local CPU / TorchScript",
                           "deployment": "NOT_DEPLOYED_FOR_SCREENING",
                           "tasks": ["dr_grade", "glaucoma", "amd", "hypertensive_retinopathy"],
                           "smoke_test": smoke},
        "real_benchmark": benchmark,
        "accuracy_upgrade": upgrade,
        "highres_benchmark": highres,
        "independent_dataset_plan": fdr,
        "operations": operational_snapshot(),
        "received_synthetic_observations": db.query(ResearchObservation).count(),
        "storage_note": "Persistence depends on the configured data directory and host disk."
    }


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_id: UUID
    screening_id: str
    eye: Literal["OD", "OS"]
    reason: Literal["QUALITY", "UNCERTAINTY", "DISAGREEMENT", "ANNOTATION_REVIEW"]


@router.post("/observations")
def receive_observation(req: Observation, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Idempotent, actual HTTP sync. Only enumerated observations of synthetic cases."""
    if settings.AUTH_REQUIRED and user.role not in {"ophthalmologist", "ml_admin"}:
        raise HTTPException(status_code=403, detail="Research or specialist role required")
    if req.screening_id not in {f"SCR-DEMO-{i:02d}" for i in range(1, 11)}:
        raise HTTPException(status_code=400, detail="Only known synthetic screening IDs are accepted")
    sc = db.get(ScreeningSession, req.screening_id)
    if not sc or not sc.patient_id.startswith("PAT-DEMO-") or not any(i.eye == req.eye for i in sc.images):
        raise HTTPException(status_code=404, detail="Synthetic case/eye not found")
    event = str(req.event_id)
    row = db.get(ResearchObservation, event)
    if row is None:
        row = ResearchObservation(event_id=event, screening_id=req.screening_id, eye=req.eye, reason=req.reason)
        db.add(row)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            row = db.get(ResearchObservation, event)
    if row is None or (row.screening_id, row.eye, row.reason) != (req.screening_id, req.eye, req.reason):
        raise HTTPException(status_code=409, detail="Event ID already belongs to different content")
    return {"event_id": event, "received": True, "received_at": row.received_at.isoformat(),
            "scope": "SYNTHETIC_OBSERVATION_ONLY"}


@router.get("/screenings/{screening_id}/report")
def screening_report(screening_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    sc = db.get(ScreeningSession, screening_id)
    if not sc:
        raise HTTPException(status_code=404, detail="Screening not found")
    if PUBLIC_DEMO and not sc.patient_id.startswith("PAT-DEMO-"):
        raise HTTPException(status_code=404, detail="Screening not found")
    def eye_record(im):
        ai = im.ai_result
        return {"eye": im.eye, "image_id": im.id, "quality": im.quality_status,
                "quality_score": im.quality_score, "original_path": im.original_path,
                "prototype_grade": ai.predicted_grade if ai else None,
                "prototype_confidence": ai.confidence if ai else None,
                "model_version": ai.model_version if ai else None,
                "analysis_status": "WITHHELD" if ai and ai.predicted_grade == "U" else "EXPERIMENTAL" if ai else "MISSING"}
    timeline = []
    for visit in sorted(sc.patient.screenings, key=lambda s: (s.created_at, s.id)):
        timeline.append({"screening_id": visit.id, "created_at": visit.created_at.isoformat(),
                         "eyes": [eye_record(im) for im in visit.images]})
    return {"screening_id": sc.id, "scope": "SYNTHETIC" if sc.patient_id.startswith("PAT-DEMO-") else "LOCAL_RESEARCH",
            "clinical_validation": "NOT_VALIDATED", "report_note": "Prototype research record; not for diagnosis or care decisions.",
            "created_at": sc.created_at.isoformat(), "eyes": [eye_record(im) for im in sc.images],
            "reviews": [{"decision": r.decision, "override_grade": r.override_grade, "reviewed_at": r.reviewed_at.isoformat()}
                        for r in sorted(sc.reviews, key=lambda r: r.reviewed_at)],
            "referrals": [{"status": r.status, "priority": r.priority, "scheduled_date": r.scheduled_date} for r in sc.referrals],
            "timeline": timeline,
            "timeline_note": "Compare the same eye across visits; no quantitative progression or registration is inferred."}
