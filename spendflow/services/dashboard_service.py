from __future__ import annotations

from collections import defaultdict
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from spendflow.models import Expense, PurchaseOrder
from spendflow.schemas import DashboardSummaryOut


def compute_dashboard_summary(db: Session) -> DashboardSummaryOut:
    expenses = list(db.scalars(select(Expense)).all())
    pos = list(db.scalars(select(PurchaseOrder)).all())

    auto_approved_count = sum(1 for e in expenses if e.status == "AUTO_APPROVED")
    approved_count = sum(1 for e in expenses if e.status == "APPROVED")
    needs_review_count = sum(1 for e in expenses if e.status == "NEEDS_REVIEW")
    rejected_count = sum(1 for e in expenses if e.status == "REJECTED")
    total_count = len(expenses)

    active_expenses = [e for e in expenses if e.status != "REJECTED"]
    approved_expenses = [e for e in expenses if e.status in ("AUTO_APPROVED", "APPROVED")]

    total_spend = round(sum(float(e.total_amount) for e in active_expenses), 2)
    total_cgst = round(sum(float(e.cgst_amount) for e in approved_expenses if e.gst_valid), 2)
    total_sgst = round(sum(float(e.sgst_amount) for e in approved_expenses if e.gst_valid), 2)
    total_igst = round(sum(float(e.igst_amount) for e in approved_expenses if e.gst_valid), 2)
    total_gst_credit = round(
        sum(float(e.tax_amount) for e in approved_expenses if e.gst_valid), 2
    )

    auto_approve_rate = (
        round((auto_approved_count / total_count) * 100.0, 1) if total_count > 0 else 0.0
    )

    total_po_budget = round(sum(float(po.total_amount) for po in pos), 2)
    total_po_billed = round(sum(float(po.billed_amount) for po in pos), 2)
    po_utilization_pct = (
        round((total_po_billed / total_po_budget) * 100.0, 1) if total_po_budget > 0 else 0.0
    )

    spend_by_category: dict[str, float] = defaultdict(float)
    vendor_totals: dict[str, dict[str, Any]] = {}
    monthly_totals: dict[str, float] = defaultdict(float)

    for e in active_expenses:
        amt = float(e.total_amount)
        spend_by_category[e.category] = round(spend_by_category[e.category] + amt, 2)

        v = e.vendor_name or "Unknown Vendor"
        if v not in vendor_totals:
            vendor_totals[v] = {"vendor": v, "amount": 0.0, "count": 0}
        vendor_totals[v]["amount"] = round(vendor_totals[v]["amount"] + amt, 2)
        vendor_totals[v]["count"] += 1

        month_key = (
            e.invoice_date.strftime("%Y-%m")
            if e.invoice_date
            else e.created_at.strftime("%Y-%m")
        )
        monthly_totals[month_key] = round(monthly_totals[month_key] + amt, 2)

    top_vendors = sorted(
        vendor_totals.values(),
        key=lambda item: float(item["amount"]),
        reverse=True,
    )[:6]

    monthly_spend = [
        {"month": k, "amount": monthly_totals[k]} for k in sorted(monthly_totals.keys())
    ]

    spend_by_status = {
        "AUTO_APPROVED": auto_approved_count,
        "APPROVED": approved_count,
        "NEEDS_REVIEW": needs_review_count,
        "REJECTED": rejected_count,
    }

    return DashboardSummaryOut(
        total_spend=total_spend,
        auto_approved_count=auto_approved_count,
        approved_count=approved_count,
        needs_review_count=needs_review_count,
        rejected_count=rejected_count,
        total_expenses_count=total_count,
        auto_approve_rate_pct=auto_approve_rate,
        total_gst_input_credit=total_gst_credit,
        total_cgst=total_cgst,
        total_sgst=total_sgst,
        total_igst=total_igst,
        total_po_budget=total_po_budget,
        total_po_billed=total_po_billed,
        po_utilization_pct=po_utilization_pct,
        spend_by_category=dict(sorted(spend_by_category.items(), key=lambda kv: -kv[1])),
        spend_by_status=spend_by_status,
        top_vendors=top_vendors,
        monthly_spend=monthly_spend,
    )
