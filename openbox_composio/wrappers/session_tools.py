"""Session-scoped tool governance wrappers."""

from __future__ import annotations

from typing import Any

from openbox_composio.governance import OpenBoxGovernanceAdapter
from openbox_composio.types import GovernanceEvent, GovernanceStage
from openbox_composio.wrappers.tools import compose_governance_modifiers


def get_governed_session_tools(
    session: Any,
    *,
    governance: OpenBoxGovernanceAdapter,
    workspace_id: str | None,
    user_id: str | None,
    session_id: str | None,
    toolkit: str | None = None,
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
    parent_event_id: str | None = None,
) -> Any:
    """Govern `session.tools()` and attach governance modifiers."""
    event = GovernanceEvent(
        stage=GovernanceStage.TOOLS_DISCOVERING,
        event_type="session.tools",
        session_id=session_id,
        user_id=user_id,
        workspace_id=workspace_id,
        toolkit=toolkit,
        intent="read",
        risk="low",
        input={"args": list(args), **kwargs},
        parent_event_id=parent_event_id,
    )
    governance.evaluate_and_enforce(event)

    kwargs["modifiers"] = compose_governance_modifiers(
        kwargs.get("modifiers"),
        governance=governance,
        workspace_id=workspace_id,
        user_id=user_id,
    )
    tools = session.tools(*args, **kwargs)
    after_event = GovernanceEvent(
        stage=GovernanceStage.TOOLS_DISCOVERED,
        event_type="session.tools.discovered",
        session_id=session_id,
        user_id=user_id,
        workspace_id=workspace_id,
        toolkit=toolkit,
        intent="read",
        risk="low",
        input={"args": list(args), **kwargs},
        output={"count": _safe_len(tools)},
        parent_event_id=event.event_id,
    )
    governance.evaluate(after_event, fire_and_forget=True)
    return tools


def _safe_len(value: Any) -> int | None:
    try:
        return len(value)
    except TypeError:
        return None
