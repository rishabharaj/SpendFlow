from __future__ import annotations

import json
from dataclasses import asdict
from decimal import Decimal

from sqlalchemy import delete

from spendflow.agents.base import AgentPipelineContext, AgentTraceStep, SpendFlowAgent
from spendflow.models import AuditCheck, AuditLog, Expense
from spendflow.services.po_matcher import apply_expense_po_billing, reverse_expense_po_billing


class ApprovalAgent(SpendFlowAgent):
    """Agent 3: Final routing decision only (AUTO_APPROVED vs NEEDS_REVIEW, PO balance, DB persist)."""

    name = "ApprovalAgent"
    role = "Final Routing Decision & Audit Persistence"

    def run(self, context: AgentPipelineContext) -> AgentPipelineContext:
        if context.extraction is None:
            raise ValueError("ApprovalAgent requires DocumentAgent output")

        ext = context.extraction
        checks = context.checks
        global_cap = Decimal(context.policy.auto_approve_max_amount)
        is_high_value = Decimal(ext.total_amount) > global_cap

        non_passing = [c for c in checks if c.status != "PASS"]
        high_value_ok = (
            not is_high_value
            or (context.po_match_status == "MATCHED" and context.gst_valid)
        )

        if not non_passing and high_value_ok:
            final_status = "AUTO_APPROVED"
            decision_summary = (
                f"Auto-approved by SpendFlow AI: ₹{ext.total_amount:,.2f} passed all "
                f"GST, policy, duplicate, and PO checks."
            )
        else:
            final_status = "NEEDS_REVIEW"
            reasons = [c.message for c in non_passing]
            if is_high_value and not high_value_ok and not reasons:
                reasons.append(
                    f"Invoice above ₹{global_cap:,.2f} requires both matched PO and valid GST"
                )
            decision_summary = "Routed to Manager Review: " + " | ".join(reasons)

        context.final_status = final_status
        context.decision_summary = decision_summary

        context.trace.append(
            AgentTraceStep(
                agent_name=self.name,
                role=self.role,
                status="PASS" if final_status == "AUTO_APPROVED" else "WARN",
                summary=f"Decision -> {final_status}",
                runtime=context.orchestrator_mode,
            )
        )

        trace_json = json.dumps([asdict(step) for step in context.trace])

        if context.existing_expense is not None:
            expense = context.existing_expense
            expense.vendor_name = ext.vendor_name
            expense.vendor_gstin = ext.vendor_gstin
            expense.invoice_number = ext.invoice_number
            expense.invoice_date = ext.invoice_date
            expense.category = ext.category
            expense.category_confidence = ext.category_confidence
            expense.subtotal_amount = ext.subtotal_amount
            expense.cgst_amount = ext.cgst_amount
            expense.sgst_amount = ext.sgst_amount
            expense.igst_amount = ext.igst_amount
            expense.tax_amount = ext.tax_amount
            expense.gst_rate_pct = ext.gst_rate_pct
            expense.total_amount = ext.total_amount
            expense.po_number = ext.po_number
            expense.gst_valid = context.gst_valid
            expense.po_match_status = context.po_match_status
            expense.duplicate_status = context.duplicate_status
            expense.policy_status = context.policy_status
            expense.status = final_status
            expense.decision_summary = decision_summary
            expense.agent_trace_json = trace_json

            context.db.execute(delete(AuditCheck).where(AuditCheck.expense_id == expense.id))
            context.db.flush()
        else:
            expense = Expense(
                submitted_by=context.submitted_by,
                file_name=ext.file_name,
                file_path=ext.file_path,
                preview_image_path=ext.preview_image_path,
                file_hash=ext.file_hash,
                extraction_method=ext.extraction_method,
                ocr_confidence=ext.ocr_confidence,
                raw_ocr_text=ext.raw_ocr_text,
                vendor_name=ext.vendor_name,
                vendor_gstin=ext.vendor_gstin,
                invoice_number=ext.invoice_number,
                invoice_date=ext.invoice_date,
                category=ext.category,
                category_confidence=ext.category_confidence,
                currency=ext.currency,
                subtotal_amount=ext.subtotal_amount,
                cgst_amount=ext.cgst_amount,
                sgst_amount=ext.sgst_amount,
                igst_amount=ext.igst_amount,
                tax_amount=ext.tax_amount,
                gst_rate_pct=ext.gst_rate_pct,
                total_amount=ext.total_amount,
                po_number=ext.po_number,
                line_items_json=json.dumps(ext.line_items),
                gst_valid=context.gst_valid,
                po_match_status=context.po_match_status,
                duplicate_status=context.duplicate_status,
                policy_status=context.policy_status,
                status=final_status,
                decision_summary=decision_summary,
                agent_trace_json=trace_json,
            )
            context.db.add(expense)
            context.db.flush()

        for item in checks:
            context.db.add(
                AuditCheck(
                    expense_id=expense.id,
                    check_type=item.check_type,
                    status=item.status,
                    message=item.message,
                    details_json=json.dumps(item.details),
                )
            )

        # Update PO billed_amount idempotently (reverse any stale billing if re-validated)
        if (
            final_status == "AUTO_APPROVED"
            and context.po_match_status == "MATCHED"
            and context.po_result is not None
            and context.po_result.matched_po_number is not None
        ):
            context.po_updated_amount = apply_expense_po_billing(
                context.db,
                expense,
                context.po_result.matched_po_number,
                Decimal(ext.total_amount),
            )
        else:
            reverse_expense_po_billing(context.db, expense)
            context.po_updated_amount = None

        context.db.add(
            AuditLog(
                expense_id=expense.id,
                actor=f"3-Agent Pipeline ({context.orchestrator_mode})",
                actor_role="SYSTEM",
                action=f"PIPELINE_{final_status}",
                details=decision_summary,
            )
        )
        context.db.commit()
        context.db.refresh(expense)
        context.expense = expense
        return context
