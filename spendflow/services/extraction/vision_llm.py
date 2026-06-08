from __future__ import annotations

import base64
import json
import logging
import mimetypes
from pathlib import Path
from typing import Any

from spendflow.config import Settings

logger = logging.getLogger(__name__)

VISION_PROMPT = """You are an expert Indian GST invoice and expense receipt extraction engine.
Extract the following fields strictly as valid JSON (no markdown fences):
{
  "vendor_name": "string",
  "vendor_gstin": "15-char Indian GSTIN or null",
  "invoice_number": "string or null",
  "invoice_date": "YYYY-MM-DD or null",
  "po_number": "PO reference string or null",
  "currency": "INR",
  "subtotal_amount": number,
  "cgst_amount": number,
  "sgst_amount": number,
  "igst_amount": number,
  "tax_amount": number,
  "gst_rate_pct": number or null,
  "total_amount": number,
  "category": "one of: Meals, Travel, Office Supplies, Software & SaaS, Cloud & Infra, Hardware, Marketing, Professional Services, Other",
  "line_items": [{"description": "string", "quantity": number, "unit_price": number, "amount": number}],
  "raw_text": "full faithful transcription of the receipt text"
}
Return only JSON.
"""


def _strip_json_fences(raw: str) -> str:
    txt = raw.strip()
    if txt.startswith("```"):
        lines = txt.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        txt = "\n".join(lines).strip()
    return txt


def _parse_json_payload(raw_text: str) -> dict[str, Any] | None:
    try:
        cleaned = _strip_json_fences(raw_text)
        data = json.loads(cleaned)
        if isinstance(data, dict):
            return data
        if isinstance(data, list) and data and isinstance(data[0], dict):
            return data[0]
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        logger.warning("Failed to parse Vision LLM JSON: %s", exc)
    return None


def extract_with_vision_llm(
    image_path: str | Path,
    settings: Settings,
) -> tuple[dict[str, Any], str] | None:
    """
    Attempt structured receipt extraction using Gemini or OpenAI Vision models.
    Returns (parsed_dict, method_name) or None when API keys are unconfigured or extraction fails.
    """
    path = Path(image_path)
    if not path.exists() or path.suffix.lower() == ".pdf":
        return None

    mime_type, _ = mimetypes.guess_type(str(path))
    if not mime_type or not mime_type.startswith("image/"):
        mime_type = "image/png"
    image_bytes = path.read_bytes()

    # 1. Try Gemini via google-genai SDK
    if settings.gemini_api_key.strip():
        try:
            from google import genai
            from google.genai import types

            gemini_client = genai.Client(api_key=settings.gemini_api_key.strip())
            response = gemini_client.models.generate_content(
                model=settings.gemini_model,
                contents=[
                    types.Content(
                        role="user",
                        parts=[
                            types.Part.from_bytes(data=image_bytes, mime_type=mime_type),
                            types.Part.from_text(text=VISION_PROMPT),
                        ],
                    )
                ],
                config=types.GenerateContentConfig(
                    temperature=0.0,
                    response_mime_type="application/json",
                ),
            )
            text = getattr(response, "text", "") or ""
            parsed = _parse_json_payload(text)
            if parsed is not None:
                return parsed, "vision_gemini"
        except Exception as exc:
            logger.warning("Gemini Vision extraction fallback triggered: %s", exc)

    # 2. Try OpenAI Vision via openai SDK
    if settings.openai_api_key.strip():
        try:
            from openai import OpenAI

            openai_client = OpenAI(api_key=settings.openai_api_key.strip())
            b64 = base64.b64encode(image_bytes).decode("ascii")
            completion = openai_client.chat.completions.create(
                model=settings.openai_model,
                temperature=0.0,
                response_format={"type": "json_object"},
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": VISION_PROMPT},
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:{mime_type};base64,{b64}"},
                            },
                        ],
                    }
                ],
            )
            content = completion.choices[0].message.content or ""
            parsed = _parse_json_payload(content)
            if parsed is not None:
                return parsed, "vision_openai"
        except Exception as exc:
            logger.warning("OpenAI Vision extraction fallback triggered: %s", exc)

    return None
