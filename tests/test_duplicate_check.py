from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy.orm import Session

from spendflow.services.duplicate_check import check_duplicate_expense


def test_duplicate_detection_layers(db_session: Session) -> None:
    # Seeded expense has file_hash='seed-hash-twc-1042', vendor='Third Wave Coffee Roasters',
    # invoice_number='INV-TWC-2026-1042', total_amount=1575.00
    dup_hash = check_duplicate_expense(
        db_session,
        file_hash="seed-hash-twc-1042",
        vendor_name="Different Vendor",
        invoice_number="INV-NEW-999",
        invoice_date=date.today(),
        total_amount=Decimal("999.00"),
    )
    assert dup_hash.duplicate_status == "DUPLICATE"
    assert dup_hash.status == "FAIL"

    dup_inv = check_duplicate_expense(
        db_session,
        file_hash="completely-new-hash-111",
        vendor_name="Third Wave Coffee Roasters",
        invoice_number="INV-TWC-2026-1042",
        invoice_date=date.today(),
        total_amount=Decimal("1575.00"),
    )
    assert dup_inv.duplicate_status == "DUPLICATE"

    dup_fuzzy = check_duplicate_expense(
        db_session,
        file_hash="completely-new-hash-222",
        vendor_name="Third Wave Coffee Roasters Pvt",
        invoice_number=None,
        invoice_date=date.today() - timedelta(days=6),
        total_amount=Decimal("1575.00"),
    )
    assert dup_fuzzy.duplicate_status == "DUPLICATE"

    clean = check_duplicate_expense(
        db_session,
        file_hash="completely-new-hash-333",
        vendor_name="Fresh Unique Vendor",
        invoice_number="INV-UNIQ-2026-001",
        invoice_date=date.today(),
        total_amount=Decimal("3200.00"),
    )
    assert clean.duplicate_status == "CLEAN"
    assert clean.status == "PASS"
