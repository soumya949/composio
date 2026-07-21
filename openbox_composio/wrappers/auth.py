"""Authentication governance wrappers."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from openbox_composio.governance import OpenBoxGovernanceAdapter
from openbox_composio.types import GovernanceEvent, GovernanceStage


class GovernedAuthResource:
    """Generic proxy for Composio auth resources."""

    def __init__(
        self,
        resource: Any,
        *,
        governance: OpenBoxGovernanceAdapter,
        workspace_id: str | None,
        resource_name: str,
    ) -> None:
        self._resource = resource
        self._governance = governance
        self._workspace_id = workspace_id
        self._resource_name = resource_name

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self._resource, name)
        if not callable(attr):
            return attr
        return self._governed_call(name, attr)

    def initiate(self, *args: Any, **kwargs: Any) -> Any:
        """Govern authentication flow initiation."""
        return self._call_named("initiate", *args, **kwargs)

    def link(self, *args: Any, **kwargs: Any) -> Any:
        """Govern a connection-link operation."""
        return self._call_named("link", *args, **kwargs)

    def wait_for_connection(self, *args: Any, **kwargs: Any) -> Any:
        """Govern polling for a completed connection."""
        return self._call_named("wait_for_connection", *args, **kwargs)

    def _call_named(self, method_name: str, *args: Any, **kwargs: Any) -> Any:
        method = getattr(self._resource, method_name)
        return self._governed_call(method_name, method)(*args, **kwargs)

    def _governed_call(self, method_name: str, method: Callable[..., Any]) -> Callable[..., Any]:
        def call(*args: Any, **kwargs: Any) -> Any:
            intent, risk = _classify_auth_method(method_name)
            event = GovernanceEvent(
                stage=GovernanceStage.AUTH_BEFORE_USE,
                event_type=f"{self._resource_name}.{method_name}",
                workspace_id=self._workspace_id,
                intent=intent,
                risk=risk,
                input={"args": list(args), "kwargs": kwargs},
            )
            self._governance.evaluate_and_enforce(event)
            response = method(*args, **kwargs)
            self._governance.evaluate(
                GovernanceEvent(
                    stage=GovernanceStage.AUTH_AFTER_USE,
                    event_type=f"{self._resource_name}.{method_name}.completed",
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


def _classify_auth_method(method_name: str) -> tuple[str, str]:
    name = method_name.lower()
    if any(token in name for token in ("delete", "revoke", "disable")):
        return "administrative", "critical"
    if any(token in name for token in ("initiate", "link", "wait_for_connection", "connect", "authorize")):
        return "authenticate", "medium"
    if any(token in name for token in ("create", "update", "patch", "enable")):
        return "administrative", "critical"
    return "read", "low"


def _safe_output(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if hasattr(value, "model_dump"):
        dumped = value.model_dump()
        return dumped if isinstance(dumped, dict) else {"value": dumped}
    if hasattr(value, "__dict__"):
        return dict(value.__dict__)
    return {"repr": repr(value)}
