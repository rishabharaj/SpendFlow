from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from spendflow.database import Base

DEFAULT_CATEGORY_LIMITS: dict[str, float] = {
    "Meals": 5000.0,
    "Travel": 20000.0,
    "Office Supplies": 10000.0,
    "Software & SaaS": 25000.0,
    "Cloud & Infra": 50000.0,
    "Hardware": 35000.0,
    "Marketing": 25000.0,
    "Professional Services": 25000.0,
    "Other": 10000.0,
}

DEFAULT_RESTRICTED_KEYWORDS: list[str] = [
    "alcohol",
    "liquor",
    "beer",
    "wine",
    "whisky",
    "vodka",
    "tobacco",
    "cigarette",
    "casino",
    "gambling",
    "personal",
    "spa",
]


def utc_now() -> datetime:
    return datetime.now(UTC)


class Expense(Base):
    __tablename__ = "expenses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    submitted_by: Mapped[str] = mapped_column(String(120), default="Aarav Mehta (Employee)")
    file_name: Mapped[str] = mapped_column(String(255))
    file_path: Mapped[str] = mapped_column(String(500))
    preview_image_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    file_hash: Mapped[str] = mapped_column(String(64), index=True)

    extraction_method: Mapped[str] = mapped_column(String(64), default="local_ocr")
    ocr_confidence: Mapped[float] = mapped_column(Float, default=0.0)
    raw_ocr_text: Mapped[str] = mapped_column(Text, default="")

    vendor_name: Mapped[str] = mapped_column(String(255), default="Unknown Vendor")
    vendor_gstin: Mapped[str | None] = mapped_column(String(32), nullable=True)
    invoice_number: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    invoice_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    category: Mapped[str] = mapped_column(String(80), default="Other")
    category_confidence: Mapped[float] = mapped_column(Float, default=0.0)
    currency: Mapped[str] = mapped_column(String(10), default="INR")

    subtotal_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"))
    cgst_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"))
    sgst_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"))
    igst_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"))
    tax_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"))
    gst_rate_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"))

    po_number: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    billed_po_number: Mapped[str | None] = mapped_column(String(80), nullable=True)
    billed_po_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"))
    line_items_json: Mapped[str] = mapped_column(Text, default="[]")

    gst_valid: Mapped[bool] = mapped_column(Boolean, default=True)
    po_match_status: Mapped[str] = mapped_column(String(40), default="NOT_REQUIRED")
    duplicate_status: Mapped[str] = mapped_column(String(40), default="CLEAN")
    policy_status: Mapped[str] = mapped_column(String(40), default="PASS")
    status: Mapped[str] = mapped_column(String(40), default="NEEDS_REVIEW", index=True)
    decision_summary: Mapped[str] = mapped_column(Text, default="")
    agent_trace_json: Mapped[str] = mapped_column(Text, default="[]")

    reviewer_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    reviewer_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    checks: Mapped[list[AuditCheck]] = relationship(
        back_populates="expense",
        cascade="all, delete-orphan",
        order_by="AuditCheck.id",
    )
    logs: Mapped[list[AuditLog]] = relationship(
        back_populates="expense",
        cascade="all, delete-orphan",
        order_by="AuditLog.id",
    )


class AuditCheck(Base):
    __tablename__ = "audit_checks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    expense_id: Mapped[int] = mapped_column(ForeignKey("expenses.id", ondelete="CASCADE"), index=True)
    check_type: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20))  # PASS | WARN | FAIL
    message: Mapped[str] = mapped_column(Text)
    details_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    expense: Mapped[Expense] = relationship(back_populates="checks")


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    po_number: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    vendor_name: Mapped[str] = mapped_column(String(255))
    vendor_gstin: Mapped[str | None] = mapped_column(String(32), nullable=True)
    category: Mapped[str] = mapped_column(String(80), default="Other")
    total_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    billed_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"))
    currency: Mapped[str] = mapped_column(String(10), default="INR")
    tolerance_pct: Mapped[float] = mapped_column(Float, default=5.0)
    status: Mapped[str] = mapped_column(String(30), default="OPEN")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    @property
    def remaining_amount(self) -> Decimal:
        return Decimal(self.total_amount) - Decimal(self.billed_amount)


class PolicyConfig(Base):
    __tablename__ = "policy_configs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(64), unique=True, default="default")
    auto_approve_max_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), default=Decimal("10000.00")
    )
    po_required_above_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), default=Decimal("10000.00")
    )
    gstin_required_above_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), default=Decimal("10000.00")
    )
    max_receipt_age_days: Mapped[int] = mapped_column(Integer, default=90)
    min_ocr_confidence: Mapped[float] = mapped_column(Float, default=0.55)
    allow_weekend_expenses: Mapped[bool] = mapped_column(Boolean, default=True)
    restricted_keywords_json: Mapped[str] = mapped_column(
        Text, default=lambda: json.dumps(DEFAULT_RESTRICTED_KEYWORDS)
    )
    category_limits_json: Mapped[str] = mapped_column(
        Text, default=lambda: json.dumps(DEFAULT_CATEGORY_LIMITS)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )

    def get_category_limits(self) -> dict[str, float]:
        try:
            data = json.loads(self.category_limits_json)
            if isinstance(data, dict):
                return {str(k): float(v) for k, v in data.items()}
        except (TypeError, ValueError, json.JSONDecodeError):
            pass
        return dict(DEFAULT_CATEGORY_LIMITS)

    def get_restricted_keywords(self) -> list[str]:
        try:
            data = json.loads(self.restricted_keywords_json)
            if isinstance(data, list):
                return [str(item).lower() for item in data if str(item).strip()]
        except (TypeError, ValueError, json.JSONDecodeError):
            pass
        return list(DEFAULT_RESTRICTED_KEYWORDS)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    expense_id: Mapped[int] = mapped_column(ForeignKey("expenses.id", ondelete="CASCADE"), index=True)
    actor: Mapped[str] = mapped_column(String(120))
    actor_role: Mapped[str] = mapped_column(String(40))
    action: Mapped[str] = mapped_column(String(80))
    details: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    expense: Mapped[Expense] = relationship(back_populates="logs")
