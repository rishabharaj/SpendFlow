from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from difflib import SequenceMatcher
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from spendflow.models import Expense, PurchaseOrder


@dataclass(frozen=True)
class POMatchResult:
    status: str  # PASS | FAIL
    po_match_status: str  # MATCHED | MISMATCH | NOT_REQUIRED | MISSING_PO
    message: str
    po_id: int | None = None
    matched_po_number: str | None = None
    details: dict[str, Any] | None = None


def _norm_vendor(val: str | None) -> str:
    cleaned = re.sub(r"\b(pvt|ltd|private|limited|llp|inc|corp|india|technologies|solutions)\b", "", (val or "").lower())
    return re.sub(r"[^a-z0-9]", "", cleaned)


def _vendors_compatible(
    inv_vendor: str,
    po_vendor: str,
    inv_gstin: str | None,
    po_gstin: str | None,
) -> tuple[bool, float]:
    if inv_gstin and po_gstin:
        if inv_gstin.strip().upper() == po_gstin.strip().upper():
            return True, 1.0
        return False, 0.0
    a = _norm_vendor(inv_vendor)
    b = _norm_vendor(po_vendor)
    if not a or not b:
        return False, 0.0
    if a in b or b in a:
        return True, 0.92
    sim = SequenceMatcher(None, a, b).ratio()
    return sim >= 0.68, round(sim, 3)


def match_purchase_order(
    db: Session,
    *,
    po_number: str | None,
    vendor_name: str,
    vendor_gstin: str | None,
    total_amount: Decimal,
    po_required_above_amount: Decimal = Decimal("10000.00"),
) -> POMatchResult:
    cleaned_po = (po_number or "").strip().upper()

    if not cleaned_po:
        if total_amount > po_required_above_amount:
            return POMatchResult(
                status="FAIL",
                po_match_status="MISSING_PO",
                message=(
                    f"Purchase Order is required for invoices above ₹{po_required_above_amount:,.2f} "
                    f"(invoice ₹{total_amount:,.2f})"
                ),
                details={"po_required_above": float(po_required_above_amount)},
            )
        return POMatchResult(
            status="PASS",
            po_match_status="NOT_REQUIRED",
            message=f"PO not required for expenses ≤ ₹{po_required_above_amount:,.2f}",
            details={"po_required_above": float(po_required_above_amount)},
        )

    po = db.scalar(select(PurchaseOrder).where(PurchaseOrder.po_number == cleaned_po))
    if po is None:
        return POMatchResult(
            status="FAIL",
            po_match_status="MISMATCH",
            message=f"Referenced PO '{cleaned_po}' does not exist in ERP Purchase Orders",
            details={"po_number": cleaned_po},
        )

    if po.status.upper() != "OPEN":
        return POMatchResult(
            status="FAIL",
            po_match_status="MISMATCH",
            message=f"PO '{cleaned_po}' is '{po.status}' (must be OPEN)",
            po_id=po.id,
            matched_po_number=po.po_number,
            details={"po_status": po.status},
        )

    vendor_ok, vendor_sim = _vendors_compatible(
        vendor_name,
        po.vendor_name,
        vendor_gstin,
        po.vendor_gstin,
    )
    if not vendor_ok:
        return POMatchResult(
            status="FAIL",
            po_match_status="MISMATCH",
            message=(
                f"PO '{cleaned_po}' vendor mismatch: invoice '{vendor_name}' vs PO '{po.vendor_name}'"
            ),
            po_id=po.id,
            matched_po_number=po.po_number,
            details={"invoice_vendor": vendor_name, "po_vendor": po.vendor_name, "similarity": vendor_sim},
        )

    remaining = Decimal(po.total_amount) - Decimal(po.billed_amount)
    tolerance_factor = Decimal(str(1.0 + (po.tolerance_pct / 100.0)))
    max_allowed = (remaining * tolerance_factor).quantize(Decimal("0.01"))

    if total_amount > max_allowed:
        return POMatchResult(
            status="FAIL",
            po_match_status="MISMATCH",
            message=(
                f"Invoice ₹{total_amount:,.2f} exceeds remaining balance of PO '{cleaned_po}' "
                f"(₹{remaining:,.2f} remaining, max ₹{max_allowed:,.2f} with {po.tolerance_pct:.1f}% tolerance)"
            ),
            po_id=po.id,
            matched_po_number=po.po_number,
            details={
                "remaining_amount": float(remaining),
                "max_allowed": float(max_allowed),
                "invoice_total": float(total_amount),
            },
        )

    return POMatchResult(
        status="PASS",
        po_match_status="MATCHED",
        message=(
            f"2-Way PO Match verified against {po.po_number} ({po.vendor_name}, "
            f"remaining ₹{remaining:,.2f})"
        ),
        po_id=po.id,
        matched_po_number=po.po_number,
        details={
            "po_number": po.po_number,
            "po_vendor": po.vendor_name,
            "remaining_before": float(remaining),
            "vendor_similarity": vendor_sim,
        },
    )


def reverse_expense_po_billing(db: Session, expense: Expense) -> None:
    """Idempotently reverse any PO billed_amount previously credited by this expense."""
    billed_po = (expense.billed_po_number or "").strip().upper()
    billed_amt = Decimal(expense.billed_po_amount or Decimal("0.00")).quantize(Decimal("0.01"))
    if billed_po and billed_amt > Decimal("0.00"):
        po = db.scalar(select(PurchaseOrder).where(PurchaseOrder.po_number == billed_po))
        if po is not None:
            new_billed = (Decimal(po.billed_amount) - billed_amt).quantize(Decimal("0.01"))
            po.billed_amount = max(Decimal("0.00"), new_billed)
    expense.billed_po_number = None
    expense.billed_po_amount = Decimal("0.00")


def apply_expense_po_billing(
    db: Session,
    expense: Expense,
    po_number: str,
    amount: Decimal,
) -> Decimal | None:
    """Idempotently bill a PO for an approved/auto-approved expense, preventing double-billing."""
    reverse_expense_po_billing(db, expense)
    clean_po = po_number.strip().upper()
    amt = Decimal(amount).quantize(Decimal("0.01"))
    if not clean_po or amt <= Decimal("0.00"):
        return None
    po = db.scalar(select(PurchaseOrder).where(PurchaseOrder.po_number == clean_po))
    if po is None:
        return None
    po.billed_amount = (Decimal(po.billed_amount) + amt).quantize(Decimal("0.01"))
    expense.billed_po_number = po.po_number
    expense.billed_po_amount = amt
    return po.billed_amount
