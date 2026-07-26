"""Output governance helpers."""

from __future__ import annotations

from typing import Any

from openbox_composio.governance import OpenBoxGovernanceAdapter
from openbox_composio.types import GovernanceEvent, GovernanceStage


def govern_output(
    output: Any,
    *,
    governance: OpenBoxGovernanceAdapter,
    event_type: str,
    workspace_id: str | None = None,
    user_id: str | None = None,
    session_id: str | None = None,
    tool_slug: str | None = None,
    parent_event_id: str | None = None,
    workflow_id: str | None = None,
    trace_id: str | None = None,
) -> Any:
    """Evaluate output before returning it while preserving the original shape."""
    result = governance.enforce_gate(
        GovernanceEvent(
            stage=GovernanceStage.OUTPUT_BEFORE_RETURN,
            event_type=event_type,
            session_id=session_id,
            user_id=user_id,
            workspace_id=workspace_id,
            tool_slug=tool_slug,
            intent="read",
            risk="low",
            output=_safe_output(output),
            parent_event_id=parent_event_id,
            workflow_id=workflow_id,
            trace_id=trace_id,
        )
    )
    if result.guardrails_result and result.guardrails_result.redacted_input is not None:
        return result.guardrails_result.redacted_input
    return output


def _safe_output(value: Any) -> dict[str, Any]:
    """Coerce any value to a JSON-safe dict for governance event payloads."""
    if isinstance(value, dict):
        return value
    if hasattr(value, "model_dump"):
        dumped = value.model_dump()
        return dumped if isinstance(dumped, dict) else {"value": dumped}
    if hasattr(value, "__dict__"):
        return dict(value.__dict__)
    return {"repr": repr(value)}
