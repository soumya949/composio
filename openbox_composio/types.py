"""Shared SDK types."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any
from uuid import uuid4


class GovernanceDecision(StrEnum):
    """Normalized decision values used by this SDK."""

    ALLOW = "allow"
    CONSTRAIN = "constrain"
    BLOCK = "block"
    REQUIRE_APPROVAL = "require_approval"
    HALT = "halt"


class GovernanceStage(StrEnum):
    """Lifecycle stages that can be governed."""

    SESSION_CREATING = "session.creating"
    SESSION_CREATED = "session.created"
    TOOLS_DISCOVERING = "tools.discovering"
    TOOLS_DISCOVERED = "tools.discovered"
    TOOL_BEFORE_EXECUTE = "tool.before_execute"
    TOOL_AFTER_EXECUTE = "tool.after_execute"
    AUTH_BEFORE_USE = "auth.before_use"
    AUTH_AFTER_USE = "auth.after_use"
    SANDBOX_BEFORE_EXECUTE = "sandbox.before_execute"
    SANDBOX_AFTER_EXECUTE = "sandbox.after_execute"
    TRIGGER_BEFORE_CREATE = "trigger.before_create"
    TRIGGER_AFTER_CREATE = "trigger.after_create"
    TRIGGER_RECEIVED = "trigger.received"
    MCP_BEFORE_TOOL_CALL = "mcp.before_tool_call"
    MCP_AFTER_TOOL_CALL = "mcp.after_tool_call"
    OUTPUT_BEFORE_RETURN = "output.before_return"


@dataclass(slots=True)
class GovernanceEvent:
    """Canonical event envelope sent to OpenBox."""

    stage: GovernanceStage | str
    event_type: str
    input: dict[str, Any] = field(default_factory=dict)
    output: dict[str, Any] | None = None
    session_id: str | None = None
    user_id: str | None = None
    workspace_id: str | None = None
    toolkit: str | None = None
    tool_slug: str | None = None
    intent: str | None = None
    risk: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    event_id: str = field(default_factory=lambda: str(uuid4()))
    trace_id: str | None = None
    parent_event_id: str | None = None

    def to_payload(self) -> dict[str, Any]:
        """Return a JSON-serializable governance payload."""
        return {
            "event_id": self.event_id,
            "event_type": self.event_type,
            "stage": str(self.stage),
            "session_id": self.session_id,
            "user_id": self.user_id,
            "workspace_id": self.workspace_id,
            "toolkit": self.toolkit,
            "tool_slug": self.tool_slug,
            "intent": self.intent,
            "risk": self.risk,
            "input": self.input,
            "output": self.output,
            "trace_id": self.trace_id,
            "parent_event_id": self.parent_event_id,
            "metadata": self.metadata,
        }

    def to_core_payload(self) -> dict[str, Any]:
        """Return a Core lifecycle-compatible payload with Composio fields preserved."""
        from openbox_composio.core_events import (
            composio_stage_to_core_event_type,
            is_after_stage,
        )

        payload = self.to_payload()
        configured = self.metadata.get("openbox_config", {})
        stage_str = str(self.stage)
        payload["event_type"] = composio_stage_to_core_event_type(stage_str)
        payload["composio_event_type"] = self.event_type
        payload["composio_stage"] = stage_str
        payload["source"] = "workflow-telemetry"

        workflow_id = configured.get("session_id") or self.trace_id or self.event_id
        payload["workflow_id"] = workflow_id
        payload["run_id"] = workflow_id
        payload["workflow_type"] = "ComposioRun"
        payload["task_queue"] = configured.get("task_queue", "composio")

        if is_after_stage(stage_str) and self.parent_event_id:
            payload["activity_id"] = self.parent_event_id
        else:
            payload["activity_id"] = self.event_id

        payload["activity_type"] = self.tool_slug or self.event_type
        if is_after_stage(stage_str):
            payload["status"] = "completed"
        else:
            payload["status"] = "started"
        if configured.get("multi_agent_session_id"):
            payload["multi_agent_session_id"] = configured["multi_agent_session_id"]
        if configured.get("tool_type"):
            payload["tool_type"] = configured["tool_type"]
        return payload


@dataclass(slots=True)
class GuardrailsReason:
    """A single guardrails violation reason."""

    type: str = ""
    field: str = ""
    reason: str = ""


@dataclass(slots=True)
class GuardrailsResult:
    """Guardrails result returned by OpenBox."""

    input_type: str = "activity_input"
    redacted_input: Any = None
    validation_passed: bool = True
    reasons: list[GuardrailsReason] = field(default_factory=list)
    raw_logs: dict[str, Any] | None = None


@dataclass(slots=True)
class GovernanceResult:
    """Decision returned by OpenBox or the local fallback."""

    decision: GovernanceDecision
    reason: str | None = None
    policy_id: str | None = None
    risk_score: float | None = None
    metadata: dict[str, Any] | None = None
    governance_event_id: str | None = None
    guardrails_result: GuardrailsResult | None = None
    approval_id: str | None = None
    approval_expiration_time: str | None = None
    trust_tier: str | None = None
    alignment_score: float | None = None
    behavioral_violations: list[str] | None = None
    constraints: list[Any] | None = None
    fallback_used: bool = False
    diagnostics: list[Any] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def allow(cls, reason: str | None = None, *, fallback_used: bool = False) -> GovernanceResult:
        return cls(
            decision=GovernanceDecision.ALLOW,
            reason=reason,
            fallback_used=fallback_used,
        )


@dataclass(slots=True)
class HITLConfig:
    """Human approval polling settings."""

    enabled: bool = False
    poll_interval_ms: int = 5_000


@dataclass(slots=True)
class ApprovalDecision:
    """Terminal approval polling result."""

    decision: GovernanceDecision
    reason: str | None = None
    expired: bool = False
