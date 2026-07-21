"""Trigger governance wrappers."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from openbox_composio.governance import OpenBoxGovernanceAdapter
from openbox_composio.types import GovernanceEvent, GovernanceStage


class GovernedTriggers:
    """Proxy for `composio.triggers`."""

    def __init__(
        self,
        triggers: Any,
        *,
        governance: OpenBoxGovernanceAdapter,
        workspace_id: str | None,
    ) -> None:
        self._triggers = triggers
        self._governance = governance
        self._workspace_id = workspace_id

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self._triggers, name)
        if not callable(attr):
            return attr
        return self._governed_call(name, attr)

    def govern_event(
        self,
        payload: dict[str, Any],
        *,
        user_id: str | None = None,
    ) -> dict[str, Any]:
        """Govern a received trigger payload before downstream agent execution."""
        self._governance.evaluate_and_enforce(
            GovernanceEvent(
                stage=GovernanceStage.TRIGGER_RECEIVED,
                event_type="trigger.received",
                user_id=user_id,
                workspace_id=self._workspace_id,
                intent="external_api",
                risk="medium",
                input=payload,
            )
        )
        return payload

    def parse(self, payload: dict[str, Any], **kwargs: Any) -> Any:
        """Govern an incoming payload before delegating to Composio parsing."""
        payload = self.govern_event(payload, user_id=kwargs.get("user_id"))
        parser = getattr(self._triggers, "parse")
        return parser(payload, **kwargs)

    def webhook(self, *args: Any, **kwargs: Any) -> Any:
        """Govern webhook registration or retrieval through the normal proxy path."""
        method = getattr(self._triggers, "webhook")
        return self._governed_call("webhook", method)(*args, **kwargs)

    def _governed_call(self, method_name: str, method: Callable[..., Any]) -> Callable[..., Any]:
        def call(*args: Any, **kwargs: Any) -> Any:
            intent, risk = _classify_trigger_method(method_name)
            event = GovernanceEvent(
                stage=GovernanceStage.TRIGGER_BEFORE_CREATE,
                event_type=f"triggers.{method_name}",
                workspace_id=self._workspace_id,
                intent=intent,
                risk=risk,
                input={"args": list(args), "kwargs": kwargs},
            )
            self._governance.evaluate_and_enforce(event)
            response = method(*args, **kwargs)
            self._governance.evaluate(
                GovernanceEvent(
                    stage=GovernanceStage.TRIGGER_AFTER_CREATE,
                    event_type=f"triggers.{method_name}.completed",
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


def _classify_trigger_method(method_name: str) -> tuple[str, str]:
    name = method_name.lower()
    if any(token in name for token in ("delete", "disable")):
        return "delete", "critical"
    if any(token in name for token in ("create", "enable", "subscribe", "set_webhook")):
        return "create", "medium"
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
