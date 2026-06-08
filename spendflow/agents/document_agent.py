from __future__ import annotations

from spendflow.agents.base import AgentPipelineContext, AgentTraceStep, SpendFlowAgent
from spendflow.services.extraction.pipeline import ExtractionResult, run_extraction_pipeline


class DocumentAgent(SpendFlowAgent):
    """Agent 1: Extraction only (OCR / Vision LLM / Indian GST parser / ML categorization)."""

    name = "DocumentAgent"
    role = "Document & GST Extraction + ML Categorization"

    def run(self, context: AgentPipelineContext) -> AgentPipelineContext:
        if context.extraction is not None:
            ext = context.extraction
            context.trace.append(
                AgentTraceStep(
                    agent_name=self.name,
                    role=self.role,
                    status="PASS",
                    summary=(
                        f"Reused extracted fields for {ext.vendor_name} "
                        f"(₹{ext.total_amount:,.2f}, {ext.category})"
                    ),
                    runtime=context.orchestrator_mode,
                )
            )
            return context

        if context.existing_expense is not None and not context.file_path:
            exp = context.existing_expense
            context.extraction = ExtractionResult(
                file_name=exp.file_name,
                file_path=exp.file_path,
                preview_image_path=exp.preview_image_path,
                file_hash=exp.file_hash,
                extraction_method=exp.extraction_method,
                ocr_confidence=exp.ocr_confidence,
                raw_ocr_text=exp.raw_ocr_text,
                vendor_name=exp.vendor_name,
                vendor_gstin=exp.vendor_gstin,
                invoice_number=exp.invoice_number,
                invoice_date=exp.invoice_date,
                po_number=exp.po_number,
                category=exp.category,
                category_confidence=exp.category_confidence,
                category_source="persisted",
                currency=exp.currency,
                subtotal_amount=exp.subtotal_amount,
                cgst_amount=exp.cgst_amount,
                sgst_amount=exp.sgst_amount,
                igst_amount=exp.igst_amount,
                tax_amount=exp.tax_amount,
                gst_rate_pct=exp.gst_rate_pct,
                total_amount=exp.total_amount,
                line_items=[],
            )
        else:
            if not context.file_path:
                raise ValueError("DocumentAgent requires file_path or existing_expense")
            context.extraction = run_extraction_pipeline(
                context.file_path,
                settings=context.settings,
                preview_dir=context.settings.upload_dir,
                extraction_mode_override=context.extraction_mode_override,
            )

        ext = context.extraction
        context.trace.append(
            AgentTraceStep(
                agent_name=self.name,
                role=self.role,
                status="PASS" if ext.total_amount > 0 else "WARN",
                summary=(
                    f"Extracted via {ext.extraction_method}: {ext.vendor_name}, "
                    f"₹{ext.total_amount:,.2f}, category '{ext.category}' ({ext.category_confidence:.2f})"
                ),
                runtime=context.orchestrator_mode,
            )
        )
        return context
