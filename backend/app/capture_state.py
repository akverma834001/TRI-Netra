"""Capture provenance and safe invalidation of derived results."""
from fastapi import HTTPException


def ensure_recapture_allowed(screening):
    if screening.referrals or (screening.reviews and screening.reviews[-1].decision != "REQUEST_RECAPTURE"):
        raise HTTPException(status_code=409, detail="Create a new screening after a finalized review or referral")


def invalidate_capture_analysis(screening, image):
    image.processed_path = None
    image.ai_result = None
    image.biomarkers = None
    screening.bilateral_summary = None
    screening.status = "in_progress"
    screening.overall_disposition = "Pending Review"
    screening.completed_at = None
    screening.workflow_status = "IN_PROGRESS"
    screening.current_step = "RIGHT_EYE_CAPTURE" if image.eye == "OD" else "LEFT_EYE_CAPTURE"
