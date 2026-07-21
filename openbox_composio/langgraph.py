"""LangGraph convenience helpers for Composio-governed tools."""

from __future__ import annotations

from typing import Any

from openbox_composio.client import OpenBoxComposio


def create_governed_langgraph_session(
    sdk: OpenBoxComposio,
    *,
    user_id: str,
    toolkits: list[str] | None = None,
    **session_kwargs: Any,
) -> Any:
    """Create a governed Composio session for a LangGraph workflow."""
    return sdk.create(user_id=user_id, toolkits=toolkits, **session_kwargs)


def get_governed_langgraph_tools(
    sdk: OpenBoxComposio,
    *,
    user_id: str,
    toolkits: list[str] | None = None,
    **session_kwargs: Any,
) -> Any:
    """Create a governed Composio session and return tools for a LangGraph agent."""
    session = create_governed_langgraph_session(
        sdk,
        user_id=user_id,
        toolkits=toolkits,
        **session_kwargs,
    )
    return session.tools()
