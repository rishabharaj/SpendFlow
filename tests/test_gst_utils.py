from __future__ import annotations

from decimal import Decimal

from spendflow.services.gst_utils import (
    compute_gstin_check_digit,
    evaluate_gst_compliance,
    make_valid_gstin,
    validate_gstin,
)


def test_real_gstin_mod36_checksum_valid() -> None:
    assert compute_gstin_check_digit("33AAACC1206D1Z") == "N"
    assert compute_gstin_check_digit("27AAPFU0939F1Z") == "V"

    res1 = validate_gstin("33AAACC1206D1ZN")
    assert res1.is_valid is True
    assert res1.state_code == "33"
    assert res1.state_name == "Tamil Nadu"

    res2 = validate_gstin("27AAPFU0939F1ZV")
    assert res2.is_valid is True
    assert res2.state_code == "27"
    assert res2.state_name == "Maharashtra"


def test_invalid_gstin_variants_rejected() -> None:
    # Bad checksum
    bad_chk = validate_gstin("33AAACC1206D1ZX")
    assert bad_chk.is_present is True
    assert bad_chk.is_valid is False
    assert "checksum" in bad_chk.reason.lower()

    # Invalid state code 98
    bad_state = validate_gstin(make_valid_gstin("98AAACC1206D1Z"))
    assert bad_state.is_valid is False
    assert "state code" in bad_state.reason.lower()

    # Wrong length / format
    assert validate_gstin("29ABCDE1234F").is_valid is False
    assert validate_gstin("2912345678901Z5").is_valid is False


def test_missing_gstin_allowed_at_or_below_10000() -> None:
    for amt in (Decimal("450.00"), Decimal("5000.00"), Decimal("10000.00")):
        ev = evaluate_gst_compliance(
            total_amount=amt,
            subtotal_amount=amt,
            cgst_amount=Decimal("0.00"),
            sgst_amount=Decimal("0.00"),
            igst_amount=Decimal("0.00"),
            tax_amount=Decimal("0.00"),
            gst_rate_pct=None,
            vendor_gstin=None,
        )
        assert ev.gstin_status == "PASS"
        assert ev.math_status == "PASS"
        assert ev.gst_valid is True


def test_missing_gstin_fails_above_10000() -> None:
    ev = evaluate_gst_compliance(
        total_amount=Decimal("10000.01"),
        subtotal_amount=Decimal("10000.01"),
        cgst_amount=Decimal("0.00"),
        sgst_amount=Decimal("0.00"),
        igst_amount=Decimal("0.00"),
        tax_amount=Decimal("0.00"),
        gst_rate_pct=None,
        vendor_gstin=None,
    )
    assert ev.gstin_status == "FAIL"
    assert ev.gst_valid is False


def test_present_invalid_gstin_fails_even_below_10000() -> None:
    ev = evaluate_gst_compliance(
        total_amount=Decimal("590.00"),
        subtotal_amount=Decimal("500.00"),
        cgst_amount=Decimal("45.00"),
        sgst_amount=Decimal("45.00"),
        igst_amount=Decimal("0.00"),
        tax_amount=Decimal("90.00"),
        gst_rate_pct=18.0,
        vendor_gstin="29ABCDE1234F1Z9",  # invalid checksum
    )
    assert ev.gstin_status == "FAIL"
    assert ev.gst_valid is False


def test_gst_math_mismatch_and_mixed_cgst_igst_fails() -> None:
    valid_g = make_valid_gstin("27AAICA3891C1Z")
    mixed = evaluate_gst_compliance(
        total_amount=Decimal("11800.00"),
        subtotal_amount=Decimal("10000.00"),
        cgst_amount=Decimal("900.00"),
        sgst_amount=Decimal("0.00"),
        igst_amount=Decimal("900.00"),
        tax_amount=Decimal("1800.00"),
        gst_rate_pct=18.0,
        vendor_gstin=valid_g,
    )
    assert mixed.math_status == "FAIL"
    assert mixed.gst_valid is False

    bad_sum = evaluate_gst_compliance(
        total_amount=Decimal("15000.00"),
        subtotal_amount=Decimal("10000.00"),
        cgst_amount=Decimal("0.00"),
        sgst_amount=Decimal("0.00"),
        igst_amount=Decimal("1800.00"),
        tax_amount=Decimal("1800.00"),
        gst_rate_pct=18.0,
        vendor_gstin=valid_g,
    )
    assert bad_sum.math_status == "FAIL"
    assert bad_sum.gst_valid is False

    # Zero subtotal when tax > 0 must fail
    zero_sub = evaluate_gst_compliance(
        total_amount=Decimal("11800.00"),
        subtotal_amount=Decimal("0.00"),
        cgst_amount=Decimal("900.00"),
        sgst_amount=Decimal("900.00"),
        igst_amount=Decimal("0.00"),
        tax_amount=Decimal("1800.00"),
        gst_rate_pct=18.0,
        vendor_gstin=valid_g,
    )
    assert zero_sub.math_status == "FAIL"
    assert zero_sub.gst_valid is False

    # One-sided CGST without SGST must fail
    one_sided_cgst = evaluate_gst_compliance(
        total_amount=Decimal("11800.00"),
        subtotal_amount=Decimal("10000.00"),
        cgst_amount=Decimal("1800.00"),
        sgst_amount=Decimal("0.00"),
        igst_amount=Decimal("0.00"),
        tax_amount=Decimal("1800.00"),
        gst_rate_pct=18.0,
        vendor_gstin=valid_g,
    )
    assert one_sided_cgst.math_status == "FAIL"
    assert one_sided_cgst.gst_valid is False

    # Negative tax/subtotal must fail
    negative_vals = evaluate_gst_compliance(
        total_amount=Decimal("100.00"),
        subtotal_amount=Decimal("-50.00"),
        cgst_amount=Decimal("0.00"),
        sgst_amount=Decimal("0.00"),
        igst_amount=Decimal("0.00"),
        tax_amount=Decimal("0.00"),
        gst_rate_pct=None,
        vendor_gstin=valid_g,
    )
    assert negative_vals.math_status == "FAIL"
    assert negative_vals.gst_valid is False
