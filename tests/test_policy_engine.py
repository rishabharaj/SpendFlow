from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy.orm import Session

from spendflow.services.policy_engine import evaluate_policy_rules
from spendflow.services.seed import get_or_create_default_policy


def test_global_10k_cap_and_category_caps(db_session: Session) -> None:
    policy = get_or_create_default_policy(db_session)
    assert Decimal(policy.auto_approve_max_amount) == Decimal("10000.00")

    # 1. ₹9,500 Office Supplies without PO -> PASS
    res_ok = evaluate_policy_rules(
        policy=policy,
        category="Office Supplies",
        total_amount=Decimal("9500.00"),
        invoice_date=date.today() - timedelta(days=2),
        ocr_confidence=0.92,
        vendor_name="Staples Office India",
        raw_text="A4 paper and toner",
        line_items=[],
        gst_valid=True,
        po_match_status="NOT_REQUIRED",
    )
    assert res_ok.overall_status == "PASS"

    # 2. ₹15,000 Travel without PO (within Travel ₹20,000 cap, but > ₹10,000 global cap) -> FAIL
    res_no_po = evaluate_policy_rules(
        policy=policy,
        category="Travel",
        total_amount=Decimal("15000.00"),
        invoice_date=date.today() - timedelta(days=2),
        ocr_confidence=0.92,
        vendor_name="IndiGo Airlines",
        raw_text="Flight DEL to BLR",
        line_items=[],
        gst_valid=True,
        po_match_status="MISSING_PO",
    )
    assert res_no_po.overall_status == "FAIL"

    # 3. ₹15,000 Travel WITH matched PO + valid GST -> PASS
    res_po_gst = evaluate_policy_rules(
        policy=policy,
        category="Travel",
        total_amount=Decimal("15000.00"),
        invoice_date=date.today() - timedelta(days=2),
        ocr_confidence=0.92,
        vendor_name="IndiGo Airlines",
        raw_text="Flight DEL to BLR",
        line_items=[],
        gst_valid=True,
        po_match_status="MATCHED",
    )
    assert res_po_gst.overall_status == "PASS"

    # 4. ₹6,500 Meals (< ₹10k global cap, but > Meals ₹5,000 cap) -> FAIL
    res_meal_cap = evaluate_policy_rules(
        policy=policy,
        category="Meals",
        total_amount=Decimal("6500.00"),
        invoice_date=date.today() - timedelta(days=2),
        ocr_confidence=0.92,
        vendor_name="Biryani Blues",
        raw_text="Team dinner",
        line_items=[],
        gst_valid=True,
        po_match_status="NOT_REQUIRED",
    )
    assert res_meal_cap.overall_status == "FAIL"


def test_restricted_keywords_old_receipt_and_low_confidence(db_session: Session) -> None:
    policy = get_or_create_default_policy(db_session)
    res = evaluate_policy_rules(
        policy=policy,
        category="Meals",
        total_amount=Decimal("2400.00"),
        invoice_date=date.today() - timedelta(days=120),
        ocr_confidence=0.40,
        vendor_name="City Pub & Grill",
        raw_text="Craft beer pitcher and snacks",
        line_items=[{"description": "Craft beer pitcher"}],
        gst_valid=True,
        po_match_status="NOT_REQUIRED",
    )
    assert res.overall_status == "FAIL"
    by_type = {c.check_type: c.status for c in res.checks}
    assert by_type["POLICY_RESTRICTED_ITEMS"] == "FAIL"
    assert by_type["POLICY_RECEIPT_DATE"] == "WARN"
    assert by_type["POLICY_OCR_CONFIDENCE"] == "WARN"


def test_restricted_keywords_concatenated_ocr_and_no_substring_false_positives(
    db_session: Session,
) -> None:
    policy = get_or_create_default_policy(db_session)

    # 1. Concatenated camelCase + '&' / '_' / '/' OCR artifacts MUST match restricted keywords
    concat_res = evaluate_policy_rules(
        policy=policy,
        category="Meals",
        total_amount=Decimal("2200.00"),
        invoice_date=date.today() - timedelta(days=1),
        ocr_confidence=0.95,
        vendor_name="Social Kitchen & Bar",
        raw_text="CraftBeerPitcher&WineSelection 2,200.00",
        line_items=[{"description": "CraftBeerPitcher&WineSelection"}],
        gst_valid=True,
        po_match_status="NOT_REQUIRED",
    )
    concat_checks = {c.check_type: c for c in concat_res.checks}
    assert concat_checks["POLICY_RESTRICTED_ITEMS"].status == "FAIL"
    matched = concat_checks["POLICY_RESTRICTED_ITEMS"].details["matched_keywords"]
    assert "beer" in matched and "wine" in matched

    # 2. Substrings like 'WorkSpace', 'Sparkling', 'Personality', or GSTIN containing 'SPA' must PASS
    clean_res = evaluate_policy_rules(
        policy=policy,
        category="Office Supplies",
        total_amount=Decimal("3200.00"),
        invoice_date=date.today() - timedelta(days=1),
        ocr_confidence=0.95,
        vendor_name="WorkSpace Hospitality Solutions",
        raw_text="GSTIN: 29AASPA1234A1Z5 | Sparkling Water & Personality Books | Swine Flu Kit",
        line_items=[{"description": "WorkSpace Desk_Lamp & SparklingWater"}],
        gst_valid=True,
        po_match_status="NOT_REQUIRED",
    )
    clean_checks = {c.check_type: c for c in clean_res.checks}
    assert clean_checks["POLICY_RESTRICTED_ITEMS"].status == "PASS"
    assert clean_res.overall_status == "PASS"
