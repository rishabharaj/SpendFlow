from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from spendflow.agents.base import AgentPipelineContext
from spendflow.agents.orchestrator import run_expense_pipeline
from spendflow.config import get_settings
from spendflow.database import get_db
from spendflow.models import AuditLog, Expense
from spendflow.schemas import ExpenseOut, ExpenseUpdateIn, ReviewDecisionIn
from spendflow.services.extraction.pipeline import ExtractionResult
from spendflow.services.gst_utils import VALID_GST_SLABS
from spendflow.services.po_matcher import apply_expense_po_billing, reverse_expense_po_billing
from spendflow.services.seed import get_or_create_default_policy

router = APIRouter(prefix="/api/reviews", tags=["reviews"])


@router.get("/queue", response_model=list[ExpenseOut])
def get_review_queue(db: Session = Depends(get_db)) -> list[Expense]:
    stmt = (
        select(Expense)
        .options(selectinload(Expense.checks), selectinload(Expense.logs))
        .where(Expense.status == "NEEDS_REVIEW")
        .order_by(Expense.created_at.desc(), Expense.id.desc())
    )
    return list(db.scalars(stmt).all())


@router.patch("/{expense_id}", response_model=ExpenseOut)
def update_and_revalidate_expense(
    expense_id: int,
    payload: ExpenseUpdateIn,
    db: Session = Depends(get_db),
) -> Expense:
    exp = db.scalar(
        select(Expense)
        .options(selectinload(Expense.checks), selectinload(Expense.logs))
        .where(Expense.id == expense_id)
    )
    if exp is None:
        raise HTTPException(status_code=404, detail="Expense not found")

    fields_set = payload.model_fields_set

    if payload.vendor_name is not None:
        exp.vendor_name = payload.vendor_name.strip()
    if "vendor_gstin" in fields_set:
        exp.vendor_gstin = (payload.vendor_gstin or "").strip().upper() or None
    if "invoice_number" in fields_set:
        exp.invoice_number = (payload.invoice_number or "").strip() or None
    if "invoice_date" in fields_set:
        exp.invoice_date = payload.invoice_date
    if payload.category is not None:
        exp.category = payload.category.strip()
    if payload.subtotal_amount is not None:
        exp.subtotal_amount = payload.subtotal_amount

    components_provided = any(
        k in fields_set for k in ("cgst_amount", "sgst_amount", "igst_amount")
    )
    if components_provided:
        if payload.cgst_amount is not None:
            exp.cgst_amount = payload.cgst_amount
        if payload.sgst_amount is not None:
            exp.sgst_amount = payload.sgst_amount
        if payload.igst_amount is not None:
            exp.igst_amount = payload.igst_amount
        if "tax_amount" not in fields_set:
            exp.tax_amount = (
                Decimal(exp.cgst_amount) + Decimal(exp.sgst_amount) + Decimal(exp.igst_amount)
            ).quantize(Decimal("0.01"))
    if payload.tax_amount is not None:
        exp.tax_amount = payload.tax_amount
        if not components_provided:
            if (
                Decimal(exp.igst_amount) > Decimal("0.00")
                and Decimal(exp.cgst_amount) == Decimal("0.00")
                and Decimal(exp.sgst_amount) == Decimal("0.00")
            ):
                exp.igst_amount = Decimal(exp.tax_amount).quantize(Decimal("0.01"))
            elif (
                Decimal(exp.cgst_amount) > Decimal("0.00")
                or Decimal(exp.sgst_amount) > Decimal("0.00")
            ):
                half = (Decimal(exp.tax_amount) / Decimal("2")).quantize(Decimal("0.01"))
                exp.cgst_amount = half
                exp.sgst_amount = (Decimal(exp.tax_amount) - half).quantize(Decimal("0.01"))

    if "gst_rate_pct" in fields_set:
        exp.gst_rate_pct = payload.gst_rate_pct
    elif any(
        k in fields_set
        for k in (
            "subtotal_amount",
            "cgst_amount",
            "sgst_amount",
            "igst_amount",
            "tax_amount",
            "total_amount",
        )
    ):
        if Decimal(exp.tax_amount) > Decimal("0.00") and Decimal(exp.subtotal_amount) > Decimal("0.00"):
            eff = float((Decimal(exp.tax_amount) / Decimal(exp.subtotal_amount)) * Decimal("100"))
            nearest = min(VALID_GST_SLABS, key=lambda s: abs(s - eff))
            exp.gst_rate_pct = nearest if abs(nearest - eff) <= 1.5 else round(eff, 2)
        elif Decimal(exp.tax_amount) == Decimal("0.00"):
            exp.gst_rate_pct = 0.0 if exp.gst_rate_pct is not None else None

    if payload.total_amount is not None:
        exp.total_amount = payload.total_amount
    if "po_number" in fields_set:
        exp.po_number = (payload.po_number or "").strip().upper() or None

    # Reverse any prior PO billing from this expense so re-validation sees true remaining balance
    reverse_expense_po_billing(db, exp)

    db.add(
        AuditLog(
            expense_id=exp.id,
            actor=payload.reviewer_name,
            actor_role="MANAGER",
            action="MANAGER_EDITED_FIELDS",
            details="Manager edited invoice fields and triggered 3-agent re-validation",
        )
    )
    db.flush()

    try:
        line_items = json.loads(exp.line_items_json or "[]")
        if not isinstance(line_items, list):
            line_items = []
    except json.JSONDecodeError:
        line_items = []

    pre_extracted = ExtractionResult(
        file_name=exp.file_name,
        file_path=exp.file_path,
        preview_image_path=exp.preview_image_path,
        file_hash=exp.file_hash,
        extraction_method=exp.extraction_method,
        ocr_confidence=exp.ocr_confidence,
        raw_ocr_text=exp.raw_ocr_text,
        vendor_name=exp.vendor_name,
        vendor_gstin=exp.vendor_gstin,
        invoice_number=exp.invoice_number,
        invoice_date=exp.invoice_date,
        po_number=exp.po_number,
        category=exp.category,
        category_confidence=exp.category_confidence,
        category_source="manager_edited",
        currency=exp.currency,
        subtotal_amount=Decimal(exp.subtotal_amount),
        cgst_amount=Decimal(exp.cgst_amount),
        sgst_amount=Decimal(exp.sgst_amount),
        igst_amount=Decimal(exp.igst_amount),
        tax_amount=Decimal(exp.tax_amount),
        gst_rate_pct=exp.gst_rate_pct,
        total_amount=Decimal(exp.total_amount),
        line_items=line_items,
    )

    policy = get_or_create_default_policy(db)
    ctx = AgentPipelineContext(
        db=db,
        settings=get_settings(),
        policy=policy,
        submitted_by=exp.submitted_by,
        existing_expense=exp,
        extraction=pre_extracted,
    )
    run_expense_pipeline(ctx)

    refreshed = db.scalar(
        select(Expense)
        .options(selectinload(Expense.checks), selectinload(Expense.logs))
        .where(Expense.id == exp.id)
    )
    if refreshed is None:
        raise HTTPException(status_code=404, detail="Expense not found after update")
    return refreshed


@router.post("/{expense_id}/approve", response_model=ExpenseOut)
def approve_expense(
    expense_id: int,
    payload: ReviewDecisionIn,
    db: Session = Depends(get_db),
) -> Expense:
    exp = db.scalar(
        select(Expense)
        .options(selectinload(Expense.checks), selectinload(Expense.logs))
        .where(Expense.id == expense_id)
    )
    if exp is None:
        raise HTTPException(status_code=404, detail="Expense not found")
    if exp.status not in ("NEEDS_REVIEW", "REJECTED"):
        raise HTTPException(
            status_code=400,
            detail=f"Expense is already '{exp.status}'",
        )

    exp.status = "APPROVED"
    exp.reviewer_name = payload.reviewer_name
    exp.reviewer_notes = payload.notes.strip() or "Approved after manager review."
    exp.reviewed_at = datetime.now(UTC)
    exp.decision_summary = f"Approved by {payload.reviewer_name}: {exp.reviewer_notes}"

    if exp.po_number and exp.po_match_status == "MATCHED":
        apply_expense_po_billing(db, exp, exp.po_number, Decimal(exp.total_amount))
    else:
        reverse_expense_po_billing(db, exp)

    db.add(
        AuditLog(
            expense_id=exp.id,
            actor=payload.reviewer_name,
            actor_role="MANAGER",
            action="MANAGER_APPROVED",
            details=exp.reviewer_notes,
        )
    )
    db.commit()
    db.refresh(exp)
    refreshed = db.scalar(
        select(Expense)
        .options(selectinload(Expense.checks), selectinload(Expense.logs))
        .where(Expense.id == exp.id)
    )
    assert refreshed is not None
    return refreshed


@router.post("/{expense_id}/reject", response_model=ExpenseOut)
def reject_expense(
    expense_id: int,
    payload: ReviewDecisionIn,
    db: Session = Depends(get_db),
) -> Expense:
    exp = db.scalar(
        select(Expense)
        .options(selectinload(Expense.checks), selectinload(Expense.logs))
        .where(Expense.id == expense_id)
    )
    if exp is None:
        raise HTTPException(status_code=404, detail="Expense not found")
    if exp.status == "REJECTED":
        raise HTTPException(status_code=400, detail="Expense is already REJECTED")

    exp.status = "REJECTED"
    exp.reviewer_name = payload.reviewer_name
    exp.reviewer_notes = payload.notes.strip() or "Rejected during manager review."
    exp.reviewed_at = datetime.now(UTC)
    exp.decision_summary = f"Rejected by {payload.reviewer_name}: {exp.reviewer_notes}"
    reverse_expense_po_billing(db, exp)

    db.add(
        AuditLog(
            expense_id=exp.id,
            actor=payload.reviewer_name,
            actor_role="MANAGER",
            action="MANAGER_REJECTED",
            details=exp.reviewer_notes,
        )
    )
    db.commit()
    refreshed = db.scalar(
        select(Expense)
        .options(selectinload(Expense.checks), selectinload(Expense.logs))
        .where(Expense.id == exp.id)
    )
    assert refreshed is not None
    return refreshed
