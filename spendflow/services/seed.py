from __future__ import annotations

import json
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from spendflow.config import Settings, get_settings
from spendflow.models import (
    DEFAULT_CATEGORY_LIMITS,
    DEFAULT_RESTRICTED_KEYWORDS,
    AuditCheck,
    AuditLog,
    Expense,
    PolicyConfig,
    PurchaseOrder,
)
from spendflow.services.gst_utils import make_valid_gstin
from spendflow.services.sample_receipts import ensure_sample_fixtures


def get_or_create_default_policy(db: Session) -> PolicyConfig:
    policy = db.scalar(select(PolicyConfig).where(PolicyConfig.name == "default"))
    if policy is None:
        policy = PolicyConfig(
            name="default",
            auto_approve_max_amount=Decimal("10000.00"),
            po_required_above_amount=Decimal("10000.00"),
            gstin_required_above_amount=Decimal("10000.00"),
            max_receipt_age_days=90,
            min_ocr_confidence=0.55,
            allow_weekend_expenses=True,
            restricted_keywords_json=json.dumps(DEFAULT_RESTRICTED_KEYWORDS),
            category_limits_json=json.dumps(DEFAULT_CATEGORY_LIMITS),
        )
        db.add(policy)
        db.commit()
        db.refresh(policy)
    return policy


def seed_initial_data(db: Session, settings: Settings | None = None) -> None:
    cfg = settings or get_settings()
    ensure_sample_fixtures(cfg.sample_dir)
    get_or_create_default_policy(db)

    po_count = db.scalar(select(func.count(PurchaseOrder.id))) or 0
    if po_count == 0:
        pos = [
            PurchaseOrder(
                po_number="PO-2026-101",
                vendor_name="Amazon Web Services India Pvt Ltd",
                vendor_gstin=make_valid_gstin("27AAICA3891C1Z"),
                category="Cloud & Infra",
                total_amount=Decimal("150000.00"),
                billed_amount=Decimal("35400.00"),
                tolerance_pct=5.0,
                status="OPEN",
            ),
            PurchaseOrder(
                po_number="PO-2026-102",
                vendor_name="IndiGo InterGlobe Aviation Ltd",
                vendor_gstin=make_valid_gstin("07AAACI2345B1Z"),
                category="Travel",
                total_amount=Decimal("80000.00"),
                billed_amount=Decimal("18500.00"),
                tolerance_pct=5.0,
                status="OPEN",
            ),
            PurchaseOrder(
                po_number="PO-2026-103",
                vendor_name="Apple India Authorised",
                vendor_gstin=make_valid_gstin("29AAACA5511E1Z"),
                category="Hardware",
                total_amount=Decimal("120000.00"),
                billed_amount=Decimal("108000.00"),
                tolerance_pct=5.0,
                status="OPEN",
            ),
            PurchaseOrder(
                po_number="PO-2026-104",
                vendor_name="Staples Office India",
                vendor_gstin=make_valid_gstin("27AAACS6621H1Z"),
                category="Office Supplies",
                total_amount=Decimal("45000.00"),
                billed_amount=Decimal("9200.00"),
                tolerance_pct=5.0,
                status="OPEN",
            ),
        ]
        db.add_all(pos)
        db.commit()

    exp_count = db.scalar(select(func.count(Expense.id))) or 0
    if exp_count == 0:
        today = date.today()
        seeded_expenses = [
            Expense(
                submitted_by="Aarav Mehta (Employee)",
                file_name="seeded_twc_coffee.png",
                file_path=f"{cfg.sample_dir}/duplicate_invoice.png",
                preview_image_path=f"{cfg.sample_dir}/duplicate_invoice.png",
                file_hash="seed-hash-twc-1042",
                extraction_method="rapidocr",
                ocr_confidence=0.95,
                raw_ocr_text="Third Wave Coffee Roasters INV-TWC-2026-1042 Client Coffee Meeting",
                vendor_name="Third Wave Coffee Roasters",
                vendor_gstin=make_valid_gstin("29AAACT7712M1Z"),
                invoice_number="INV-TWC-2026-1042",
                invoice_date=today - timedelta(days=6),
                category="Meals",
                category_confidence=0.94,
                subtotal_amount=Decimal("1500.00"),
                cgst_amount=Decimal("37.50"),
                sgst_amount=Decimal("37.50"),
                igst_amount=Decimal("0.00"),
                tax_amount=Decimal("75.00"),
                gst_rate_pct=5.0,
                total_amount=Decimal("1575.00"),
                gst_valid=True,
                po_match_status="NOT_REQUIRED",
                duplicate_status="CLEAN",
                policy_status="PASS",
                status="AUTO_APPROVED",
                decision_summary="Auto-approved: ₹1,575.00 within Meals ₹5,000 cap and valid GST.",
                agent_trace_json=json.dumps(
                    [
                        {"agent_name": "DocumentAgent", "status": "PASS", "summary": "Extracted via rapidocr"},
                        {"agent_name": "PolicyAgent", "status": "PASS", "summary": "All checks passed"},
                        {"agent_name": "ApprovalAgent", "status": "PASS", "summary": "Decision -> AUTO_APPROVED"},
                    ]
                ),
            ),
            Expense(
                submitted_by="Riya Kapoor (Employee)",
                file_name="seeded_aws_jan.png",
                file_path=f"{cfg.sample_dir}/clean_po_invoice.png",
                preview_image_path=f"{cfg.sample_dir}/clean_po_invoice.png",
                file_hash="seed-hash-aws-35400",
                extraction_method="rapidocr",
                ocr_confidence=0.96,
                raw_ocr_text="Amazon Web Services India Pvt Ltd PO-2026-101 Cloud Infrastructure",
                vendor_name="Amazon Web Services India Pvt Ltd",
                vendor_gstin=make_valid_gstin("27AAICA3891C1Z"),
                invoice_number="INV-AWS-2026-7102",
                invoice_date=today - timedelta(days=18),
                category="Cloud & Infra",
                category_confidence=0.97,
                subtotal_amount=Decimal("30000.00"),
                cgst_amount=Decimal("0.00"),
                sgst_amount=Decimal("0.00"),
                igst_amount=Decimal("5400.00"),
                tax_amount=Decimal("5400.00"),
                gst_rate_pct=18.0,
                total_amount=Decimal("35400.00"),
                po_number="PO-2026-101",
                billed_po_number="PO-2026-101",
                billed_po_amount=Decimal("35400.00"),
                gst_valid=True,
                po_match_status="MATCHED",
                duplicate_status="CLEAN",
                policy_status="PASS",
                status="AUTO_APPROVED",
                decision_summary="Auto-approved: matched PO-2026-101 and verified 18% IGST.",
                agent_trace_json="[]",
            ),
            Expense(
                submitted_by="Karan Verma (Employee)",
                file_name="seeded_indigo_flight.png",
                file_path=f"{cfg.sample_dir}/clean_saas_invoice.png",
                preview_image_path=f"{cfg.sample_dir}/clean_saas_invoice.png",
                file_hash="seed-hash-indigo-9240",
                extraction_method="rapidocr",
                ocr_confidence=0.93,
                raw_ocr_text="IndiGo InterGlobe Aviation DEL-BLR Flight Ticket",
                vendor_name="IndiGo InterGlobe Aviation Ltd",
                vendor_gstin=make_valid_gstin("07AAACI2345B1Z"),
                invoice_number="INV-6E-2026-5521",
                invoice_date=today - timedelta(days=12),
                category="Travel",
                category_confidence=0.95,
                subtotal_amount=Decimal("8800.00"),
                cgst_amount=Decimal("220.00"),
                sgst_amount=Decimal("220.00"),
                igst_amount=Decimal("0.00"),
                tax_amount=Decimal("440.00"),
                gst_rate_pct=5.0,
                total_amount=Decimal("9240.00"),
                gst_valid=True,
                po_match_status="NOT_REQUIRED",
                duplicate_status="CLEAN",
                policy_status="PASS",
                status="AUTO_APPROVED",
                decision_summary="Auto-approved: ₹9,240.00 within global ₹10,000 & Travel ₹20,000 cap.",
                agent_trace_json="[]",
            ),
            Expense(
                submitted_by="Neha Sharma (Employee)",
                file_name="seeded_legal_retainer.png",
                file_path=f"{cfg.sample_dir}/clean_saas_invoice.png",
                preview_image_path=f"{cfg.sample_dir}/clean_saas_invoice.png",
                file_hash="seed-hash-legal-17700",
                extraction_method="rapidocr",
                ocr_confidence=0.91,
                raw_ocr_text="Khaitan & Partners LLP Legal Advisory Retainer",
                vendor_name="Khaitan & Partners LLP",
                vendor_gstin=make_valid_gstin("27AAACK8844R1Z"),
                invoice_number="INV-KP-2026-309",
                invoice_date=today - timedelta(days=9),
                category="Professional Services",
                category_confidence=0.92,
                subtotal_amount=Decimal("15000.00"),
                cgst_amount=Decimal("1350.00"),
                sgst_amount=Decimal("1350.00"),
                igst_amount=Decimal("0.00"),
                tax_amount=Decimal("2700.00"),
                gst_rate_pct=18.0,
                total_amount=Decimal("17700.00"),
                gst_valid=True,
                po_match_status="MISSING_PO",
                duplicate_status="CLEAN",
                policy_status="FAIL",
                status="NEEDS_REVIEW",
                decision_summary="Routed to Manager Review: Invoice ₹17,700.00 > ₹10,000 cap without matched PO.",
                agent_trace_json="[]",
            ),
        ]
        db.add_all(seeded_expenses)
        db.flush()

        for exp in seeded_expenses:
            db.add(
                AuditCheck(
                    expense_id=exp.id,
                    check_type="PO_MATCH" if exp.status == "NEEDS_REVIEW" else "POLICY_HIGH_VALUE_GATE",
                    status="FAIL" if exp.status == "NEEDS_REVIEW" else "PASS",
                    message=exp.decision_summary,
                    details_json="{}",
                )
            )
            db.add(
                AuditLog(
                    expense_id=exp.id,
                    actor="SpendFlow Seeder",
                    actor_role="SYSTEM",
                    action=f"SEEDED_{exp.status}",
                    details=exp.decision_summary,
                )
            )
        db.commit()
