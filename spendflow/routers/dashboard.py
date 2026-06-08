from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from spendflow.database import get_db
from spendflow.ml.categorizer import get_model_metrics_summary
from spendflow.schemas import DashboardSummaryOut
from spendflow.services.dashboard_service import compute_dashboard_summary

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("/summary", response_model=DashboardSummaryOut)
def get_dashboard_summary(db: Session = Depends(get_db)) -> DashboardSummaryOut:
    return compute_dashboard_summary(db)


@router.get("/ml-status")
def get_ml_model_status() -> dict[str, Any]:
    summary = get_model_metrics_summary()
    return {
        "model_loaded": summary is not None,
        "metrics": summary or {},
    }
