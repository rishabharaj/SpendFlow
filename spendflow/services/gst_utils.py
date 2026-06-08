from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
GSTIN_PATTERN = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
VALID_GST_SLABS: tuple[float, ...] = (0.0, 3.0, 5.0, 12.0, 18.0, 28.0)

STATE_CODES: dict[str, str] = {
    "01": "Jammu & Kashmir",
    "02": "Himachal Pradesh",
    "03": "Punjab",
    "04": "Chandigarh",
    "05": "Uttarakhand",
    "06": "Haryana",
    "07": "Delhi",
    "08": "Rajasthan",
    "09": "Uttar Pradesh",
    "10": "Bihar",
    "11": "Sikkim",
    "12": "Arunachal Pradesh",
    "13": "Nagaland",
    "14": "Manipur",
    "15": "Mizoram",
    "16": "Tripura",
    "17": "Meghalaya",
    "18": "Assam",
    "19": "West Bengal",
    "20": "Jharkhand",
    "21": "Odisha",
    "22": "Chhattisgarh",
    "23": "Madhya Pradesh",
    "24": "Gujarat",
    "25": "Daman & Diu",
    "26": "Dadra & Nagar Haveli",
    "27": "Maharashtra",
    "28": "Andhra Pradesh (Pre-division)",
    "29": "Karnataka",
    "30": "Goa",
    "31": "Lakshadweep",
    "32": "Kerala",
    "33": "Tamil Nadu",
    "34": "Puducherry",
    "35": "Andaman & Nicobar Islands",
    "36": "Telangana",
    "37": "Andhra Pradesh",
    "38": "Ladakh",
    "97": "Other Territory",
    "99": "Centre Jurisdiction",
}


@dataclass(frozen=True)
class GSTINValidationResult:
    gstin: str | None
    is_present: bool
    is_valid: bool
    state_code: str | None
    state_name: str | None
    reason: str


@dataclass(frozen=True)
class GSTComplianceEvaluation:
    gstin_status: str  # PASS | FAIL
    gstin_message: str
    math_status: str  # PASS | WARN | FAIL
    math_message: str
    gst_valid: bool
    gstin_validation: GSTINValidationResult


def compute_gstin_check_digit(gstin_14: str) -> str:
    """Compute the 15th GSTIN check digit using Indian GSTN weighted Mod-36 checksum."""
    normalized = gstin_14.strip().upper()
    if len(normalized) != 14:
        raise ValueError("Expected 14 characters for GSTIN prefix.")
    total = 0
    for idx, ch in enumerate(normalized):
        if ch not in GSTIN_CHARS:
            raise ValueError(f"Invalid GSTIN character: {ch}")
        factor = 1 if (idx % 2 == 0) else 2
        product = GSTIN_CHARS.index(ch) * factor
        total += (product // 36) + (product % 36)
    check_val = (36 - (total % 36)) % 36
    return GSTIN_CHARS[check_val]


def make_valid_gstin(prefix_14: str) -> str:
    """Helper to generate a checksum-valid 15-char GSTIN from a 14-char prefix."""
    p = prefix_14.strip().upper()
    return f"{p}{compute_gstin_check_digit(p)}"


def validate_gstin(gstin: str | None) -> GSTINValidationResult:
    cleaned = re.sub(r"[\s\-]+", "", (gstin or "").strip().upper())
    if not cleaned:
        return GSTINValidationResult(
            gstin=None,
            is_present=False,
            is_valid=False,
            state_code=None,
            state_name=None,
            reason="GSTIN not provided",
        )

    if len(cleaned) != 15:
        return GSTINValidationResult(
            gstin=cleaned,
            is_present=True,
            is_valid=False,
            state_code=cleaned[:2] if len(cleaned) >= 2 else None,
            state_name=None,
            reason=f"GSTIN '{cleaned}' must be 15 characters (got {len(cleaned)})",
        )

    if not GSTIN_PATTERN.match(cleaned):
        return GSTINValidationResult(
            gstin=cleaned,
            is_present=True,
            is_valid=False,
            state_code=cleaned[:2],
            state_name=STATE_CODES.get(cleaned[:2]),
            reason=f"GSTIN '{cleaned}' does not match Indian GSTIN structure",
        )

    state_code = cleaned[:2]
    if state_code not in STATE_CODES:
        return GSTINValidationResult(
            gstin=cleaned,
            is_present=True,
            is_valid=False,
            state_code=state_code,
            state_name=None,
            reason=f"Invalid Indian GST state code '{state_code}'",
        )

    expected_digit = compute_gstin_check_digit(cleaned[:14])
    if cleaned[14] != expected_digit:
        return GSTINValidationResult(
            gstin=cleaned,
            is_present=True,
            is_valid=False,
            state_code=state_code,
            state_name=STATE_CODES[state_code],
            reason=(
                f"GSTIN '{cleaned}' failed Mod-36 checksum "
                f"(expected '{expected_digit}', got '{cleaned[14]}')"
            ),
        )

    return GSTINValidationResult(
        gstin=cleaned,
        is_present=True,
        is_valid=True,
        state_code=state_code,
        state_name=STATE_CODES[state_code],
        reason=f"Valid GSTIN ({STATE_CODES[state_code]})",
    )


def evaluate_gst_compliance(
    *,
    total_amount: Decimal,
    subtotal_amount: Decimal,
    cgst_amount: Decimal,
    sgst_amount: Decimal,
    igst_amount: Decimal,
    tax_amount: Decimal,
    gst_rate_pct: float | None,
    vendor_gstin: str | None,
    gstin_required_above_amount: Decimal = Decimal("10000.00"),
) -> GSTComplianceEvaluation:
    """
    Evaluate GSTIN & GST math compliance:
    - GSTIN is REQUIRED only when total_amount > gstin_required_above_amount (₹10,000).
    - Missing GSTIN at or below ₹10,000 does NOT fail the check.
    - Whenever a GSTIN IS present at any amount, always validate 15-char format + Mod-36 checksum.
    - Verify CGST/SGST/IGST math and subtotal + tax == total within rounding tolerance.
    """
    gstin_res = validate_gstin(vendor_gstin)
    high_value = total_amount > gstin_required_above_amount

    if gstin_res.is_present:
        if gstin_res.is_valid:
            gstin_status = "PASS"
            gstin_message = f"Verified GSTIN {gstin_res.gstin} ({gstin_res.state_name})"
        else:
            gstin_status = "FAIL"
            gstin_message = gstin_res.reason
    else:
        if high_value:
            gstin_status = "FAIL"
            gstin_message = (
                f"GSTIN is mandatory for invoices above ₹{gstin_required_above_amount:,.2f} "
                f"(invoice total ₹{total_amount:,.2f})"
            )
        else:
            gstin_status = "PASS"
            gstin_message = (
                f"GSTIN not present (optional for expenses ≤ ₹{gstin_required_above_amount:,.2f})"
            )

    # GST Math & Slab checks
    tolerance = Decimal("2.00")
    component_sum = cgst_amount + sgst_amount + igst_amount
    math_issues: list[str] = []

    if total_amount <= Decimal("0.00"):
        math_issues.append("Invoice total must be greater than ₹0.00")

    if any(
        val < Decimal("0.00")
        for val in (subtotal_amount, cgst_amount, sgst_amount, igst_amount, tax_amount)
    ):
        math_issues.append("Subtotal and GST tax amounts cannot be negative")

    if subtotal_amount <= Decimal("0.00") and tax_amount > Decimal("0.00"):
        math_issues.append("Subtotal must be greater than ₹0.00 when GST tax is charged")

    if (cgst_amount > 0 or sgst_amount > 0) and igst_amount > 0:
        math_issues.append("Cannot charge both CGST/SGST and IGST on the same invoice")

    if (cgst_amount > 0) != (sgst_amount > 0):
        math_issues.append(
            f"Intra-state GST requires both CGST and SGST (got CGST ₹{cgst_amount:,.2f}, SGST ₹{sgst_amount:,.2f})"
        )
    elif cgst_amount > 0 and sgst_amount > 0 and abs(cgst_amount - sgst_amount) > tolerance:
        math_issues.append(
            f"CGST (₹{cgst_amount:,.2f}) and SGST (₹{sgst_amount:,.2f}) should match"
        )

    if component_sum > 0 and abs(component_sum - tax_amount) > tolerance:
        math_issues.append(
            f"CGST+SGST+IGST (₹{component_sum:,.2f}) differs from tax total (₹{tax_amount:,.2f})"
        )

    if subtotal_amount > 0 and abs((subtotal_amount + tax_amount) - total_amount) > tolerance:
        math_issues.append(
            f"Subtotal (₹{subtotal_amount:,.2f}) + Tax (₹{tax_amount:,.2f}) "
            f"does not match Total (₹{total_amount:,.2f})"
        )

    if tax_amount > 0 and subtotal_amount > 0:
        effective_rate = float((tax_amount / subtotal_amount) * Decimal("100"))
        nearest_slab = min(VALID_GST_SLABS, key=lambda s: abs(s - effective_rate))
        if abs(nearest_slab - effective_rate) > 1.75:
            math_issues.append(
                f"Effective GST rate ({effective_rate:.2f}%) is outside standard Indian GST slabs"
            )
        elif gst_rate_pct is not None and abs(float(gst_rate_pct) - effective_rate) > 2.0:
            math_issues.append(
                f"Stated GST rate ({gst_rate_pct:.1f}%) disagrees with effective rate ({effective_rate:.1f}%)"
            )

    if math_issues:
        math_status = "FAIL"
        math_message = "; ".join(math_issues)
    else:
        math_status = "PASS"
        if tax_amount > 0:
            rate_label = (
                f"{gst_rate_pct:.0f}%"
                if gst_rate_pct is not None
                else f"{float((tax_amount / subtotal_amount) * 100):.1f}%"
                if subtotal_amount > 0
                else "N/A"
            )
            math_message = (
                f"GST math verified (Tax ₹{tax_amount:,.2f} at ~{rate_label}, "
                f"Total ₹{total_amount:,.2f})"
            )
        else:
            math_message = f"Subtotal and total reconciled (₹{total_amount:,.2f}, zero GST)"

    gst_valid = gstin_status == "PASS" and math_status == "PASS"
    if high_value and not (gstin_res.is_present and gstin_res.is_valid):
        gst_valid = False

    return GSTComplianceEvaluation(
        gstin_status=gstin_status,
        gstin_message=gstin_message,
        math_status=math_status,
        math_message=math_message,
        gst_valid=gst_valid,
        gstin_validation=gstin_res,
    )
