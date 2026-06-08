from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from spendflow.models import PolicyConfig


@dataclass(frozen=True)
class PolicyEvaluationItem:
    check_type: str
    status: str  # PASS | WARN | FAIL
    message: str
    details: dict[str, Any]


@dataclass(frozen=True)
class PolicyEvaluationSummary:
    overall_status: str  # PASS | WARN | FAIL
    checks: list[PolicyEvaluationItem]


def evaluate_policy_rules(
    *,
    policy: PolicyConfig,
    category: str,
    total_amount: Decimal,
    invoice_date: date | None,
    ocr_confidence: float,
    vendor_name: str,
    raw_text: str,
    line_items: list[dict[str, Any]],
    gst_valid: bool,
    po_match_status: str,
    reference_today: date | None = None,
) -> PolicyEvaluationSummary:
    today = reference_today or date.today()
    checks: list[PolicyEvaluationItem] = []

    # 1. Category cap check
    cat_limits = policy.get_category_limits()
    cat_limit = Decimal(str(cat_limits.get(category, cat_limits.get("Other", 10000.0))))
    if total_amount > cat_limit:
        checks.append(
            PolicyEvaluationItem(
                check_type="POLICY_CATEGORY_CAP",
                status="FAIL",
                message=(
                    f"Amount ₹{total_amount:,.2f} exceeds {category} cap of ₹{cat_limit:,.2f}"
                ),
                details={
                    "category": category,
                    "category_limit": float(cat_limit),
                    "total_amount": float(total_amount),
                },
            )
        )
    else:
        checks.append(
            PolicyEvaluationItem(
                check_type="POLICY_CATEGORY_CAP",
                status="PASS",
                message=(
                    f"Within {category} limit (₹{total_amount:,.2f} ≤ ₹{cat_limit:,.2f})"
                ),
                details={
                    "category": category,
                    "category_limit": float(cat_limit),
                    "total_amount": float(total_amount),
                },
            )
        )

    # 2. Global ₹10,000 cap & High-Value (PO + GST) gate
    global_cap = Decimal(policy.auto_approve_max_amount)
    if total_amount > global_cap:
        has_valid_po = po_match_status == "MATCHED"
        if has_valid_po and gst_valid:
            checks.append(
                PolicyEvaluationItem(
                    check_type="POLICY_HIGH_VALUE_GATE",
                    status="PASS",
                    message=(
                        f"Invoice ₹{total_amount:,.2f} exceeds ₹{global_cap:,.2f} cap but has "
                        "both a valid matched PO and verified GST"
                    ),
                    details={
                        "global_cap": float(global_cap),
                        "po_match_status": po_match_status,
                        "gst_valid": gst_valid,
                    },
                )
            )
        else:
            missing_parts: list[str] = []
            if not has_valid_po:
                missing_parts.append(f"valid matched PO (status={po_match_status})")
            if not gst_valid:
                missing_parts.append("valid GST/GSTIN")
            checks.append(
                PolicyEvaluationItem(
                    check_type="POLICY_HIGH_VALUE_GATE",
                    status="FAIL",
                    message=(
                        f"Amount ₹{total_amount:,.2f} exceeds ₹{global_cap:,.2f} auto-approve cap "
                        f"and requires {' and '.join(missing_parts)}"
                    ),
                    details={
                        "global_cap": float(global_cap),
                        "po_match_status": po_match_status,
                        "gst_valid": gst_valid,
                    },
                )
            )
    else:
        checks.append(
            PolicyEvaluationItem(
                check_type="POLICY_HIGH_VALUE_GATE",
                status="PASS",
                message=(
                    f"Within global non-PO auto-approve cap "
                    f"(₹{total_amount:,.2f} ≤ ₹{global_cap:,.2f})"
                ),
                details={"global_cap": float(global_cap), "total_amount": float(total_amount)},
            )
        )

    # 3. Restricted keywords check
    raw_corpus = " ".join(
        [
            vendor_name or "",
            raw_text or "",
            " ".join(str(item.get("description", "")) for item in line_items),
        ]
    )
    # Split camelCase / PascalCase and punctuation boundaries before word-boundary matching
    normalized_corpus = re.sub(r"([a-z])([A-Z])", r"\1 \2", raw_corpus)
    normalized_corpus = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", normalized_corpus)
    normalized_corpus = re.sub(r"[&/_]+", " ", normalized_corpus)
    normalized_corpus = re.sub(r"\s+", " ", normalized_corpus).lower()
    raw_lower = raw_corpus.lower()

    restricted = policy.get_restricted_keywords()
    hits = [
        kw
        for kw in restricted
        if (
            re.search(rf"\b{re.escape(kw.lower())}\b", normalized_corpus)
            or re.search(rf"\b{re.escape(kw.lower())}\b", raw_lower)
        )
    ]
    if hits:
        checks.append(
            PolicyEvaluationItem(
                check_type="POLICY_RESTRICTED_ITEMS",
                status="FAIL",
                message=f"Restricted item keyword(s) detected: {', '.join(sorted(set(hits)))}",
                details={"matched_keywords": sorted(set(hits))},
            )
        )
    else:
        checks.append(
            PolicyEvaluationItem(
                check_type="POLICY_RESTRICTED_ITEMS",
                status="PASS",
                message="No restricted items or prohibited spend keywords detected",
                details={"matched_keywords": []},
            )
        )

    # 4. Receipt date, age & weekend checks
    if invoice_date is None:
        checks.append(
            PolicyEvaluationItem(
                check_type="POLICY_RECEIPT_DATE",
                status="WARN",
                message="Invoice date could not be parsed; manager verification needed",
                details={"invoice_date": None},
            )
        )
    else:
        age_days = (today - invoice_date).days
        if invoice_date > today + timedelta(days=1):
            checks.append(
                PolicyEvaluationItem(
                    check_type="POLICY_RECEIPT_DATE",
                    status="FAIL",
                    message=f"Invoice date {invoice_date.isoformat()} is in the future",
                    details={"invoice_date": invoice_date.isoformat(), "age_days": age_days},
                )
            )
        elif age_days > policy.max_receipt_age_days:
            checks.append(
                PolicyEvaluationItem(
                    check_type="POLICY_RECEIPT_DATE",
                    status="WARN",
                    message=(
                        f"Receipt is {age_days} days old "
                        f"(policy max {policy.max_receipt_age_days} days)"
                    ),
                    details={"invoice_date": invoice_date.isoformat(), "age_days": age_days},
                )
            )
        elif not policy.allow_weekend_expenses and invoice_date.weekday() >= 5:
            checks.append(
                PolicyEvaluationItem(
                    check_type="POLICY_RECEIPT_DATE",
                    status="WARN",
                    message=(
                        f"Expense occurred on a weekend ({invoice_date.strftime('%A')})"
                    ),
                    details={"invoice_date": invoice_date.isoformat(), "weekday": invoice_date.weekday()},
                )
            )
        else:
            checks.append(
                PolicyEvaluationItem(
                    check_type="POLICY_RECEIPT_DATE",
                    status="PASS",
                    message=f"Receipt date {invoice_date.isoformat()} is within {policy.max_receipt_age_days}-day policy window",
                    details={"invoice_date": invoice_date.isoformat(), "age_days": age_days},
                )
            )

    # 5. OCR Confidence check
    if ocr_confidence < policy.min_ocr_confidence:
        checks.append(
            PolicyEvaluationItem(
                check_type="POLICY_OCR_CONFIDENCE",
                status="WARN",
                message=(
                    f"Low extraction confidence ({ocr_confidence:.2f} < {policy.min_ocr_confidence:.2f})"
                ),
                details={"ocr_confidence": ocr_confidence, "min_required": policy.min_ocr_confidence},
            )
        )
    else:
        checks.append(
            PolicyEvaluationItem(
                check_type="POLICY_OCR_CONFIDENCE",
                status="PASS",
                message=f"Extraction confidence acceptable ({ocr_confidence:.2f})",
                details={"ocr_confidence": ocr_confidence, "min_required": policy.min_ocr_confidence},
            )
        )

    if any(c.status == "FAIL" for c in checks):
        overall = "FAIL"
    elif any(c.status == "WARN" for c in checks):
        overall = "WARN"
    else:
        overall = "PASS"

    return PolicyEvaluationSummary(overall_status=overall, checks=checks)
