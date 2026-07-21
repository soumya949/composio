"""OpenBox governance adapter surface."""

from __future__ import annotations

import asyncio
import inspect
import warnings
from typing import Any

from openbox_composio.config import OpenBoxComposioConfig
from openbox_composio.exceptions import (
    GovernanceApprovalRequiredError,
    GovernanceBlockedError,
    GovernanceHaltError,
    GuardrailsValidationError,
)
from openbox_composio.observability import TraceCollector
from openbox_composio.types import GovernanceDecision, GovernanceEvent, GovernanceResult


class OpenBoxGovernanceAdapter:
    """Small adapter around the installed OpenBox LangGraph SDK."""

    def __init__(self, config: OpenBoxComposioConfig) -> None:
        self.config = config
        self._client: Any | None = None
        self.trace_collector = TraceCollector()

        if config.openbox_api_key:
            from openbox_langgraph import GovernanceClient

            self._client = GovernanceClient(
                api_url=config.openbox_url,
                api_key=config.openbox_api_key,
                timeout=config.governance_timeout,
                on_api_error=config.on_api_error,
                agent_did=config.agent_did,
                agent_private_key=config.agent_private_key,
            )

    def evaluate(self, event: GovernanceEvent) -> GovernanceResult:
        """Evaluate an event and return a normalized decision."""
        if self._should_skip(event):
            return GovernanceResult.allow("Governance stage skipped by configuration.")
        self._enrich_event(event)
        recorded = self.trace_collector.record(
            event,
            deduplicate=self.config.deduplicate_events,
        )
        if not recorded:
            return GovernanceResult.allow("Duplicate governance event skipped.")
        if self._client is None:
            return GovernanceResult.allow(
                "OpenBox credentials not configured; local allow fallback used.",
                fallback_used=True,
            )

        response = _resolve_maybe_awaitable(self._client.evaluate_raw(event.to_core_payload()))
        if response is None:
            return GovernanceResult.allow("OpenBox returned no verdict.", fallback_used=True)
        return self._normalize_response(response)

    async def evaluate_async(self, event: GovernanceEvent) -> GovernanceResult:
        """Async variant of `evaluate` for event-loop based applications."""
        if self._should_skip(event):
            return GovernanceResult.allow("Governance stage skipped by configuration.")
        self._enrich_event(event)
        recorded = self.trace_collector.record(
            event,
            deduplicate=self.config.deduplicate_events,
        )
        if not recorded:
            return GovernanceResult.allow("Duplicate governance event skipped.")
        if self._client is None:
            return GovernanceResult.allow(
                "OpenBox credentials not configured; local allow fallback used.",
                fallback_used=True,
            )

        response = await _resolve_maybe_awaitable_async(
            self._client.evaluate_raw(event.to_core_payload())
        )
        if response is None:
            return GovernanceResult.allow("OpenBox returned no verdict.", fallback_used=True)
        return self._normalize_response(response)

    def enforce(self, result: GovernanceResult) -> None:
        """Raise when the normalized result should stop execution."""
        if result.decision == GovernanceDecision.ALLOW:
            self._enforce_guardrails(result)
            return
        if result.decision == GovernanceDecision.CONSTRAIN:
            self._enforce_guardrails(result)
            if result.reason:
                warnings.warn(f"[OpenBox] Governance constraint: {result.reason}", stacklevel=2)
            return
        if result.decision == GovernanceDecision.REQUIRE_APPROVAL:
            raise GovernanceApprovalRequiredError(result)
        if result.decision == GovernanceDecision.HALT:
            raise GovernanceHaltError(result)
        raise GovernanceBlockedError(result)

    def _enforce_guardrails(self, result: GovernanceResult) -> None:
        guardrails = result.guardrails_result
        if guardrails and not guardrails.validation_passed:
            raise GuardrailsValidationError(result)

    def _should_skip(self, event: GovernanceEvent) -> bool:
        stage = str(event.stage)
        if stage in (self.config.skip_stages or set()):
            return True
        family = stage.split(".", 1)[0]
        return {
            "session": not self.config.send_session_events,
            "tools": not self.config.send_tool_events,
            "tool": not self.config.send_tool_events,
            "auth": not self.config.send_auth_events,
            "sandbox": not self.config.send_sandbox_events,
            "trigger": not self.config.send_trigger_events,
            "mcp": not self.config.send_mcp_events,
            "output": not self.config.send_output_events,
        }.get(family, False)

    def _enrich_event(self, event: GovernanceEvent) -> None:
        openbox_config = event.metadata.setdefault("openbox_config", {})
        if self.config.session_id:
            openbox_config["session_id"] = self.config.session_id
        if self.config.multi_agent_session_id:
            openbox_config["multi_agent_session_id"] = self.config.multi_agent_session_id
        if self.config.agent_id:
            openbox_config["agent_id"] = self.config.agent_id
        if self.config.parent_agent_id:
            openbox_config["parent_agent_id"] = self.config.parent_agent_id
        if self.config.task_queue:
            openbox_config["task_queue"] = self.config.task_queue
        if event.tool_slug and self.config.tool_type_map:
            tool_type = self.config.tool_type_map.get(event.tool_slug)
            if tool_type:
                openbox_config["tool_type"] = tool_type

    def evaluate_and_enforce(self, event: GovernanceEvent) -> GovernanceResult:
        """Evaluate and enforce in one call."""
        result = self.evaluate(event)
        if (
            result.decision == GovernanceDecision.REQUIRE_APPROVAL
            and self.config.hitl_enabled
        ):
            result = self.wait_for_approval(event, result)
        self.enforce(result)
        return result

    async def evaluate_and_enforce_async(self, event: GovernanceEvent) -> GovernanceResult:
        """Async evaluate and enforce in one call."""
        result = await self.evaluate_async(event)
        if (
            result.decision == GovernanceDecision.REQUIRE_APPROVAL
            and self.config.hitl_enabled
        ):
            result = await self.wait_for_approval_async(event, result)
        self.enforce(result)
        return result

    def wait_for_approval(
        self,
        event: GovernanceEvent,
        result: GovernanceResult,
    ) -> GovernanceResult:
        """Synchronously poll OpenBox until a pending approval resolves."""
        return _resolve_maybe_awaitable(self.wait_for_approval_async(event, result))

    async def wait_for_approval_async(
        self,
        event: GovernanceEvent,
        result: GovernanceResult,
    ) -> GovernanceResult:
        """Poll OpenBox approval endpoint until allow/block/halt is returned."""
        if self._client is None:
            return result
        from openbox_langgraph.client import ApprovalPollParams

        workflow_id = event.trace_id or event.event_id
        run_id = event.parent_event_id or event.event_id
        activity_id = result.approval_id or result.governance_event_id or event.event_id

        while True:
            await asyncio.sleep(self.config.hitl_poll_interval_ms / 1000)
            approval = await self._client.poll_approval(
                ApprovalPollParams(
                    workflow_id=workflow_id,
                    run_id=run_id,
                    activity_id=activity_id,
                )
            )
            if approval is None:
                continue
            decision = _decision_from_verdict(getattr(approval, "verdict", None))
            resolved = GovernanceResult(
                decision=decision,
                reason=getattr(approval, "reason", None),
                approval_expiration_time=getattr(approval, "approval_expiration_time", None),
                raw={"approval": approval},
            )
            if getattr(approval, "expired", False):
                return GovernanceResult(
                    decision=GovernanceDecision.BLOCK,
                    reason=resolved.reason or "Approval expired.",
                    approval_expiration_time=resolved.approval_expiration_time,
                    raw=resolved.raw,
                )
            if decision != GovernanceDecision.REQUIRE_APPROVAL:
                return resolved

    def close(self) -> None:
        """Close the underlying OpenBox client when present."""
        if self._client is not None:
            _resolve_maybe_awaitable(self._client.close())

    async def close_async(self) -> None:
        """Async close for event-loop based applications."""
        if self._client is not None:
            await _resolve_maybe_awaitable_async(self._client.close())

    @property
    def events(self) -> list[GovernanceEvent]:
        """Return recorded governance events."""
        return self.trace_collector.events

    def audit_log(self) -> list[dict[str, Any]]:
        """Return serialized governance events."""
        return self.trace_collector.audit_log()

    @staticmethod
    def _normalize_response(response: Any) -> GovernanceResult:
        if not isinstance(response, dict):
            response = getattr(response, "model_dump", lambda: dict(response))()

        verdict = str(response.get("verdict", response.get("decision", "allow"))).lower()
        decision = {
            "continue": GovernanceDecision.ALLOW,
            "allow": GovernanceDecision.ALLOW,
            "constrain": GovernanceDecision.CONSTRAIN,
            "block": GovernanceDecision.BLOCK,
            "blocked": GovernanceDecision.BLOCK,
            "require_approval": GovernanceDecision.REQUIRE_APPROVAL,
            "requires_approval": GovernanceDecision.REQUIRE_APPROVAL,
            "approval_required": GovernanceDecision.REQUIRE_APPROVAL,
            "halt": GovernanceDecision.HALT,
        }.get(verdict, GovernanceDecision.ALLOW)

        return GovernanceResult(
            decision=decision,
            reason=response.get("reason"),
            policy_id=response.get("policy_id"),
            risk_score=response.get("risk_score"),
            metadata=response.get("metadata"),
            governance_event_id=response.get("governance_event_id"),
            guardrails_result=_parse_guardrails_result(response.get("guardrails_result")),
            approval_id=response.get("approval_id"),
            approval_expiration_time=response.get("approval_expiration_time"),
            trust_tier=response.get("trust_tier"),
            alignment_score=response.get("alignment_score"),
            behavioral_violations=response.get("behavioral_violations"),
            constraints=response.get("constraints"),
            fallback_used=bool(response.get("fallback_used", False)),
            diagnostics=list(response.get("diagnostics") or []),
            raw=response,
        )


def _resolve_maybe_awaitable(value: Any) -> Any:
    if not inspect.isawaitable(value):
        return value
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(value)
    value.close()
    raise RuntimeError("Async OpenBox evaluation requires an async SDK entrypoint.")


async def _resolve_maybe_awaitable_async(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


def _decision_from_verdict(verdict: Any) -> GovernanceDecision:
    value = str(getattr(verdict, "value", verdict)).lower()
    return {
        "allow": GovernanceDecision.ALLOW,
        "continue": GovernanceDecision.ALLOW,
        "constrain": GovernanceDecision.CONSTRAIN,
        "require_approval": GovernanceDecision.REQUIRE_APPROVAL,
        "block": GovernanceDecision.BLOCK,
        "halt": GovernanceDecision.HALT,
        "stop": GovernanceDecision.HALT,
    }.get(value, GovernanceDecision.REQUIRE_APPROVAL)


def _parse_guardrails_result(raw: Any) -> Any:
    if raw is None:
        return None
    from openbox_composio.types import GuardrailsReason, GuardrailsResult

    if not isinstance(raw, dict):
        raw = getattr(raw, "model_dump", lambda: dict(raw))()
    reasons = [
        GuardrailsReason(
            type=reason.get("type", ""),
            field=reason.get("field", ""),
            reason=reason.get("reason", ""),
        )
        for reason in raw.get("reasons", [])
        if isinstance(reason, dict)
    ]
    return GuardrailsResult(
        input_type=raw.get("input_type", "activity_input"),
        redacted_input=raw.get("redacted_input"),
        validation_passed=raw.get("validation_passed", True) is not False,
        reasons=reasons,
        raw_logs=raw.get("raw_logs"),
    )
