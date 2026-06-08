from __future__ import annotations

import sys
import types
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from spendflow.config import Settings
from spendflow.services.extraction.local_ocr import extract_ocr_from_image, run_tesseract_on_image
from spendflow.services.extraction.pipeline import run_extraction_pipeline
from spendflow.services.extraction.vision_llm import extract_with_vision_llm
from spendflow.services.gst_utils import make_valid_gstin


def test_rapidocr_failure_falls_back_to_tesseract(monkeypatch: pytest.MonkeyPatch) -> None:
    img = Image.new("RGB", (400, 200), color=(255, 255, 255))

    monkeypatch.setattr("spendflow.services.extraction.local_ocr.run_rapidocr_on_image", lambda _im: None)
    monkeypatch.setattr("spendflow.services.extraction.local_ocr._is_tesseract_available", lambda: True)

    fake_pytesseract = types.ModuleType("pytesseract")
    fake_pytesseract.Output = types.SimpleNamespace(DICT="dict")  # type: ignore[attr-defined]
    fake_pytesseract.image_to_data = lambda *_a, **_kw: {  # type: ignore[attr-defined]
        "text": [None, "TAX", "INVOICE", "", "Zoho", "8260.00"],
        "block_num": [1, 1, 1, 1, 1, 1],
        "par_num": [1, 1, 1, 1, 1, 1],
        "line_num": [1, 1, 1, 1, 2, 2],
        "conf": ["-1", "92", "90", "-1", "88", "95"],
    }
    monkeypatch.setitem(sys.modules, "pytesseract", fake_pytesseract)

    out = extract_ocr_from_image(img)
    assert out.method == "tesseract"
    assert "TAX INVOICE" in out.text
    assert "None" not in out.text
    assert out.confidence > 0.85

    direct = run_tesseract_on_image(img)
    assert direct is not None
    assert direct.method == "tesseract"


def test_vision_llm_gemini_and_openai_mocks_and_pipeline_cleaning(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    img_path = tmp_path / "receipt.png"
    Image.new("RGB", (600, 400), color=(255, 255, 255)).save(img_path)
    pdf_path = tmp_path / "doc.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 dummy")

    gstin = make_valid_gstin("27AAICA3891C1Z")

    # 1. PDF path must be safely skipped by extract_with_vision_llm
    settings_gemini = Settings(
        gemini_api_key="fake-gemini-key",
        openai_api_key="",
        upload_dir=str(tmp_path / "up"),
        sample_dir=str(tmp_path / "samp"),
        model_artifact_path=str(Path("spendflow/ml/artifacts/expense_categorizer.joblib").resolve()),
    )
    assert extract_with_vision_llm(pdf_path, settings_gemini) is None

    # 2. Mock Gemini returning fenced JSON with "null" strings and ₹ formatted currency
    gemini_payload = (
        "```json\n"
        "{\n"
        '  "vendor_name": "Amazon Web Services India Pvt Ltd",\n'
        f'  "vendor_gstin": "{gstin}",\n'
        '  "invoice_number": "INV-GEM-101",\n'
        '  "invoice_date": "2026-03-01",\n'
        '  "po_number": "null",\n'
        '  "currency": "INR",\n'
        '  "subtotal_amount": "₹5,000.00",\n'
        '  "cgst_amount": 0,\n'
        '  "sgst_amount": 0,\n'
        '  "igst_amount": "900.00",\n'
        '  "tax_amount": "900.00",\n'
        '  "gst_rate_pct": 18,\n'
        '  "total_amount": "₹5,900.00",\n'
        '  "line_items": [{"description": "AWS EC2 Cloud", "quantity": 1, "unit_price": 5000, "amount": 5000}],\n'
        '  "raw_text": "AWS EC2 Cloud Compute 5900"\n'
        "}\n"
        "```"
    )

    class _FakeGeminiModels:
        def generate_content(self, **_kwargs: Any) -> Any:
            return types.SimpleNamespace(text=gemini_payload)

    class _FakeGeminiClient:
        def __init__(self, **_kwargs: Any) -> None:
            self.models = _FakeGeminiModels()

    fake_google = types.ModuleType("google")
    fake_genai = types.ModuleType("google.genai")
    fake_genai.Client = _FakeGeminiClient  # type: ignore[attr-defined]
    fake_genai.types = types.SimpleNamespace(  # type: ignore[attr-defined]
        Content=lambda **kw: kw,
        Part=types.SimpleNamespace(from_bytes=lambda **kw: kw, from_text=lambda **kw: kw),
        GenerateContentConfig=lambda **kw: kw,
    )
    fake_google.genai = fake_genai  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "google", fake_google)
    monkeypatch.setitem(sys.modules, "google.genai", fake_genai)
    monkeypatch.setattr("spendflow.services.extraction.local_ocr.run_rapidocr_on_image", lambda _im: None)
    monkeypatch.setattr("spendflow.services.extraction.local_ocr._is_tesseract_available", lambda: False)

    res = run_extraction_pipeline(img_path, settings=settings_gemini, extraction_mode_override="hybrid")
    assert res.extraction_method == "vision_gemini"
    assert res.vendor_name == "Amazon Web Services India Pvt Ltd"
    assert res.vendor_gstin == gstin
    assert res.po_number is None  # "null" sanitized to None!
    assert res.subtotal_amount == Decimal("5000.00")
    assert res.total_amount == Decimal("5900.00")
    assert res.category == "Cloud & Infra"

    # 3. Mock OpenAI fallback when Gemini key is empty
    openai_payload = (
        '[{"vendor_name": "Zoho Corporation Pvt Ltd", "vendor_gstin": "none", '
        '"invoice_number": "INV-OAI-202", "invoice_date": "2026-03-02", '
        '"subtotal_amount": 3000, "cgst_amount": 270, "sgst_amount": 270, '
        '"igst_amount": 0, "tax_amount": 540, "total_amount": 3540, '
        '"raw_text": "Zoho Books SaaS subscription"}]'
    )

    class _FakeOpenAI:
        def __init__(self, **_kwargs: Any) -> None:
            self.chat = types.SimpleNamespace(
                completions=types.SimpleNamespace(
                    create=lambda **_ckw: types.SimpleNamespace(
                        choices=[
                            types.SimpleNamespace(
                                message=types.SimpleNamespace(content=openai_payload)
                            )
                        ]
                    )
                )
            )

    fake_openai = types.ModuleType("openai")
    fake_openai.OpenAI = _FakeOpenAI  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "openai", fake_openai)

    settings_openai = Settings(
        gemini_api_key="",
        openai_api_key="fake-openai-key",
        upload_dir=str(tmp_path / "up"),
        sample_dir=str(tmp_path / "samp"),
        model_artifact_path=str(Path("spendflow/ml/artifacts/expense_categorizer.joblib").resolve()),
    )
    res_oai = run_extraction_pipeline(img_path, settings=settings_openai, extraction_mode_override="vision")
    assert res_oai.extraction_method == "vision_openai"
    assert res_oai.vendor_gstin is None  # "none" sanitized to None!
    assert res_oai.total_amount == Decimal("3540.00")
    assert res_oai.category == "Software & SaaS"
