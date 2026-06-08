from __future__ import annotations

import json

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from spendflow.database import get_db
from spendflow.models import PolicyConfig
from spendflow.schemas import PolicyConfigOut, PolicyConfigUpdateIn
from spendflow.services.seed import get_or_create_default_policy

router = APIRouter(prefix="/api/policies", tags=["policies"])


def _to_out(pol: PolicyConfig) -> PolicyConfigOut:
    return PolicyConfigOut(
        auto_approve_max_amount=pol.auto_approve_max_amount,
        po_required_above_amount=pol.po_required_above_amount,
        gstin_required_above_amount=pol.gstin_required_above_amount,
        max_receipt_age_days=pol.max_receipt_age_days,
        min_ocr_confidence=pol.min_ocr_confidence,
        allow_weekend_expenses=pol.allow_weekend_expenses,
        restricted_keywords=pol.get_restricted_keywords(),
        category_limits=pol.get_category_limits(),
    )


@router.get("", response_model=PolicyConfigOut)
def get_policy_config(db: Session = Depends(get_db)) -> PolicyConfigOut:
    pol = get_or_create_default_policy(db)
    return _to_out(pol)


@router.put("", response_model=PolicyConfigOut)
def update_policy_config(
    payload: PolicyConfigUpdateIn,
    db: Session = Depends(get_db),
) -> PolicyConfigOut:
    pol = get_or_create_default_policy(db)
    if payload.auto_approve_max_amount is not None:
        pol.auto_approve_max_amount = payload.auto_approve_max_amount
    if payload.po_required_above_amount is not None:
        pol.po_required_above_amount = payload.po_required_above_amount
    if payload.gstin_required_above_amount is not None:
        pol.gstin_required_above_amount = payload.gstin_required_above_amount
    if payload.max_receipt_age_days is not None:
        pol.max_receipt_age_days = payload.max_receipt_age_days
    if payload.min_ocr_confidence is not None:
        pol.min_ocr_confidence = payload.min_ocr_confidence
    if payload.allow_weekend_expenses is not None:
        pol.allow_weekend_expenses = payload.allow_weekend_expenses
    if payload.restricted_keywords is not None:
        pol.restricted_keywords_json = json.dumps(
            [kw.strip().lower() for kw in payload.restricted_keywords if kw.strip()]
        )
    if payload.category_limits is not None:
        pol.category_limits_json = json.dumps(payload.category_limits)

    db.commit()
    db.refresh(pol)
    return _to_out(pol)
