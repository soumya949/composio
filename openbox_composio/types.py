"""Shared SDK types."""

from __future__ import annotations

import datetime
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
    SESSION_CLOSING = "session.closing"
    SESSION_UPDATING = "session.updating"
    SESSION_UPDATED = "session.updated"
    SESSION_DELETING = "session.deleting"
    SESSION_DELETED = "session.deleted"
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
    SIGNAL_RECEIVED = "signal.received"
    WORKFLOW_FAILED = "workflow.failed"


@dataclass(slots=True)
class PreScreenSummary:
    """Serializable summary of a pre-screen verdict, reused by the first tool/model call.

    Mirrors the TS SDK's preScreenSchema — holds ONLY serializable values,
    never a live EvaluationResult, because the verdict SUMMARY is all the
    first-call reuse path needs.
    """

    verdict: str
    activity_id: str
    redacted_input: str | None = None


@dataclass(slots=True)
class TurnIdentity:
    """Per-invocation turn identity (mirrors ObTurn from the LangChain TS SDK).

    Carries workflow_id/run_id for lifecycle correlation, a pre-screen summary
    for first-call reuse, and a workflow_closed flag so afterAgent/afterSession
    does not double-close a workflow a gate already closed.
    """

    workflow_id: str
    run_id: str
    pre_screen: PreScreenSummary | None = None
    workflow_closed: bool = False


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
    latency_ms: float | None = None
    cost: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    event_id: str = field(default_factory=lambda: str(uuid4()))
    trace_id: str | None = None
    parent_event_id: str | None = None
    workflow_id: str | None = None
    spans: list[dict[str, Any]] | None = None
    redacted_input: str | None = None
    signal_name: str | None = None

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
            "latency_ms": self.latency_ms,
            "cost": self.cost,
            "trace_id": self.trace_id,
            "parent_event_id": self.parent_event_id,
            "metadata": self.metadata,
            "redacted_input": self.redacted_input,
            "signal_name": self.signal_name,
        }

    def to_core_payload(self) -> dict[str, Any]:
        """Return a Core lifecycle-compatible payload matching the OpenBox wire spec.

        Modelled on airbyte_agent_sdk/openbox.py _base_event_fields() +
        _send_workflow_started() / _send_tool_completed().
        """
        from openbox_composio.core_events import (
            composio_stage_to_core_event_type,
            is_after_stage,
            is_workflow_stage,
        )

        configured = self.metadata.get("openbox_config", {})
        stage_str = str(self.stage)
        after = is_after_stage(stage_str)
        is_workflow = is_workflow_stage(stage_str)

        # workflow_id: explicit field first, then session_id, then trace_id, then event_id
        workflow_id = (
            self.workflow_id
            or configured.get("session_id")
            or self.session_id
            or self.trace_id
            or self.event_id
        )

        # run_id: separate from workflow_id — use trace_id when available
        run_id = self.trace_id or workflow_id

        # activity_id: before-events own the event_id; after-events use the
        # parent's event_id (same activity ID for both started and completed
        # so OpenBox Core correlates them as one activity lifecycle pair).
        # Workflow-level events use {run_id}-wf (mirrors Airbyte _send_workflow_started)
        if is_workflow:
            activity_id = f"{run_id}-wf"
        elif after and self.parent_event_id:
            activity_id = self.parent_event_id
        else:
            activity_id = self.event_id

        # workflow_type: human-readable type from the composio context
        workflow_type = (
            self.toolkit
            or (self.tool_slug.split("_")[0].title() if self.tool_slug else None)
            or "ComposioRun"
        )

        # timestamp: microsecond precision with Z suffix (mirrors Airbyte _rfc3339_now)
        timestamp = (
            datetime.datetime.now(tz=datetime.timezone.utc)
            .strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"
        )

        # status: "started" before, "completed" after, "failed" for workflow.failed
        if stage_str in ("workflow.failed",):
            status = "failed"
        else:
            status = "completed" if after else "started"

        wire_event_type = composio_stage_to_core_event_type(stage_str)

        payload: dict[str, Any] = {
            # ── Core lifecycle fields ──────────────────────────────────────
            "event_type": wire_event_type,
            "workflow_id": workflow_id,
            "run_id": run_id,
            "workflow_type": workflow_type,
            "task_queue": configured.get("task_queue", "composio"),
            "source": "workflow-telemetry",
            "timestamp": timestamp,
            "activity_id": activity_id,
            "activity_type": self.tool_slug or self.event_type,
            "status": status,
            # ── Hook discriminator (lifecycle events are never hook-triggered) ─
            "hook_trigger": False,
            # ── Input / output ─────────────────────────────────────────────
            "activity_input": [self.input] if self.input else [],
            "activity_output": self.output,
            # ── Redacted input (when guardrails redaction is applied) ───────
            "redacted_input": self.redacted_input,
            # ── Error (WorkflowFailed only) ────────────────────────────────
            "error": self.metadata.get("error") if stage_str == "workflow.failed" else None,
            # ── Duration ───────────────────────────────────────────────────
            "duration_ms": self.latency_ms,
            # ── Composio context ───────────────────────────────────────────
            "session_id": self.session_id,
            "user_id": self.user_id,
            "workspace_id": self.workspace_id,
            "toolkit": self.toolkit,
            "tool_slug": self.tool_slug,
            "intent": self.intent,
            "risk": self.risk,
            "cost": self.cost,
            "event_id": self.event_id,
            "parent_event_id": self.parent_event_id,
            "trace_id": self.trace_id,
            "composio_event_type": self.event_type,
            "composio_stage": stage_str,
        }

        # Signal events: use signal_name instead of activity fields
        if stage_str == "signal.received":
            payload["signal_name"] = self.signal_name or self.event_type
            payload["signal_args"] = [self.input] if self.input else []
            for _k in ("activity_id", "activity_type", "activity_input", "activity_output", "status", "duration_ms"):
                payload.pop(_k, None)

        # Workflow-level events (WorkflowStarted/Completed/Failed): strip
        # activity fields — mirrors TS SDK buildWorkflowStarted/Completed/Failed
        # which do NOT include activity_id, activity_type, etc.  Including them
        # causes Core to treat the workflow event as a duplicate ActivityStarted.
        if is_workflow_stage(stage_str):
            for _k in ("activity_id", "activity_type", "activity_input", "activity_output", "status", "duration_ms", "hook_trigger"):
                payload.pop(_k, None)

        # Strip None values — but always keep these falsy fields
        _always_keep = {"hook_trigger", "error"}
        payload = {
            k: v for k, v in payload.items()
            if v is not None or k in _always_keep
        }

        # Optional enrichments from config
        if configured.get("multi_agent_session_id"):
            payload["multi_agent_session_id"] = configured["multi_agent_session_id"]
        if configured.get("agent_id"):
            payload["agent_id"] = configured["agent_id"]
        if configured.get("tool_type"):
            payload["tool_type"] = configured["tool_type"]

        return payload

    def to_hook_payload(self, spans: list[dict[str, Any]]) -> dict[str, Any]:
        """Build a hook event payload for submitting spans to OpenBox Core."""
        from openbox_composio.core_events import (
            composio_stage_to_core_event_type,
            is_workflow_stage,
        )

        configured = self.metadata.get("openbox_config", {})
        stage_str = str(self.stage)

        workflow_id = (
            self.workflow_id
            or configured.get("session_id")
            or self.session_id
            or self.trace_id
            or self.event_id
        )
        run_id = self.trace_id or workflow_id

        if is_workflow_stage(stage_str):
            activity_id = f"{run_id}-wf"
        elif self.parent_event_id:
            activity_id = self.parent_event_id
        else:
            activity_id = self.event_id

        workflow_type = (
            self.toolkit
            or (self.tool_slug.split("_")[0].title() if self.tool_slug else None)
            or "ComposioRun"
        )

        timestamp = (
            datetime.datetime.now(tz=datetime.timezone.utc)
            .strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"
        )

        payload: dict[str, Any] = {
            "event_type": "ActivityStarted",
            "hook_trigger": True,
            "spans": spans,
            "span_count": len(spans),
            "workflow_id": workflow_id,
            "run_id": run_id,
            "workflow_type": workflow_type,
            "task_queue": configured.get("task_queue", "composio"),
            "source": "workflow-telemetry",
            "timestamp": timestamp,
            "activity_id": activity_id,
            "activity_type": self.tool_slug or self.event_type,
            "session_id": self.session_id,
            "tool_slug": self.tool_slug,
            "toolkit": self.toolkit,
        }
        if self.latency_ms is not None:
            payload["duration_ms"] = self.latency_ms

        payload = {k: v for k, v in payload.items() if v is not None}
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
