from __future__ import annotations

import asyncio
import logging
import threading
import uuid
from collections.abc import AsyncGenerator
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from spendflow.agents.approval_agent import ApprovalAgent
from spendflow.agents.base import AgentPipelineContext, SpendFlowAgent
from spendflow.agents.document_agent import DocumentAgent
from spendflow.agents.policy_agent import PolicyAgent

logger = logging.getLogger(__name__)

_CONTEXT_LOCK = threading.Lock()
_ACTIVE_CONTEXTS: dict[str, AgentPipelineContext] = {}

try:
    from google.adk.agents import BaseAgent, SequentialAgent
    from google.adk.agents.invocation_context import InvocationContext
    from google.adk.events import Event
    from google.adk.runners import Runner
    from google.adk.sessions import InMemorySessionService
    from google.genai import types as genai_types

    ADK_AVAILABLE = True
except Exception as exc:  # pragma: no cover - fallback when ADK unavailable
    logger.warning("google-adk unavailable, using LocalSequentialOrchestrator: %s", exc)
    ADK_AVAILABLE = False


class LocalSequentialOrchestrator:
    """Deterministic Python fallback orchestrator running the same 3 SpendFlowAgent classes."""

    def __init__(self, agents: list[SpendFlowAgent] | None = None) -> None:
        self.agents: list[SpendFlowAgent] = agents or [
            DocumentAgent(),
            PolicyAgent(),
            ApprovalAgent(),
        ]

    def run(self, context: AgentPipelineContext) -> AgentPipelineContext:
        context.orchestrator_mode = "local_fallback"
        for agent in self.agents:
            context = agent.run(context)
        return context


if ADK_AVAILABLE:

    class _ADKStageAgent(BaseAgent):
        """Google ADK BaseAgent wrapper delegating to a SpendFlowAgent instance."""

        stage_agent: Any

        async def _run_async_impl(
            self, ctx: InvocationContext
        ) -> AsyncGenerator[Event, None]:
            ctx_id = str(ctx.session.state.get("pipeline_ctx_id", ""))
            with _CONTEXT_LOCK:
                pipeline_ctx = _ACTIVE_CONTEXTS.get(ctx_id)
            if pipeline_ctx is None:
                raise RuntimeError(f"Missing pipeline context for id={ctx_id}")

            pipeline_ctx = self.stage_agent.run(pipeline_ctx)
            latest_summary = (
                pipeline_ctx.trace[-1].summary if pipeline_ctx.trace else f"{self.name} completed"
            )
            yield Event(
                author=self.name,
                content=genai_types.Content(
                    role="model",
                    parts=[genai_types.Part(text=latest_summary)],
                ),
            )


async def _run_with_google_adk_async(context: AgentPipelineContext) -> AgentPipelineContext:
    ctx_id = str(uuid.uuid4())
    context.orchestrator_mode = "google_adk"
    with _CONTEXT_LOCK:
        _ACTIVE_CONTEXTS[ctx_id] = context

    try:
        doc_stage = _ADKStageAgent(
            name="DocumentAgent",
            description="Extracts receipt/invoice fields and categorizes spend.",
            stage_agent=DocumentAgent(),
        )
        policy_stage = _ADKStageAgent(
            name="PolicyAgent",
            description="Runs GSTIN, GST math, policy, duplicate, and PO checks.",
            stage_agent=PolicyAgent(),
        )
        approval_stage = _ADKStageAgent(
            name="ApprovalAgent",
            description="Makes final routing decision and updates audit records.",
            stage_agent=ApprovalAgent(),
        )

        pipeline = SequentialAgent(
            name="SpendFlowSequentialPipeline",
            description="3-agent SpendFlow AI sequential expense pipeline",
            sub_agents=[doc_stage, policy_stage, approval_stage],
        )

        session_service = InMemorySessionService()
        app_name = "spendflow_ai"
        user_id = "spendflow_system"
        session = await session_service.create_session(
            app_name=app_name,
            user_id=user_id,
            state={"pipeline_ctx_id": ctx_id},
        )
        runner = Runner(
            agent=pipeline,
            app_name=app_name,
            session_service=session_service,
        )

        trigger_msg = genai_types.Content(
            role="user",
            parts=[genai_types.Part(text="Process uploaded expense through SpendFlow 3-agent pipeline.")],
        )
        async for _event in runner.run_async(
            user_id=user_id,
            session_id=session.id,
            new_message=trigger_msg,
        ):
            pass

        return context
    finally:
        with _CONTEXT_LOCK:
            _ACTIVE_CONTEXTS.pop(ctx_id, None)


def _run_adk_blocking(context: AgentPipelineContext) -> AgentPipelineContext:
    try:
        asyncio.get_running_loop()
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(lambda: asyncio.run(_run_with_google_adk_async(context)))
            return future.result()
    except RuntimeError:
        return asyncio.run(_run_with_google_adk_async(context))


def run_expense_pipeline(
    context: AgentPipelineContext,
    *,
    force_local_fallback: bool = False,
) -> AgentPipelineContext:
    """
    Execute the 3-agent SpendFlow pipeline (DocumentAgent -> PolicyAgent -> ApprovalAgent).
    Uses Google ADK SequentialAgent when available, falling back to LocalSequentialOrchestrator.
    """
    if ADK_AVAILABLE and not force_local_fallback:
        try:
            return _run_adk_blocking(context)
        except Exception as exc:
            logger.warning("Google ADK orchestration failed (%s); falling back locally.", exc)
            context.trace.clear()
            context.checks.clear()
            if context.expense is None:
                try:
                    context.db.rollback()
                except Exception:
                    pass
            return LocalSequentialOrchestrator().run(context)

    return LocalSequentialOrchestrator().run(context)
