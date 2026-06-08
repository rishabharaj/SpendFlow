from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from spendflow.agents.base import AgentPipelineContext
from spendflow.agents.orchestrator import ADK_AVAILABLE, run_expense_pipeline
from spendflow.config import Settings
from spendflow.models import PurchaseOrder
from spendflow.services.extraction.pipeline import ExtractionResult
from spendflow.services.gst_utils import make_valid_gstin
from spendflow.services.seed import get_or_create_default_policy


def _make_extraction(
    *,
    file_hash: str,
    vendor_name: str,
    vendor_gstin: str | None,
    invoice_number: str,
    category: str,
    subtotal: Decimal,
    cgst: Decimal = Decimal("0.00"),
    sgst: Decimal = Decimal("0.00"),
    igst: Decimal = Decimal("0.00"),
    total: Decimal,
    po_number: str | None = None,
) -> ExtractionResult:
    tax = cgst + sgst + igst
    return ExtractionResult(
        file_name=f"{invoice_number}.png",
        file_path=f"/tmp/{invoice_number}.png",
        preview_image_path=f"/tmp/{invoice_number}.png",
        file_hash=file_hash,
        extraction_method="rapidocr",
        ocr_confidence=0.95,
        raw_ocr_text=f"{vendor_name} {invoice_number}",
        vendor_name=vendor_name,
        vendor_gstin=vendor_gstin,
        invoice_number=invoice_number,
        invoice_date=date.today() - timedelta(days=2),
        po_number=po_number,
        category=category,
        category_confidence=0.92,
        category_source="sklearn_tfidf_logreg",
        currency="INR",
        subtotal_amount=subtotal,
        cgst_amount=cgst,
        sgst_amount=sgst,
        igst_amount=igst,
        tax_amount=tax,
        gst_rate_pct=18.0 if tax > 0 else None,
        total_amount=total,
        line_items=[],
    )


@pytest.mark.parametrize("force_local", [False, True])
def test_three_agent_pipeline_adk_and_local_fallback(
    db_session: Session,
    test_settings: Settings,
    force_local: bool,
) -> None:
    policy = get_or_create_default_policy(db_session)

    # Case 1: <= ₹10,000 WITHOUT GSTIN -> must AUTO_APPROVE (Revision #2)
    ext_no_gstin = _make_extraction(
        file_hash=f"hash-nogstin-{force_local}",
        vendor_name="Local Stationery Mart",
        vendor_gstin=None,
        invoice_number=f"INV-LOC-{force_local}-01",
        category="Office Supplies",
        subtotal=Decimal("2500.00"),
        total=Decimal("2500.00"),
    )
    ctx1 = run_expense_pipeline(
        AgentPipelineContext(
            db=db_session,
            settings=test_settings,
            policy=policy,
            extraction=ext_no_gstin,
        ),
        force_local_fallback=force_local,
    )
    assert ctx1.final_status == "AUTO_APPROVED"
    assert [s.agent_name for s in ctx1.trace] == ["DocumentAgent", "PolicyAgent", "ApprovalAgent"]
    if not force_local and ADK_AVAILABLE:
        assert ctx1.orchestrator_mode == "google_adk"
    else:
        assert ctx1.orchestrator_mode == "local_fallback"

    # Case 2: <= ₹10,000 WITH INVALID GSTIN -> must route to NEEDS_REVIEW (Revision #2)
    ext_bad_gstin = _make_extraction(
        file_hash=f"hash-badgstin-{force_local}",
        vendor_name="Shady Stationery Co",
        vendor_gstin="29ABCDE1234F1Z9",
        invoice_number=f"INV-BAD-{force_local}-02",
        category="Office Supplies",
        subtotal=Decimal("1000.00"),
        cgst=Decimal("90.00"),
        sgst=Decimal("90.00"),
        total=Decimal("1180.00"),
    )
    ctx2 = run_expense_pipeline(
        AgentPipelineContext(
            db=db_session,
            settings=test_settings,
            policy=policy,
            extraction=ext_bad_gstin,
        ),
        force_local_fallback=force_local,
    )
    assert ctx2.final_status == "NEEDS_REVIEW"
    assert ctx2.gst_valid is False

    # Case 3: > ₹10,000 WITH matched PO + valid GST -> AUTO_APPROVED + PO balance updated!
    po_before = db_session.scalar(select(PurchaseOrder).where(PurchaseOrder.po_number == "PO-2026-101"))
    assert po_before is not None
    billed_before = Decimal(po_before.billed_amount)

    ext_high_po = _make_extraction(
        file_hash=f"hash-highpo-{force_local}",
        vendor_name="Amazon Web Services India Pvt Ltd",
        vendor_gstin=make_valid_gstin("27AAICA3891C1Z"),
        invoice_number=f"INV-AWS-{force_local}-03",
        category="Cloud & Infra",
        subtotal=Decimal("10000.00"),
        igst=Decimal("1800.00"),
        total=Decimal("11800.00"),
        po_number="PO-2026-101",
    )
    ctx3 = run_expense_pipeline(
        AgentPipelineContext(
            db=db_session,
            settings=test_settings,
            policy=policy,
            extraction=ext_high_po,
        ),
        force_local_fallback=force_local,
    )
    assert ctx3.final_status == "AUTO_APPROVED"
    assert ctx3.po_match_status == "MATCHED"
    db_session.refresh(po_before)
    assert Decimal(po_before.billed_amount) == billed_before + Decimal("11800.00")

    # Case 4: > ₹10,000 WITHOUT PO -> NEEDS_REVIEW (Revision #1)
    ext_high_no_po = _make_extraction(
        file_hash=f"hash-highnopo-{force_local}",
        vendor_name="IndiGo InterGlobe Aviation Ltd",
        vendor_gstin=make_valid_gstin("07AAACI2345B1Z"),
        invoice_number=f"INV-6E-{force_local}-04",
        category="Travel",
        subtotal=Decimal("12000.00"),
        cgst=Decimal("300.00"),
        sgst=Decimal("300.00"),
        total=Decimal("12600.00"),
        po_number=None,
    )
    ctx4 = run_expense_pipeline(
        AgentPipelineContext(
            db=db_session,
            settings=test_settings,
            policy=policy,
            extraction=ext_high_no_po,
        ),
        force_local_fallback=force_local,
    )
    assert ctx4.final_status == "NEEDS_REVIEW"


def test_adk_runtime_exception_falls_back_to_local_orchestrator(
    db_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    policy = get_or_create_default_policy(db_session)
    ext = _make_extraction(
        file_hash="hash-adk-runtime-fail",
        vendor_name="Zoho Corporation Pvt Ltd",
        vendor_gstin=make_valid_gstin("33AAACZ1234A1Z"),
        invoice_number="INV-ADK-FALLBACK-1",
        category="Software & SaaS",
        subtotal=Decimal("5000.00"),
        cgst=Decimal("450.00"),
        sgst=Decimal("450.00"),
        total=Decimal("5900.00"),
    )

    monkeypatch.setattr("spendflow.agents.orchestrator.ADK_AVAILABLE", True)

    def _boom(_ctx: AgentPipelineContext) -> AgentPipelineContext:
        raise RuntimeError("Simulated ADK failure")

    monkeypatch.setattr("spendflow.agents.orchestrator._run_adk_blocking", _boom)

    res = run_expense_pipeline(
        AgentPipelineContext(
            db=db_session,
            settings=test_settings,
            policy=policy,
            extraction=ext,
        )
    )
    assert res.orchestrator_mode == "local_fallback"
    assert res.final_status == "AUTO_APPROVED"
    assert [s.agent_name for s in res.trace] == ["DocumentAgent", "PolicyAgent", "ApprovalAgent"]
