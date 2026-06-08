from __future__ import annotations

from datetime import date
from decimal import Decimal

from spendflow.services.extraction.gst_parser import parse_gst_invoice_text
from spendflow.services.gst_utils import make_valid_gstin


def test_parse_indian_cgst_sgst_invoice() -> None:
    gstin = make_valid_gstin("33AAACZ1234A1Z")
    sample = f"""
    TAX INVOICE
    Zoho Corporation Pvt Ltd
    GSTIN: {gstin}
    Invoice No: INV-ZOHO-2026-101
    Invoice Date: 14/02/2026
    Zoho Books Annual Plan       7,000.00
    Sub Total:                   7,000.00
    CGST @ 9%:                     630.00
    SGST @ 9%:                     630.00
    Grand Total:                 8,260.00
    """
    parsed = parse_gst_invoice_text(sample)
    assert parsed.vendor_name == "Zoho Corporation Pvt Ltd"
    assert parsed.vendor_gstin == gstin
    assert parsed.invoice_number == "INV-ZOHO-2026-101"
    assert parsed.invoice_date == date(2026, 2, 14)
    assert parsed.subtotal_amount == Decimal("7000.00")
    assert parsed.cgst_amount == Decimal("630.00")
    assert parsed.sgst_amount == Decimal("630.00")
    assert parsed.tax_amount == Decimal("1260.00")
    assert parsed.gst_rate_pct == 18.0
    assert parsed.total_amount == Decimal("8260.00")


def test_parse_igst_po_invoice_and_invalid_gstin_captured() -> None:
    sample = """
    TAX INVOICE
    Dell Technologies India Pvt Ltd
    GSTIN: 29AAACD1928K1Z0
    Invoice No: INV-DELL-99
    Date: 2026-03-01
    PO No: PO-2026-103
    Sub Total: 1,00,000.00
    IGST @ 18%: 18,000.00
    Total Payable: 1,18,000.00
    """
    parsed = parse_gst_invoice_text(sample)
    assert parsed.vendor_name == "Dell Technologies India Pvt Ltd"
    # Invalid checksum GSTIN MUST still be extracted so PolicyAgent catches it!
    assert parsed.vendor_gstin == "29AAACD1928K1Z0"
    assert parsed.po_number == "PO-2026-103"
    assert parsed.invoice_date == date(2026, 3, 1)
    assert parsed.subtotal_amount == Decimal("100000.00")
    assert parsed.igst_amount == Decimal("18000.00")
    assert parsed.total_amount == Decimal("118000.00")


def test_gstin_boundary_hyphen_date_and_percent_spacing() -> None:
    # Truncated 14-char GSTIN must NOT borrow characters across newline; hyphenated month date must parse
    sample1 = """
    TAX INVOICE
    Acme Services Pvt Ltd
    GSTIN: 27AAICA3891C1Z
    Invoice Date: 14-Feb-2026
    Sub Total: 10,000.00
    Add: GST @ 18%: 1,800.00
    Grand Total: 11,800.00
    """
    p1 = parse_gst_invoice_text(sample1)
    assert p1.vendor_gstin == "27AAICA3891C1Z"
    assert p1.invoice_date == date(2026, 2, 14)
    assert p1.tax_amount == Decimal("1800.00")
    assert p1.total_amount == Decimal("11800.00")

    # Short 12-char explicit GSTIN must be captured for PolicyAgent validation; space before % ignored
    sample2 = """
    Local Mart
    GSTIN: 29ABCDE1234F
    CGST @ 9 %: 45.00
    SGST @ 9 %: 45.00
    Total: 590.00
    """
    p2 = parse_gst_invoice_text(sample2)
    assert p2.vendor_gstin == "29ABCDE1234F"
    assert p2.cgst_amount == Decimal("45.00")
    assert p2.sgst_amount == Decimal("45.00")

    # Foreign 12-digit GST Reg No (e.g., SROIE Malaysia) must NOT be misread as Indian GSTIN
    sample3 = """
    99 SPEED MART SDN BHD
    GST Reg No: 000181747712
    TAX INVOICE
    Total Incl. GST: 45.20
    """
    p3 = parse_gst_invoice_text(sample3)
    assert p3.vendor_gstin is None
    assert p3.total_amount == Decimal("45.20")
