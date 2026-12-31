from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from ..database import AIResult, get_db
from ..ai.synthetic_validation import REFERENCE_GRADES, summarize_predictions

router = APIRouter(prefix="/validation", tags=["Synthetic Evaluation & Error Analysis"])


def get_report(db: Session):
    results = db.query(AIResult).filter(AIResult.eye_image_id.in_(REFERENCE_GRADES)).all()
    return summarize_predictions({
        result.eye_image_id: {
            "grade": result.predicted_grade,
            "confidence": result.confidence,
            "uncertainty": result.epistemic_uncertainty,
        }
        for result in results
    })


@router.get("/metrics")
def get_validation_metrics(db: Session = Depends(get_db)):
    return get_report(db)


@router.get("/error-analysis")
def get_error_analysis_cases(db: Session = Depends(get_db)):
    return get_report(db)["errors"]
