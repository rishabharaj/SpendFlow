from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class LineItemSchema(BaseModel):
    description: str
    quantity: float = 1.0
    unit_price: float = 0.0
    amount: float = 0.0


class AuditCheckOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    check_type: str
    status: str
    message: str
    details_json: str
    created_at: datetime


class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    actor: str
    actor_role: str
    action: str
    details: str
    created_at: datetime


class ExpenseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    submitted_by: str
    file_name: str
    file_path: str
    preview_image_path: str | None = None
    file_hash: str
    extraction_method: str
    ocr_confidence: float
    raw_ocr_text: str
    vendor_name: str
    vendor_gstin: str | None = None
    invoice_number: str | None = None
    invoice_date: date | None = None
    category: str
    category_confidence: float
    currency: str
    subtotal_amount: Decimal
    cgst_amount: Decimal
    sgst_amount: Decimal
    igst_amount: Decimal
    tax_amount: Decimal
    gst_rate_pct: float | None = None
    total_amount: Decimal
    po_number: str | None = None
    line_items_json: str
    gst_valid: bool
    po_match_status: str
    duplicate_status: str
    policy_status: str
    status: str
    decision_summary: str
    agent_trace_json: str
    reviewer_name: str | None = None
    reviewer_notes: str | None = None
    reviewed_at: datetime | None = None
    created_at: datetime
    checks: list[AuditCheckOut] = Field(default_factory=list)
    logs: list[AuditLogOut] = Field(default_factory=list)


class ExpenseUpdateIn(BaseModel):
    vendor_name: str | None = None
    vendor_gstin: str | None = None
    invoice_number: str | None = None
    invoice_date: date | None = None
    category: str | None = None
    subtotal_amount: Decimal | None = None
    cgst_amount: Decimal | None = None
    sgst_amount: Decimal | None = None
    igst_amount: Decimal | None = None
    tax_amount: Decimal | None = None
    gst_rate_pct: float | None = None
    total_amount: Decimal | None = None
    po_number: str | None = None
    reviewer_name: str = "Priya Nair (Manager)"


class ReviewDecisionIn(BaseModel):
    reviewer_name: str = "Priya Nair (Manager)"
    notes: str = ""


class PurchaseOrderCreateIn(BaseModel):
    po_number: str = Field(min_length=2, max_length=80)
    vendor_name: str = Field(min_length=2, max_length=255)
    vendor_gstin: str | None = None
    category: str = "Other"
    total_amount: Decimal = Field(gt=Decimal("0"))
    billed_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    tolerance_pct: float = Field(default=5.0, ge=0.0, le=100.0)
    status: str = "OPEN"


class PurchaseOrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    po_number: str
    vendor_name: str
    vendor_gstin: str | None = None
    category: str
    total_amount: Decimal
    billed_amount: Decimal
    remaining_amount: Decimal
    currency: str
    tolerance_pct: float
    status: str
    created_at: datetime


class PolicyConfigOut(BaseModel):
    auto_approve_max_amount: Decimal
    po_required_above_amount: Decimal
    gstin_required_above_amount: Decimal
    max_receipt_age_days: int
    min_ocr_confidence: float
    allow_weekend_expenses: bool
    restricted_keywords: list[str]
    category_limits: dict[str, float]


class PolicyConfigUpdateIn(BaseModel):
    auto_approve_max_amount: Decimal | None = Field(default=None, ge=Decimal("0"))
    po_required_above_amount: Decimal | None = Field(default=None, ge=Decimal("0"))
    gstin_required_above_amount: Decimal | None = Field(default=None, ge=Decimal("0"))
    max_receipt_age_days: int | None = Field(default=None, ge=1, le=3650)
    min_ocr_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    allow_weekend_expenses: bool | None = None
    restricted_keywords: list[str] | None = None
    category_limits: dict[str, float] | None = None


class DashboardSummaryOut(BaseModel):
    total_spend: float
    auto_approved_count: int
    approved_count: int
    needs_review_count: int
    rejected_count: int
    total_expenses_count: int
    auto_approve_rate_pct: float
    total_gst_input_credit: float
    total_cgst: float
    total_sgst: float
    total_igst: float
    total_po_budget: float
    total_po_billed: float
    po_utilization_pct: float
    spend_by_category: dict[str, float]
    spend_by_status: dict[str, int]
    top_vendors: list[dict[str, Any]]
    monthly_spend: list[dict[str, Any]]
