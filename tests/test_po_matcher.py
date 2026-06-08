from __future__ import annotations

from decimal import Decimal

from sqlalchemy.orm import Session

from spendflow.services.gst_utils import make_valid_gstin
from spendflow.services.po_matcher import match_purchase_order


def test_po_matcher_rules(db_session: Session) -> None:
    # <= ₹10,000 without PO -> NOT_REQUIRED
    small = match_purchase_order(
        db_session,
        po_number=None,
        vendor_name="Zoho Corp",
        vendor_gstin=None,
        total_amount=Decimal("8260.00"),
    )
    assert small.status == "PASS"
    assert small.po_match_status == "NOT_REQUIRED"

    # > ₹10,000 without PO -> MISSING_PO
    missing = match_purchase_order(
        db_session,
        po_number=None,
        vendor_name="AWS India",
        vendor_gstin=make_valid_gstin("27AAICA3891C1Z"),
        total_amount=Decimal("15000.00"),
    )
    assert missing.status == "FAIL"
    assert missing.po_match_status == "MISSING_PO"

    # Valid PO-2026-101 match -> MATCHED
    matched = match_purchase_order(
        db_session,
        po_number="PO-2026-101",
        vendor_name="Amazon Web Services India Pvt Ltd",
        vendor_gstin=make_valid_gstin("27AAICA3891C1Z"),
        total_amount=Decimal("23600.00"),
    )
    assert matched.status == "PASS"
    assert matched.po_match_status == "MATCHED"

    # Vendor & over-budget mismatch on PO-2026-103 (Apple, remaining ₹12,000)
    mismatch = match_purchase_order(
        db_session,
        po_number="PO-2026-103",
        vendor_name="Dell Technologies India",
        vendor_gstin=make_valid_gstin("29AAACD1928K1Z"),
        total_amount=Decimal("29500.00"),
    )
    assert mismatch.status == "FAIL"
    assert mismatch.po_match_status == "MISMATCH"
