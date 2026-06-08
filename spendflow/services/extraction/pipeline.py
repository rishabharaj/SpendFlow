from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from spendflow.config import Settings, get_settings
from spendflow.ml.categorizer import CATEGORIES, categorize_expense
from spendflow.services.extraction.gst_parser import parse_gst_invoice_text
from spendflow.services.extraction.local_ocr import extract_local_ocr
from spendflow.services.extraction.vision_llm import extract_with_vision_llm


@dataclass
class ExtractionResult:
    file_name: str
    file_path: str
    preview_image_path: str | None
    file_hash: str
    extraction_method: str
    ocr_confidence: float
    raw_ocr_text: str
    vendor_name: str
    vendor_gstin: str | None
    invoice_number: str | None
    invoice_date: date | None
    po_number: str | None
    category: str
    category_confidence: float
    category_source: str
    currency: str
    subtotal_amount: Decimal
    cgst_amount: Decimal
    sgst_amount: Decimal
    igst_amount: Decimal
    tax_amount: Decimal
    gst_rate_pct: float | None
    total_amount: Decimal
    line_items: list[dict[str, Any]] = field(default_factory=list)


def compute_sha256(file_path: str | Path) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _safe_decimal(val: Any, default: Decimal = Decimal("0.00")) -> Decimal:
    if val is None or val == "":
        return default
    try:
        cleaned = re.sub(r"^(?:₹|INR|RS\.?|RM|\$)\s*", "", str(val).strip(), flags=re.IGNORECASE)
        cleaned = cleaned.replace(",", "").strip()
        if not cleaned:
            return default
        return Decimal(cleaned).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return default


def _clean_optional_str(val: Any) -> str | None:
    if val is None:
        return None
    s = str(val).strip()
    if not s or s.lower() in {"null", "none", "n/a", "na", "nil", "-"}:
        return None
    return s


def _safe_date(val: Any) -> date | None:
    if isinstance(val, date):
        return val
    if not val or not isinstance(val, str):
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d %b %Y"):
        try:
            return datetime.strptime(val.strip(), fmt).date()
        except ValueError:
            continue
    return None


def run_extraction_pipeline(
    file_path: str | Path,
    *,
    settings: Settings | None = None,
    preview_dir: str | Path | None = None,
    extraction_mode_override: str | None = None,
) -> ExtractionResult:
    """
    Hybrid document extraction pipeline:
    1. Compute SHA-256 hash.
    2. Extract text & preview PNG via cross-platform local OCR (RapidOCR -> Tesseract / PyMuPDF).
    3. When extraction_mode allows ('hybrid' or 'vision') and API key is configured, run Vision LLM
       and merge structured fields with GST parser fallback.
    4. Run trained Scikit-Learn categorizer (TF-IDF + LogisticRegression).
    """
    cfg = settings or get_settings()
    path = Path(file_path)
    file_hash = compute_sha256(path)

    ocr_out = extract_local_ocr(path, preview_dir=preview_dir or cfg.upload_dir)
    parsed = parse_gst_invoice_text(ocr_out.text)

    method = ocr_out.method
    confidence = ocr_out.confidence
    raw_text = ocr_out.text
    vendor_name = parsed.vendor_name
    vendor_gstin = parsed.vendor_gstin
    invoice_number = parsed.invoice_number
    invoice_date = parsed.invoice_date
    po_number = parsed.po_number
    currency = parsed.currency
    subtotal_amount = parsed.subtotal_amount
    cgst_amount = parsed.cgst_amount
    sgst_amount = parsed.sgst_amount
    igst_amount = parsed.igst_amount
    tax_amount = parsed.tax_amount
    gst_rate_pct = parsed.gst_rate_pct
    total_amount = parsed.total_amount
    line_items = parsed.line_items

    mode = (extraction_mode_override or cfg.extraction_mode or "hybrid").lower()
    vision_input_image = ocr_out.preview_image_path or str(path)

    if mode in ("hybrid", "vision") and cfg.has_vision_api_key:
        vision_res = extract_with_vision_llm(vision_input_image, cfg)
        if vision_res is not None:
            vdata, vmethod = vision_res
            method = vmethod
            confidence = max(confidence, 0.94)
            raw_text = str(vdata.get("raw_text") or raw_text)
            vendor_name = _clean_optional_str(vdata.get("vendor_name")) or vendor_name
            vendor_gstin = _clean_optional_str(vdata.get("vendor_gstin")) or vendor_gstin
            invoice_number = _clean_optional_str(vdata.get("invoice_number")) or invoice_number
            invoice_date = _safe_date(vdata.get("invoice_date")) or invoice_date
            po_number = _clean_optional_str(vdata.get("po_number")) or po_number
            currency = str(vdata.get("currency") or currency or "INR")
            subtotal_amount = _safe_decimal(vdata.get("subtotal_amount"), subtotal_amount)
            cgst_amount = _safe_decimal(vdata.get("cgst_amount"), cgst_amount)
            sgst_amount = _safe_decimal(vdata.get("sgst_amount"), sgst_amount)
            igst_amount = _safe_decimal(vdata.get("igst_amount"), igst_amount)
            tax_amount = _safe_decimal(vdata.get("tax_amount"), tax_amount)
            if vdata.get("gst_rate_pct") is not None:
                try:
                    gst_rate_pct = float(vdata["gst_rate_pct"])
                except (TypeError, ValueError):
                    pass
            total_amount = _safe_decimal(vdata.get("total_amount"), total_amount)
            v_items = vdata.get("line_items")
            if isinstance(v_items, list) and v_items:
                line_items = v_items

    # Predict category with our Scikit-Learn TF-IDF + LogisticRegression model
    category, cat_conf, cat_source = categorize_expense(
        vendor_name=vendor_name,
        raw_text=raw_text,
        line_items=line_items,
        artifact_path=cfg.model_artifact_path,
    )
    if category not in CATEGORIES:
        category = "Other"

    return ExtractionResult(
        file_name=path.name,
        file_path=str(path),
        preview_image_path=ocr_out.preview_image_path,
        file_hash=file_hash,
        extraction_method=method,
        ocr_confidence=round(float(confidence), 4),
        raw_ocr_text=raw_text,
        vendor_name=vendor_name,
        vendor_gstin=vendor_gstin.strip().upper() if isinstance(vendor_gstin, str) and vendor_gstin.strip() else None,
        invoice_number=invoice_number.strip() if isinstance(invoice_number, str) and invoice_number.strip() else None,
        invoice_date=invoice_date,
        po_number=po_number.strip().upper() if isinstance(po_number, str) and po_number.strip() else None,
        category=category,
        category_confidence=cat_conf,
        category_source=cat_source,
        currency=currency,
        subtotal_amount=subtotal_amount,
        cgst_amount=cgst_amount,
        sgst_amount=sgst_amount,
        igst_amount=igst_amount,
        tax_amount=tax_amount,
        gst_rate_pct=gst_rate_pct,
        total_amount=total_amount,
        line_items=line_items,
    )
