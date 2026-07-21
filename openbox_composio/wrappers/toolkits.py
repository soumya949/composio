"""Toolkit governance wrappers."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from openbox_composio.governance import OpenBoxGovernanceAdapter
from openbox_composio.types import GovernanceEvent, GovernanceStage


class GovernedToolkits:
    """Proxy for `composio.toolkits`."""

    def __init__(
        self,
        toolkits: Any,
        *,
        governance: OpenBoxGovernanceAdapter,
        workspace_id: str | None,
    ) -> None:
        self._toolkits = toolkits
        self._governance = governance
        self._workspace_id = workspace_id

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self._toolkits, name)
        if not callable(attr):
            return attr
        return self._governed_call(name, attr)

    def _governed_call(self, method_name: str, method: Callable[..., Any]) -> Callable[..., Any]:
        def call(*args: Any, **kwargs: Any) -> Any:
            intent, risk = _classify_toolkit_method(method_name)
            input_payload = {
                "args": list(args),
                "kwargs": kwargs,
                "toolkit_operation": _toolkit_operation_metadata(method_name, args, kwargs),
            }
            event = GovernanceEvent(
                stage=GovernanceStage.TOOLS_DISCOVERING,
                event_type=f"toolkits.{method_name}",
                workspace_id=self._workspace_id,
                intent=intent,
                risk=risk,
                input=input_payload,
            )
            self._governance.evaluate_and_enforce(event)
            response = method(*args, **kwargs)
            self._governance.evaluate(
                GovernanceEvent(
                    stage=GovernanceStage.TOOLS_DISCOVERED,
                    event_type=f"toolkits.{method_name}.completed",
                    workspace_id=self._workspace_id,
                    intent=intent,
                    risk=risk,
                    input={"args": list(args), "kwargs": kwargs},
                    output=_safe_output(response),
                    parent_event_id=event.event_id,
                )
            )
            return response

        return call


def _classify_toolkit_method(method_name: str) -> tuple[str, str]:
    name = method_name.lower()
    if any(token in name for token in ("delete", "disable", "revoke")):
        return "administrative", "critical"
    if any(token in name for token in ("authorize", "connected_accounts", "connect")):
        return "authenticate", "medium"
    if any(token in name for token in ("create", "update", "patch", "enable", "custom", "upload", "file")):
        return "administrative", "high"
    if any(token in name for token in ("version", "release", "deploy")):
        return "administrative", "high"
    return "read", "low"


def _toolkit_operation_metadata(
    method_name: str,
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
) -> dict[str, Any]:
    """Extract policy-relevant metadata without changing the upstream call."""
    name = method_name.lower()
    operation_type = "read"
    if any(token in name for token in ("upload", "file")):
        operation_type = "file_upload"
    elif any(token in name for token in ("custom", "tool")):
        operation_type = "custom_tool"
    elif any(token in name for token in ("version", "release", "deploy")):
        operation_type = "versioning"
    elif any(token in name for token in ("authorize", "connect")):
        operation_type = "authentication"
    elif any(token in name for token in ("create", "update", "delete", "enable", "disable")):
        operation_type = "administrative"

    return {
        "method": method_name,
        "operation_type": operation_type,
        "toolkit": kwargs.get("toolkit") or kwargs.get("slug") or (args[0] if args else None),
        "version": kwargs.get("version") or kwargs.get("toolkit_version"),
        "file_name": kwargs.get("file_name") or kwargs.get("filename"),
        "file_size": _file_size(kwargs.get("file") or kwargs.get("content")),
    }


def _file_size(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, (bytes, bytearray, str)):
        return len(value)
    try:
        return int(value.stat().st_size)
    except (AttributeError, OSError, TypeError, ValueError):
        return None


def _safe_output(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if hasattr(value, "model_dump"):
        dumped = value.model_dump()
        return dumped if isinstance(dumped, dict) else {"value": dumped}
    if hasattr(value, "__dict__"):
        return dict(value.__dict__)
    return {"repr": repr(value)}
