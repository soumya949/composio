"""Composio governance event mapping to OpenBox Core lifecycle labels."""

from __future__ import annotations

CORE_WORKFLOW_STARTED = "WorkflowStarted"
CORE_WORKFLOW_COMPLETED = "WorkflowCompleted"
CORE_SIGNAL_RECEIVED = "SignalReceived"
CORE_ACTIVITY_STARTED = "ActivityStarted"
CORE_ACTIVITY_COMPLETED = "ActivityCompleted"
CORE_WORKFLOW_FAILED = "WorkflowFailed"

_BEFORE_STAGES = frozenset({
    "session.updating",
    "session.deleting",
    "tools.discovering",
    "tool.before_execute",
    "auth.before_use",
    "sandbox.before_execute",
    "trigger.before_create",
    "mcp.before_tool_call",
    "output.before_return",
    "signal.received",
})

_AFTER_STAGES = frozenset({
    "session.updated",
    "session.deleted",
    "session.closing",
    "tools.discovered",
    "tool.after_execute",
    "auth.after_use",
    "sandbox.after_execute",
    "trigger.after_create",
    "mcp.after_tool_call",
})


_WORKFLOW_STAGES = frozenset({
    "session.creating",
    "session.closing",
    "session.deleting",
    "session.deleted",
})

_FAILED_STAGES = frozenset({
    "workflow.failed",
})


def composio_stage_to_core_event_type(stage: str) -> str:
    """Map a Composio-specific stage to an OpenBox Core lifecycle event type."""
    if stage == "session.creating":
        return CORE_WORKFLOW_STARTED
    if stage == "session.closing":
        return CORE_WORKFLOW_COMPLETED
    if stage in ("trigger.received", "signal.received"):
        return CORE_SIGNAL_RECEIVED
    if stage in _FAILED_STAGES:
        return CORE_WORKFLOW_FAILED
    if stage in _BEFORE_STAGES:
        return CORE_ACTIVITY_STARTED
    return CORE_ACTIVITY_COMPLETED


def is_before_stage(stage: str) -> bool:
    """Return True if this stage is the 'before' half of a governance pair."""
    return stage in _BEFORE_STAGES


def is_after_stage(stage: str) -> bool:
    """Return True if this stage is the 'after' half of a governance pair or a terminal workflow event."""
    return stage in _AFTER_STAGES or stage in _FAILED_STAGES


def is_workflow_stage(stage: str) -> bool:
    """Return True if this stage maps to a workflow-level event (WorkflowStarted/Completed/Failed)."""
    return stage in _WORKFLOW_STAGES or stage in _FAILED_STAGES
