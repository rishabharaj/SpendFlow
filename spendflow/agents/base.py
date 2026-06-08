from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy.orm import Session

from spendflow.config import Settings
from spendflow.models import Expense, PolicyConfig
from spendflow.services.extraction.pipeline import ExtractionResult
from spendflow.services.gst_utils import GSTComplianceEvaluation
from spendflow.services.po_matcher import POMatchResult
from spendflow.services.policy_engine import PolicyEvaluationItem


@dataclass
class AgentTraceStep:
    agent_name: str
    role: str
    status: str
    summary: str
    runtime: str = "google_adk"


@dataclass
class AgentPipelineContext:
    db: Session
    settings: Settings
    policy: PolicyConfig
    submitted_by: str = "Aarav Mehta (Employee)"
    file_path: str | None = None
    extraction_mode_override: str | None = None
    existing_expense: Expense | None = None

    # Populated by DocumentAgent
    extraction: ExtractionResult | None = None

    # Populated by PolicyAgent
    gst_eval: GSTComplianceEvaluation | None = None
    po_result: POMatchResult | None = None
    checks: list[PolicyEvaluationItem] = field(default_factory=list)
    gst_valid: bool = True
    po_match_status: str = "NOT_REQUIRED"
    duplicate_status: str = "CLEAN"
    policy_status: str = "PASS"

    # Populated by ApprovalAgent
    final_status: str = "NEEDS_REVIEW"
    decision_summary: str = ""
    expense: Expense | None = None
    po_updated_amount: Decimal | None = None

    # Execution metadata
    orchestrator_mode: str = "google_adk"
    trace: list[AgentTraceStep] = field(default_factory=list)


class SpendFlowAgent(ABC):
    name: str
    role: str

    @abstractmethod
    def run(self, context: AgentPipelineContext) -> AgentPipelineContext:
        """Execute this agent's single responsibility on the shared pipeline context."""
