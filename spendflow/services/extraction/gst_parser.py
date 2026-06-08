from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from spendflow.services.gst_utils import VALID_GST_SLABS

VALID_GSTIN_STRICT_RE = re.compile(r"\b([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z])\b")
EXPLICIT_GSTIN_RE = re.compile(
    r"GSTIN(?:/UIN)?[ \t]*[:#\-]?[ \t]*([A-Z0-9][A-Z0-9\- \t]{8,24})",
    re.IGNORECASE,
)
LABELED_GSTIN_RE = re.compile(
    r"GST[ \t]*(?:NO|IN|REG)?[ \t]*[:#\-]?[ \t]*([A-Z0-9][A-Z0-9\- \t]{11,24})",
    re.IGNORECASE,
)
INVOICE_NO_RE = re.compile(
    r"(?:TAX\s+INVOICE\s+NO|INVOICE\s*(?:NO|NUMBER|#)|INV\s*(?:NO|#)|BILL\s*(?:NO|#)|RECEIPT\s*(?:NO|#)|REF\s*(?:NO|#))\s*[:.\-#]?\s*([A-Z0-9][A-Z0-9\-/]{2,32})",
    re.IGNORECASE,
)
PO_NO_RE = re.compile(
    r"(?:P\.?\s*O\.?\s*(?:NO|NUMBER|REF|#)?|PURCHASE\s+ORDER\s*(?:NO|NUMBER|#)?)\s*[:.\-#]?\s*(P[O0][-/]?[A-Z0-9\-/]{3,24}|[A-Z0-9]{2,6}-[0-9]{4}-[0-9]{2,6})",
    re.IGNORECASE,
)
STANDALONE_PO_RE = re.compile(r"\b(P[O0]-\d{4}-\d{2,5})\b", re.IGNORECASE)

MONEY_TOKEN_RE = re.compile(r"(?:₹|INR|RS\.?|RM|\$)?\s*([0-9]{1,3}(?:,[0-9]{2,3})+(?:\.[0-9]{1,2})?|[0-9]+(?:\.[0-9]{1,2})?)")

DATE_PATTERNS: tuple[tuple[re.Pattern[str], tuple[str, ...]], ...] = (
    (
        re.compile(r"(?<!\d)((?:19|20)\d{2}\s*[-/.]\s*\d{1,2}\s*[-/.]\s*\d{1,2})(?!\d)"),
        ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d"),
    ),
    (
        re.compile(r"(?<!\d)(\d{1,2}\s*[-/.]\s*\d{1,2}\s*[-/.]\s*(?:(?:19|20)\d{2}))"),
        ("%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%m/%d/%Y", "%m-%d-%Y"),
    ),
    (
        re.compile(r"(?<!\d)(\d{1,2}\s*[-/.]\s*\d{1,2}\s*[-/.]\s*\d{2})(?!\d)"),
        ("%d/%m/%y", "%d-%m-%y", "%d.%m.%y"),
    ),
    (
        re.compile(r"\b(\d{1,2}[\s\-]+[A-Za-z]{3,9}[\s\-]+\d{2,4})\b"),
        ("%d %b %Y", "%d %B %Y", "%d %b %y", "%d %B %y"),
    ),
    (
        re.compile(r"\b([A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4})\b"),
        ("%b %d, %Y", "%B %d, %Y", "%b %d %Y", "%B %d %Y"),
    ),
)

HEADER_SKIP_WORDS = (
    "tax invoice",
    "retail invoice",
    "invoice",
    "bill of supply",
    "cash memo",
    "receipt",
    "original for recipient",
    "duplicate for supplier",
    "gstin",
    "gst no",
    "pan:",
    "cin:",
    "date",
    "invoice no",
    "bill to",
    "ship to",
    "sold by",
    "phone",
    "tel",
    "email",
    "www.",
    "http",
    "page ",
)

SUMMARY_SKIP_WORDS = (
    "subtotal",
    "sub total",
    "sub-total",
    "taxable",
    "cgst",
    "sgst",
    "igst",
    "utgst",
    "gst",
    "vat",
    "total",
    "grand total",
    "net payable",
    "amount due",
    "balance",
    "rounding",
    "round off",
    "discount",
    "paid",
    "change",
    "cash",
    "card",
    "upi",
)


@dataclass
class ParsedGSTInvoice:
    vendor_name: str = "Unknown Vendor"
    vendor_gstin: str | None = None
    invoice_number: str | None = None
    invoice_date: date | None = None
    po_number: str | None = None
    currency: str = "INR"
    subtotal_amount: Decimal = Decimal("0.00")
    cgst_amount: Decimal = Decimal("0.00")
    sgst_amount: Decimal = Decimal("0.00")
    igst_amount: Decimal = Decimal("0.00")
    tax_amount: Decimal = Decimal("0.00")
    gst_rate_pct: float | None = None
    total_amount: Decimal = Decimal("0.00")
    line_items: list[dict[str, Any]] = field(default_factory=list)


def _to_decimal(num_str: str) -> Decimal | None:
    cleaned = num_str.replace(",", "").strip()
    if not cleaned:
        return None
    try:
        val = Decimal(cleaned).quantize(Decimal("0.01"))
        return val
    except InvalidOperation:
        return None


def _extract_last_amount(line: str, require_decimal_or_currency: bool = False) -> Decimal | None:
    matches = list(MONEY_TOKEN_RE.finditer(line))
    candidates: list[Decimal] = []
    for m in matches:
        full = m.group(0)
        raw_num = m.group(1)
        # Skip percentages like 18% or 9 %
        end_pos = m.end()
        if line[end_pos:].lstrip().startswith("%"):
            continue
        if require_decimal_or_currency and "." not in raw_num and not any(
            sym in full.upper() for sym in ("₹", "INR", "RS", "RM", "$", ",")
        ):
            continue
        # Reject suspicious long IDs (phone/GSTIN/date digits without decimal)
        digits_only = raw_num.replace(",", "").replace(".", "")
        if "." not in raw_num and len(digits_only) >= 7:
            continue
        dec = _to_decimal(raw_num)
        if dec is not None:
            candidates.append(dec)
    return candidates[-1] if candidates else None


def parse_date_from_text(text: str) -> date | None:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    # Prioritize lines mentioning date
    ordered_lines = sorted(
        lines,
        key=lambda ln: 0 if re.search(r"\b(date|dt|dated)\b", ln, re.IGNORECASE) else 1,
    )
    for ln in ordered_lines:
        for pattern, fmts in DATE_PATTERNS:
            for match in pattern.finditer(ln):
                candidate = re.sub(r"\s*([-/.])\s*", r"\1", match.group(1).strip())
                if any(c.isalpha() for c in candidate):
                    candidate = re.sub(r"[\s\-]+", " ", candidate)
                for fmt in fmts:
                    try:
                        parsed = datetime.strptime(candidate, fmt).date()
                        if 2000 <= parsed.year <= 2035:
                            return parsed
                    except ValueError:
                        continue
    return None


VENDOR_CORP_RE = re.compile(
    r"(?:sdn\s*bhd|sdnbhd|pvt\s*ltd|pvtltd|\b(pvt|ltd|private|limited|llp|sdn|bhd|enterprise|trading|marketing|solutions|technologies|services|corp|inc|restaurant|restaurants|cafe|mart|store|bakery|hotel|airlines|petron|shell)\b)",
    re.IGNORECASE,
)


def parse_vendor_name(text: str) -> str:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    for ln in lines[:4]:
        m = re.match(r"^(?:vendor|supplier|sold\s*by|merchant)\s*[:\-]\s*(.+)$", ln, re.IGNORECASE)
        if m:
            candidate = m.group(1).strip(" :-|")
            if len(candidate) >= 3:
                return candidate[:160]

    candidates: list[str] = []
    for ln in lines[:10]:
        cleaned = re.sub(r"\s{2,}", " ", ln).strip(" :-|*")
        low = cleaned.lower()
        if len(cleaned) < 3:
            continue
        if any(low == w or low.startswith(w + " ") or low.startswith(w + ":") for w in HEADER_SKIP_WORDS):
            continue
        if any(bad in low for bad in ("gstin", "gst no", "rocno", "roc no", "invoice", "tel:", "ph:", "fax", "email", "www.", "copy", "formerly known")):
            continue
        if re.fullmatch(r"[\d\W()\-]+", cleaned):
            continue
        if re.search(r"\b\d{5,6}\b", cleaned) and any(
            w in low for w in ("road", "street", "jalan", "floor", "sector", "phase", "bengaluru", "mumbai", "delhi", "pin", "johor", "selangor")
        ):
            continue
        if sum(c.isalpha() for c in cleaned) >= 3:
            candidates.append(cleaned[:160])

    for cand in candidates:
        if VENDOR_CORP_RE.search(cand):
            return cand
    return candidates[0] if candidates else "Unknown Vendor"


def parse_gstin_from_text(text: str) -> str | None:
    upper = text.upper()
    # First check explicit GSTIN label on the same line so malformed/truncated GSTINs are captured!
    for m in EXPLICIT_GSTIN_RE.finditer(upper):
        segment = re.split(r" {2,}|\t", m.group(1))[0]
        token = re.sub(r"[^A-Z0-9]", "", segment)
        if len(token) >= 15:
            candidate = token[:15]
            if re.match(r"^[0-9]{2}[A-Z0-9]{13}$", candidate) and not candidate.isdigit():
                return candidate
        elif 10 <= len(token) < 15 and re.match(r"^[0-9]{2}[A-Z]{2,}[A-Z0-9]*$", token):
            return token

    for m in LABELED_GSTIN_RE.finditer(upper):
        segment = re.split(r" {2,}|\t", m.group(1))[0]
        token = re.sub(r"[^A-Z0-9]", "", segment)
        if len(token) >= 15:
            candidate = token[:15]
            if re.match(r"^[0-9]{2}[A-Z]{3,}[A-Z0-9]+$", candidate):
                return candidate

    strict = VALID_GSTIN_STRICT_RE.search(upper)
    if strict:
        return strict.group(1)
    return None


def parse_line_items(text: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for raw_ln in text.splitlines():
        ln = raw_ln.strip()
        if not ln or len(ln) < 5:
            continue
        low = ln.lower()
        if any(w in low for w in SUMMARY_SKIP_WORDS):
            continue
        if any(w in low for w in ("gstin", "invoice", "date", "po ", "address", "hsn/sac", "description")):
            continue
        amt = _extract_last_amount(ln, require_decimal_or_currency=True)
        if amt is None or amt <= Decimal("0.00"):
            continue
        desc = re.sub(r"(?:₹|INR|RS\.?)\s*[0-9,]+(?:\.[0-9]{1,2})?", "", ln, flags=re.IGNORECASE)
        desc = re.sub(r"\s+[0-9,]+(?:\.[0-9]{1,2})\s*$", "", desc).strip(" -|:\t")
        if len(desc) >= 3 and sum(c.isalpha() for c in desc) >= 2:
            items.append(
                {
                    "description": desc[:120],
                    "quantity": 1.0,
                    "unit_price": float(amt),
                    "amount": float(amt),
                }
            )
    return items[:25]


def parse_gst_invoice_text(text: str) -> ParsedGSTInvoice:
    """Parse raw OCR or PDF text into Indian GST invoice / receipt fields."""
    if not text or not text.strip():
        return ParsedGSTInvoice()

    result = ParsedGSTInvoice()
    result.vendor_name = parse_vendor_name(text)
    result.vendor_gstin = parse_gstin_from_text(text)
    result.invoice_date = parse_date_from_text(text)

    inv_match = INVOICE_NO_RE.search(text)
    if inv_match:
        candidate = inv_match.group(1).strip(" .:-")
        if candidate.upper() not in {"DATE", "NUMBER", "NO", "TOTAL"}:
            result.invoice_number = candidate

    po_match = PO_NO_RE.search(text) or STANDALONE_PO_RE.search(text)
    if po_match:
        po_val = po_match.group(1).strip().upper()
        result.po_number = re.sub(r"^P0(?=[-/0-9])", "PO", po_val)

    if "RM" in text.upper() and "₹" not in text and "INR" not in text.upper():
        result.currency = "INR"

    subtotal = Decimal("0.00")
    cgst = Decimal("0.00")
    sgst = Decimal("0.00")
    igst = Decimal("0.00")
    generic_tax = Decimal("0.00")
    grand_total = Decimal("0.00")
    total_candidates: list[tuple[int, Decimal]] = []
    detected_rates: list[float] = []

    for raw_ln in text.splitlines():
        ln = re.sub(r"\s+", " ", raw_ln).strip()
        if not ln:
            continue
        low = ln.lower()

        for rate_m in re.finditer(r"(\d{1,2}(?:\.\d{1,2})?)\s*%", ln):
            try:
                detected_rates.append(float(rate_m.group(1)))
            except ValueError:
                pass

        if re.search(r"\b(sub[\s\-]?total|taxable\s*(?:value|amount|total)|net\s*value)\b", low):
            val = _extract_last_amount(ln)
            if val is not None and val > Decimal("0"):
                subtotal = val
                continue

        if "cgst" in low:
            val = _extract_last_amount(ln)
            if val is not None:
                cgst = val
                continue

        if "sgst" in low or "utgst" in low:
            val = _extract_last_amount(ln)
            if val is not None:
                sgst = val
                continue

        if "igst" in low:
            val = _extract_last_amount(ln)
            if val is not None:
                igst = val
                continue

        if re.search(r"\b(total\s*gst|gst\s*amount|total\s*tax|tax\s*amount|gst\s*@?\s*\(?\d+(?:\.\d+)?%?\)?|^gst\b)", low) and "gstin" not in low and "incl" not in low and "inc." not in low:
            val = _extract_last_amount(ln)
            if val is not None and val >= Decimal("0"):
                generic_tax = val
                continue

        if any(
            k in low
            for k in (
                "grand total",
                "invoice total",
                "total payable",
                "net payable",
                "amount payable",
                "total incl",
                "total inclusive",
                "total rm inc",
                "total amount",
                "total rounded",
            )
        ):
            if not any(bad in low for bad in ("qty", "items", "units", "excl", "exclude")):
                val = _extract_last_amount(ln)
                if val is not None and val > Decimal("0"):
                    total_candidates.append((10, val))
                    continue

        if re.search(r"\btotal\b", low) and not any(
            bad in low
            for bad in (
                "sub",
                "subtotal",
                "qty",
                "quantity",
                "items",
                "units",
                "total tax",
                "total gst",
                "excl",
                "exclude",
                "discount",
                "savings",
            )
        ):
            if "gst" in low and not any(inc in low for inc in ("incl", "inc.", "inclusive")):
                continue
            val = _extract_last_amount(ln)
            if val is not None and val > Decimal("0"):
                total_candidates.append((5, val))

    if total_candidates:
        # Prefer highest priority (e.g. Grand Total > plain Total), and if tied, the last/largest reasonable amount
        total_candidates.sort(key=lambda item: (item[0], item[1]))
        grand_total = total_candidates[-1][1]

    component_tax = cgst + sgst + igst
    tax_amount = component_tax if component_tax > Decimal("0.00") else generic_tax

    # Reconcile missing subtotal or total cleanly
    if grand_total == Decimal("0.00") and subtotal > Decimal("0.00"):
        grand_total = subtotal + tax_amount
    if subtotal == Decimal("0.00") and grand_total > Decimal("0.00"):
        if tax_amount > Decimal("0.00") and grand_total > tax_amount:
            subtotal = grand_total - tax_amount
        else:
            subtotal = grand_total

    # Fallback: if no labeled total was found, inspect decimal currency figures in bottom 2/3 of receipt
    if grand_total == Decimal("0.00"):
        all_lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        start_idx = len(all_lines) // 3
        decimals_found: list[Decimal] = []
        for ln in all_lines[start_idx:]:
            low = ln.lower()
            if any(bad in low for bad in ("km ", "tel", "fax", "roc", "gstin", "gst no", "gst id", "jalan", "street")):
                continue
            amt = _extract_last_amount(ln, require_decimal_or_currency=True)
            if amt is not None and amt > Decimal("0.00"):
                decimals_found.append(amt)
        if decimals_found:
            grand_total = max(decimals_found)
            if subtotal == Decimal("0.00"):
                subtotal = grand_total - tax_amount if grand_total > tax_amount else grand_total

    gst_rate_pct: float | None = None
    if tax_amount > Decimal("0.00") and subtotal > Decimal("0.00"):
        eff = float((tax_amount / subtotal) * Decimal("100"))
        nearest = min(VALID_GST_SLABS, key=lambda s: abs(s - eff))
        if abs(nearest - eff) <= 1.5:
            gst_rate_pct = nearest
        else:
            gst_rate_pct = round(eff, 2)
    elif detected_rates:
        # e.g., CGST 9% + SGST 9% -> 18%
        if len(detected_rates) >= 2 and abs(detected_rates[0] - detected_rates[1]) < 0.1 and detected_rates[0] in (2.5, 6.0, 9.0, 14.0):
            gst_rate_pct = detected_rates[0] * 2
        elif detected_rates[0] in VALID_GST_SLABS:
            gst_rate_pct = detected_rates[0]

    result.subtotal_amount = subtotal.quantize(Decimal("0.01"))
    result.cgst_amount = cgst.quantize(Decimal("0.01"))
    result.sgst_amount = sgst.quantize(Decimal("0.01"))
    result.igst_amount = igst.quantize(Decimal("0.01"))
    result.tax_amount = tax_amount.quantize(Decimal("0.01"))
    result.gst_rate_pct = gst_rate_pct
    result.total_amount = grand_total.quantize(Decimal("0.01"))
    result.line_items = parse_line_items(text)
    return result
