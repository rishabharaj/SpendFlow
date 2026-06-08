from __future__ import annotations

import json
from decimal import Decimal

from spendflow.agents.base import AgentPipelineContext, AgentTraceStep, SpendFlowAgent
from spendflow.services.duplicate_check import check_duplicate_expense
from spendflow.services.gst_utils import evaluate_gst_compliance
from spendflow.services.po_matcher import match_purchase_order
from spendflow.services.policy_engine import PolicyEvaluationItem, evaluate_policy_rules


class PolicyAgent(SpendFlowAgent):
    """Agent 2: Deterministic compliance checks only (GSTIN/Math, Duplicate, PO Match, Policy Rules)."""

    name = "PolicyAgent"
    role = "GST, Policy, Duplicate & 2-Way PO Compliance"

    def run(self, context: AgentPipelineContext) -> AgentPipelineContext:
        if context.extraction is None:
            raise ValueError("PolicyAgent requires DocumentAgent output (context.extraction)")

        ext = context.extraction
        policy = context.policy
        checks: list[PolicyEvaluationItem] = []

        # 1. GSTIN & GST Math validation
        gst_eval = evaluate_gst_compliance(
            total_amount=Decimal(ext.total_amount),
            subtotal_amount=Decimal(ext.subtotal_amount),
            cgst_amount=Decimal(ext.cgst_amount),
            sgst_amount=Decimal(ext.sgst_amount),
            igst_amount=Decimal(ext.igst_amount),
            tax_amount=Decimal(ext.tax_amount),
            gst_rate_pct=ext.gst_rate_pct,
            vendor_gstin=ext.vendor_gstin,
            gstin_required_above_amount=Decimal(policy.gstin_required_above_amount),
        )
        context.gst_eval = gst_eval
        context.gst_valid = gst_eval.gst_valid

        checks.append(
            PolicyEvaluationItem(
                check_type="GSTIN",
                status=gst_eval.gstin_status,
                message=gst_eval.gstin_message,
                details={
                    "gstin": gst_eval.gstin_validation.gstin,
                    "is_present": gst_eval.gstin_validation.is_present,
                    "is_valid": gst_eval.gstin_validation.is_valid,
                    "state_name": gst_eval.gstin_validation.state_name,
                },
            )
        )
        checks.append(
            PolicyEvaluationItem(
                check_type="GST_MATH",
                status=gst_eval.math_status,
                message=gst_eval.math_message,
                details={
                    "subtotal": float(ext.subtotal_amount),
                    "cgst": float(ext.cgst_amount),
                    "sgst": float(ext.sgst_amount),
                    "igst": float(ext.igst_amount),
                    "tax_amount": float(ext.tax_amount),
                    "total_amount": float(ext.total_amount),
                },
            )
        )

        # 2. Duplicate check
        dup_res = check_duplicate_expense(
            context.db,
            file_hash=ext.file_hash,
            vendor_name=ext.vendor_name,
            invoice_number=ext.invoice_number,
            invoice_date=ext.invoice_date,
            total_amount=Decimal(ext.total_amount),
            exclude_expense_id=context.existing_expense.id if context.existing_expense else None,
        )
        context.duplicate_status = dup_res.duplicate_status
        checks.append(
            PolicyEvaluationItem(
                check_type="DUPLICATE",
                status=dup_res.status,
                message=dup_res.message,
                details=dup_res.details or {},
            )
        )

        # 3. 2-Way PO Match
        po_res = match_purchase_order(
            context.db,
            po_number=ext.po_number,
            vendor_name=ext.vendor_name,
            vendor_gstin=ext.vendor_gstin,
            total_amount=Decimal(ext.total_amount),
            po_required_above_amount=Decimal(policy.po_required_above_amount),
        )
        context.po_result = po_res
        context.po_match_status = po_res.po_match_status
        checks.append(
            PolicyEvaluationItem(
                check_type="PO_MATCH",
                status=po_res.status,
                message=po_res.message,
                details=po_res.details or {},
            )
        )

        # 4. Policy Engine Rules (₹10,000 cap, category caps, restricted keywords, age, OCR conf)
        parsed_items = ext.line_items
        if not parsed_items and context.existing_expense is not None:
            try:
                loaded = json.loads(context.existing_expense.line_items_json or "[]")
                if isinstance(loaded, list):
                    parsed_items = loaded
            except json.JSONDecodeError:
                parsed_items = []

        pol_summary = evaluate_policy_rules(
            policy=policy,
            category=ext.category,
            total_amount=Decimal(ext.total_amount),
            invoice_date=ext.invoice_date,
            ocr_confidence=ext.ocr_confidence,
            vendor_name=ext.vendor_name,
            raw_text=ext.raw_ocr_text,
            line_items=parsed_items,
            gst_valid=gst_eval.gst_valid,
            po_match_status=po_res.po_match_status,
        )
        checks.extend(pol_summary.checks)
        context.checks = checks

        if any(c.status == "FAIL" for c in checks):
            context.policy_status = "FAIL"
        elif any(c.status == "WARN" for c in checks):
            context.policy_status = "WARN"
        else:
            context.policy_status = "PASS"

        fail_msgs = [c.check_type for c in checks if c.status != "PASS"]
        context.trace.append(
            AgentTraceStep(
                agent_name=self.name,
                role=self.role,
                status=context.policy_status,
                summary=(
                    "All GST, duplicate, PO, and policy checks passed"
                    if not fail_msgs
                    else f"Flagged checks: {', '.join(fail_msgs)}"
                ),
                runtime=context.orchestrator_mode,
            )
        )
        return context
