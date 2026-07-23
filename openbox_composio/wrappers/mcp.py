"""MCP governance wrappers."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from openbox_composio.governance import OpenBoxGovernanceAdapter
from openbox_composio.output import _safe_output
from openbox_composio.types import GovernanceEvent, GovernanceStage


class GovernedMCP:
    """Proxy for `composio.mcp`."""

    def __init__(
        self,
        mcp: Any,
        *,
        governance: OpenBoxGovernanceAdapter,
        workspace_id: str | None,
    ) -> None:
        self._mcp = mcp
        self._governance = governance
        self._workspace_id = workspace_id

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self._mcp, name)
        if not callable(attr):
            return attr
        return self._governed_call(name, attr)

    def _governed_call(self, method_name: str, method: Callable[..., Any]) -> Callable[..., Any]:
        def call(*args: Any, **kwargs: Any) -> Any:
            intent, risk = _classify_mcp_method(method_name)
            event = GovernanceEvent(
                stage=GovernanceStage.MCP_BEFORE_TOOL_CALL,
                event_type=f"mcp.{method_name}",
                workspace_id=self._workspace_id,
                intent=intent,
                risk=risk,
                input={"args": list(args), "kwargs": kwargs},
            )
            self._governance.evaluate_and_enforce(event)
            response = method(*args, **kwargs)
            self._governance.evaluate(
                GovernanceEvent(
                    stage=GovernanceStage.MCP_AFTER_TOOL_CALL,
                    event_type=f"mcp.{method_name}.completed",
                    workspace_id=self._workspace_id,
                    intent=intent,
                    risk=risk,
                    input={"args": list(args), "kwargs": kwargs},
                    output=_safe_output(response),
                    parent_event_id=event.event_id,
                ),
                fire_and_forget=True,
            )
            return response

        return call


def _classify_mcp_method(method_name: str) -> tuple[str, str]:
    name = method_name.lower()
    if any(token in name for token in ("delete", "revoke")):
        return "administrative", "critical"
    if any(token in name for token in ("create", "update", "generate")):
        return "administrative", "critical"
    return "read", "low"


