from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from difflib import SequenceMatcher
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from spendflow.models import Expense


@dataclass(frozen=True)
class DuplicateCheckResult:
    status: str  # PASS | WARN | FAIL
    duplicate_status: str  # CLEAN | DUPLICATE
    message: str
    matched_expense_id: int | None = None
    details: dict[str, Any] | None = None


def _normalize_text(val: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (val or "").strip().lower())


def check_duplicate_expense(
    db: Session,
    *,
    file_hash: str,
    vendor_name: str,
    invoice_number: str | None,
    invoice_date: date | None,
    total_amount: Decimal,
    exclude_expense_id: int | None = None,
) -> DuplicateCheckResult:
    stmt = select(Expense).where(Expense.status != "REJECTED")
    if exclude_expense_id is not None:
        stmt = stmt.where(Expense.id != exclude_expense_id)
    existing = list(db.scalars(stmt).all())

    # 1. Exact SHA-256 hash match
    for exp in existing:
        if file_hash and exp.file_hash == file_hash:
            return DuplicateCheckResult(
                status="FAIL",
                duplicate_status="DUPLICATE",
                message=f"Exact file SHA-256 duplicate of Expense #{exp.id} ({exp.vendor_name})",
                matched_expense_id=exp.id,
                details={"match_type": "sha256", "matched_expense_id": exp.id},
            )

    norm_vendor = _normalize_text(vendor_name)
    norm_inv = _normalize_text(invoice_number)

    # 2. Vendor + Invoice Number match
    if norm_inv:
        for exp in existing:
            exp_inv = _normalize_text(exp.invoice_number)
            exp_vendor = _normalize_text(exp.vendor_name)
            if exp_inv and exp_inv == norm_inv:
                vendor_sim = SequenceMatcher(None, norm_vendor, exp_vendor).ratio()
                if vendor_sim >= 0.72 or (norm_vendor and norm_vendor in exp_vendor) or (exp_vendor and exp_vendor in norm_vendor):
                    return DuplicateCheckResult(
                        status="FAIL",
                        duplicate_status="DUPLICATE",
                        message=(
                            f"Duplicate invoice number '{invoice_number}' for {exp.vendor_name} "
                            f"(matches Expense #{exp.id})"
                        ),
                        matched_expense_id=exp.id,
                        details={
                            "match_type": "vendor_invoice_number",
                            "matched_expense_id": exp.id,
                            "invoice_number": invoice_number,
                        },
                    )

    # 3. Fuzzy Vendor + Date Window + Amount match
    for exp in existing:
        exp_total = Decimal(exp.total_amount)
        if abs(exp_total - total_amount) > Decimal("1.00"):
            continue
        exp_vendor = _normalize_text(exp.vendor_name)
        vendor_sim = SequenceMatcher(None, norm_vendor, exp_vendor).ratio()
        if vendor_sim < 0.85:
            continue
        if invoice_date and exp.invoice_date:
            if abs((invoice_date - exp.invoice_date).days) <= 1:
                return DuplicateCheckResult(
                    status="FAIL",
                    duplicate_status="DUPLICATE",
                    message=(
                        f"Fuzzy duplicate detected: same vendor ({exp.vendor_name}), "
                        f"amount (₹{total_amount:,.2f}), and date as Expense #{exp.id}"
                    ),
                    matched_expense_id=exp.id,
                    details={
                        "match_type": "fuzzy_vendor_date_amount",
                        "matched_expense_id": exp.id,
                        "similarity": round(vendor_sim, 3),
                    },
                )

    return DuplicateCheckResult(
        status="PASS",
        duplicate_status="CLEAN",
        message="No duplicate receipt or invoice found",
        matched_expense_id=None,
        details={"checked_against_count": len(existing)},
    )
