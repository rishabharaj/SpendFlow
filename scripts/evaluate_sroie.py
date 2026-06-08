from __future__ import annotations

import argparse
import json
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from PIL import Image

from spendflow.config import get_settings
from spendflow.services.extraction.gst_parser import parse_gst_invoice_text
from spendflow.services.extraction.local_ocr import (
    _get_rapidocr_engine,
    _group_rapidocr_boxes,
    preprocess_pil_image,
)
from spendflow.services.extraction.vision_llm import extract_with_vision_llm


@dataclass
class FieldScore:
    tp: int = 0
    fp: int = 0
    fn: int = 0

    @property
    def precision(self) -> float:
        denom = self.tp + self.fp
        return round(self.tp / denom, 4) if denom > 0 else 0.0

    @property
    def recall(self) -> float:
        denom = self.tp + self.fn
        return round(self.tp / denom, 4) if denom > 0 else 0.0

    @property
    def f1(self) -> float:
        p, r = self.precision, self.recall
        return round((2 * p * r) / (p + r), 4) if (p + r) > 0 else 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "tp": self.tp,
            "fp": self.fp,
            "fn": self.fn,
            "precision": self.precision,
            "recall": self.recall,
            "f1": self.f1,
        }


def _norm_vendor(val: str | None) -> str:
    txt = (val or "").upper().strip()
    txt = re.sub(r"[^A-Z0-9\s]", " ", txt)
    txt = re.sub(r"\s+", " ", txt).strip()
    return txt


def _vendors_match(pred: str | None, gt: str | None) -> bool:
    p = _norm_vendor(pred)
    g = _norm_vendor(gt)
    if not p or not g:
        return False
    p_nospace = p.replace(" ", "")
    g_nospace = g.replace(" ", "")
    if p == g or p_nospace == g_nospace:
        return True
    if g in p or g_nospace in p_nospace:
        return True
    if (p in g or p_nospace in g_nospace) and len(p_nospace) >= max(5, int(len(g_nospace) * 0.45)):
        return True
    if SequenceMatcher(None, p_nospace, g_nospace).ratio() >= 0.86:
        return True
    p_tokens = set(p.split())
    g_tokens = set(g.split())
    if not g_tokens:
        return False
    overlap = len(p_tokens & g_tokens) / max(len(g_tokens), len(p_tokens))
    return overlap >= 0.75


def _norm_date(val: str | None) -> str:
    if not val:
        return ""
    s = str(val).strip()
    for fmt in (
        "%Y-%m-%d",
        "%d/%m/%Y",
        "%d-%m-%Y",
        "%d/%m/%y",
        "%d-%m-%y",
        "%d %b %Y",
        "%d %B %Y",
        "%d %b %y",
        "%m/%d/%Y",
    ):
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return re.sub(r"\s+", "", s.upper())


def _norm_total(val: str | Decimal | float | None) -> str:
    if val is None:
        return ""
    cleaned = re.sub(r"[^0-9.]", "", str(val))
    if not cleaned:
        return ""
    try:
        return f"{Decimal(cleaned).quantize(Decimal('0.01'))}"
    except (InvalidOperation, ValueError):
        return ""


def _extract_baseline_and_spendflow(
    image: Image.Image,
) -> tuple[tuple[str, str, str], tuple[str, str, str]]:
    """
    Run RapidOCR once per receipt and evaluate both:
    - Baseline: flat ungrouped lines + naive single-pattern regexes
    - Final SpendFlow: spatial row-grouped text + Indian GST / receipt parser + normalization
    """
    engine = _get_rapidocr_engine()
    img_bgr = preprocess_pil_image(image)
    detections, _ = engine(img_bgr)
    if not detections:
        return ("", "", ""), ("", "", "")

    flat_lines = [
        str(det[1]).strip() for det in detections if det and len(det) >= 2 and str(det[1]).strip()
    ]
    raw_flat = "\n".join(flat_lines)

    # Baseline (naive regex)
    b_vendor = ""
    for ln in flat_lines[:5]:
        if sum(c.isalpha() for c in ln) >= 3 and not re.match(
            r"^(TAX|RECEIPT|INVOICE)", ln.strip(), re.I
        ):
            b_vendor = ln.strip()
            break
    date_m = re.search(r"\b(\d{2}/\d{2}/\d{4})\b", raw_flat)
    b_date = date_m.group(1) if date_m else ""
    total_m = re.search(
        r"TOTAL\s*[:\-]?\s*(?:RM|INR|RS\.?)?\s*(\d+\.\d{2})", raw_flat, re.IGNORECASE
    )
    b_total = total_m.group(1) if total_m else ""

    # Final SpendFlow (spatial row-grouping + full GST/receipt parser + canonical formatting)
    grouped_lines, _ = _group_rapidocr_boxes(detections)
    grouped_text = "\n".join(grouped_lines)
    parsed = parse_gst_invoice_text(grouped_text)
    f_vendor = parsed.vendor_name if parsed.vendor_name != "Unknown Vendor" else ""
    f_date = parsed.invoice_date.strftime("%Y-%m-%d") if parsed.invoice_date else ""
    f_total = f"{parsed.total_amount:.2f}" if parsed.total_amount > Decimal("0.00") else ""

    return (b_vendor, b_date, b_total), (f_vendor, f_date, f_total)


def _score_field(score: FieldScore, pred: str, gt: str, matcher: Any) -> None:
    if not gt:
        return
    if not pred:
        score.fn += 1
    elif matcher(pred, gt):
        score.tp += 1
    else:
        score.fp += 1
        score.fn += 1


def evaluate_sroie(*, limit: int = 100, output_json: str = "reports/sroie_evaluation.json") -> dict[str, Any]:
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    from datasets import load_dataset

    settings = get_settings()
    ds = load_dataset("rth/sroie-2019-v2", split="test")
    total_available = len(ds)
    eval_count = min(limit, total_available) if limit > 0 else total_available

    baseline_scores = {"vendor": FieldScore(), "date": FieldScore(), "total": FieldScore()}
    final_scores = {"vendor": FieldScore(), "date": FieldScore(), "total": FieldScore()}
    vision_scores = {"vendor": FieldScore(), "date": FieldScore(), "total": FieldScore()}

    vision_evaluated = settings.has_vision_api_key
    tmp_dir = Path("data/sroie_eval_tmp")
    if vision_evaluated:
        tmp_dir.mkdir(parents=True, exist_ok=True)

    started = time.perf_counter()
    print(f"Starting SROIE evaluation on {eval_count}/{total_available} test receipts...", flush=True)
    for idx in range(eval_count):
        if idx > 0 and idx % 25 == 0:
            print(f"  Evaluated {idx}/{eval_count} receipts ({time.perf_counter() - started:.1f}s)...", flush=True)
        row = ds[idx]
        image: Image.Image = row["image"]
        entities = (row.get("objects") or {}).get("entities") or {}
        gt_vendor = str(entities.get("company") or "").strip()
        gt_date = _norm_date(str(entities.get("date") or "").strip())
        gt_total = _norm_total(str(entities.get("total") or "").strip())

        # 1 & 2. Baseline (flat OCR + naive regex) vs SpendFlow (row-grouped OCR + parser + normalization)
        (b_vendor, b_date, b_total), (f_vendor, f_date, f_total) = _extract_baseline_and_spendflow(
            image
        )
        _score_field(baseline_scores["vendor"], b_vendor, gt_vendor, _vendors_match)
        _score_field(baseline_scores["date"], _norm_date(b_date), gt_date, lambda a, b: a == b)
        _score_field(baseline_scores["total"], _norm_total(b_total), gt_total, lambda a, b: a == b)

        _score_field(final_scores["vendor"], f_vendor, gt_vendor, _vendors_match)
        _score_field(final_scores["date"], _norm_date(f_date), gt_date, lambda a, b: a == b)
        _score_field(final_scores["total"], _norm_total(f_total), gt_total, lambda a, b: a == b)

        # 3. Hybrid Vision LLM + Validation (if API key configured)
        if vision_evaluated:
            img_path = tmp_dir / f"sroie_{idx}.jpg"
            try:
                image.save(img_path)
                v_res = extract_with_vision_llm(img_path, settings)
            finally:
                img_path.unlink(missing_ok=True)
            if v_res is not None:
                vdata, _ = v_res
                v_vendor = str(vdata.get("vendor_name") or f_vendor)
                v_date = _norm_date(str(vdata.get("invoice_date") or f_date))
                v_total = _norm_total(vdata.get("total_amount") or f_total)
            else:
                v_vendor, v_date, v_total = f_vendor, f_date, f_total
            _score_field(vision_scores["vendor"], v_vendor, gt_vendor, _vendors_match)
            _score_field(vision_scores["date"], _norm_date(v_date), gt_date, lambda a, b: a == b)
            _score_field(vision_scores["total"], _norm_total(v_total), gt_total, lambda a, b: a == b)

    elapsed = round(time.perf_counter() - started, 2)

    report: dict[str, Any] = {
        "dataset": "rth/sroie-2019-v2 (test split)",
        "evaluated_receipts": eval_count,
        "total_test_receipts": total_available,
        "elapsed_seconds": elapsed,
        "vision_llm_configured": vision_evaluated,
        "baseline_ocr_regex": {k: v.to_dict() for k, v in baseline_scores.items()},
        "final_ocr_parser_validation": {k: v.to_dict() for k, v in final_scores.items()},
        "final_vision_llm_validation": (
            {k: v.to_dict() for k, v in vision_scores.items()}
            if vision_evaluated
            else "Not evaluated (GEMINI_API_KEY / OPENAI_API_KEY not configured)"
        ),
    }

    out_file = Path(output_json)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate SpendFlow extraction F1 on SROIE 2019 test set.")
    parser.add_argument("--limit", type=int, default=347, help="Number of SROIE test receipts to evaluate (default: all 347)")
    parser.add_argument("--output", type=str, default="reports/sroie_evaluation.json", help="Output JSON report path")
    args = parser.parse_args()

    report = evaluate_sroie(limit=args.limit, output_json=args.output)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
