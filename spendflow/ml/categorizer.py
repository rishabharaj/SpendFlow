from __future__ import annotations

import json
import logging
from functools import lru_cache
from pathlib import Path
from typing import Any

import joblib

from spendflow.config import get_settings

logger = logging.getLogger(__name__)

CATEGORIES: tuple[str, ...] = (
    "Meals",
    "Travel",
    "Office Supplies",
    "Software & SaaS",
    "Cloud & Infra",
    "Hardware",
    "Marketing",
    "Professional Services",
    "Other",
)

BACKUP_KEYWORDS: dict[str, tuple[str, ...]] = {
    "Meals": ("restaurant", "cafe", "coffee", "bistro", "lunch", "dinner", "food", "zomato", "swiggy", "bakery", "catering", "tea"),
    "Travel": ("airline", "flight", "indigo", "vistara", "hotel", "uber", "ola", "taxi", "cab", "rail", "irctc", "petrol", "fuel", "parking", "toll"),
    "Office Supplies": ("stationery", "paper", "pen", "printer", "toner", "notebook", "staples", "office", "envelope", "folder", "courier"),
    "Software & SaaS": ("saas", "software", "subscription", "license", "slack", "figma", "notion", "github", "adobe", "zoom", "crm", "jira", "atlassian"),
    "Cloud & Infra": ("aws", "amazon web services", "gcp", "google cloud", "azure", "cloud", "kubernetes", "server", "hosting", "ec2", "s3", "compute"),
    "Hardware": ("laptop", "macbook", "monitor", "keyboard", "mouse", "ssd", "router", "switch", "hardware", "dell", "lenovo", "hp", "cable"),
    "Marketing": ("ads", "marketing", "campaign", "meta ads", "google ads", "seo", "branding", "sponsorship", "social media", "banner", "event"),
    "Professional Services": ("consulting", "advisory", "legal", "audit", "chartered accountant", "retainer", "gst filing", "compliance", "law"),
}


@lru_cache(maxsize=2)
def _load_model_cached(artifact_path: str) -> Any | None:
    path = Path(artifact_path)
    if not path.exists():
        return None
    try:
        return joblib.load(path)
    except Exception as exc:
        logger.warning("Failed to load categorizer artifact %s: %s", path, exc)
        return None


def reload_categorizer_cache() -> None:
    _load_model_cached.cache_clear()


def build_categorization_text(
    vendor_name: str,
    raw_text: str = "",
    line_items: list[dict[str, Any]] | None = None,
) -> str:
    parts = [vendor_name or ""]
    if line_items:
        for item in line_items:
            desc = str(item.get("description", "")).strip()
            if desc:
                parts.append(desc)
    if raw_text:
        parts.append(raw_text[:2000])
    return " \n ".join(p for p in parts if p).strip()


def _keyword_backup(text: str) -> tuple[str, float]:
    low = text.lower()
    best_cat = "Other"
    best_hits = 0
    for cat, kws in BACKUP_KEYWORDS.items():
        hits = sum(1 for kw in kws if kw in low)
        if hits > best_hits:
            best_hits = hits
            best_cat = cat
    conf = min(0.85, 0.45 + 0.15 * best_hits) if best_hits > 0 else 0.35
    return best_cat, round(conf, 4)


def categorize_expense(
    vendor_name: str,
    raw_text: str = "",
    line_items: list[dict[str, Any]] | None = None,
    artifact_path: str | None = None,
) -> tuple[str, float, str]:
    """
    Predict expense category using the trained Scikit-Learn TF-IDF + LogisticRegression model.
    Returns (category, confidence, source).
    """
    settings = get_settings()
    model_path = artifact_path or settings.model_artifact_path
    text = build_categorization_text(vendor_name, raw_text, line_items)
    if not text:
        return "Other", 0.35, "fallback_empty"

    model = _load_model_cached(str(Path(model_path).resolve()))
    if model is not None:
        try:
            probs = model.predict_proba([text])[0]
            classes = list(model.classes_)
            best_idx = int(probs.argmax())
            return str(classes[best_idx]), round(float(probs[best_idx]), 4), "sklearn_tfidf_logreg"
        except Exception as exc:
            logger.warning("Sklearn categorizer inference error: %s", exc)

    cat, conf = _keyword_backup(text)
    return cat, conf, "keyword_backup"


def get_model_metrics_summary(artifact_path: str | None = None) -> dict[str, Any] | None:
    settings = get_settings()
    model_path = Path(artifact_path or settings.model_artifact_path)
    meta_path = model_path.with_suffix(".metrics.json")
    if meta_path.exists():
        try:
            data = json.loads(meta_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return None
