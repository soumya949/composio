"""Backend runner that executes governed Composio workflows through OpenBoxComposio."""

from __future__ import annotations

import json
import os
from typing import Any

from composio_langgraph import LanggraphProvider
from langchain_openai import ChatOpenAI
from langgraph.prebuilt import create_react_agent

from openbox_composio import OpenBoxComposio


class ConnectionPendingError(Exception):
    """Raised when a toolkit connection is initiated but needs user OAuth completion."""

    def __init__(self, toolkit: str, redirect_url: str | None = None) -> None:
        self.toolkit = toolkit
        self.redirect_url = redirect_url
        super().__init__(f"Connection pending for toolkit '{toolkit}'")


class WorkflowRunner:
    """Run a governed Composio workflow and capture the audit trail."""

    def __init__(self) -> None:
        self.sdk = OpenBoxComposio(
            provider=LanggraphProvider(),
            agent_name="openbox-composio-control-plane",
            hitl_enabled=True,
            hitl_poll_interval_ms=3000,
        )

    def list_sessions(self) -> list[dict[str, Any]]:
        """Return in-memory session snapshots managed by this runner."""
        return [s["snapshot"] for s in _SESSIONS.values()]

    def create_session(self, user_id: str, toolkit: str) -> dict[str, Any]:
        """Create or reuse a governed Composio session scoped to a toolkit."""
        for record in _SESSIONS.values():
            snapshot = record["snapshot"]
            if snapshot["user_id"] == user_id and snapshot["toolkit"] == toolkit:
                return snapshot

        session_options: dict[str, Any] = {
            "toolkits": [toolkit],
            "preload": {"tools": _DEFAULT_TOOLS.get(toolkit, [])},
        }
        if toolkit == "gmail":
            auth_config_id = os.getenv("GMAIL_AUTH_CONFIG_ID")
            if auth_config_id:
                session_options["auth_configs"] = {"gmail": auth_config_id}
            session_options["manage_connections"] = True
        elif toolkit == "slack":
            session_options["manage_connections"] = True
        elif toolkit == "notion":
            auth_config_id = os.getenv("NOTION_AUTH_CONFIG_ID")
            if auth_config_id:
                session_options["auth_configs"] = {"notion": auth_config_id}
            session_options["manage_connections"] = True
        elif toolkit == "googlesheets":
            auth_config_id = os.getenv("GOOGLESHEETS_AUTH_CONFIG_ID")
            if auth_config_id:
                session_options["auth_configs"] = {"googlesheets": auth_config_id}
            session_options["manage_connections"] = True
        elif toolkit == "jira":
            auth_config_id = os.getenv("JIRA_AUTH_CONFIG_ID")
            if auth_config_id:
                session_options["auth_configs"] = {"jira": auth_config_id}
            session_options["manage_connections"] = True

        session = self.sdk.sessions.create(user_id=user_id, **session_options)
        snapshot = {
            "session_id": _extract_session_id(session),
            "user_id": user_id,
            "toolkit": toolkit,
        }
        _SESSIONS[snapshot["session_id"]] = {"session": session, "snapshot": snapshot}
        return snapshot

    def _get_session(self, session_id: str):
        """Return the live governed session or raise."""
        record = _SESSIONS.get(session_id)
        if record is None:
            raise ValueError(f"Session {session_id} not found")
        return record["session"]

    def check_connection(self, session_id: str) -> dict[str, Any]:
        """Check whether the toolkit has an active connection in this session."""
        session = self._get_session(session_id)
        toolkit = _SESSIONS[session_id]["snapshot"]["toolkit"]
        if hasattr(session, "authorize"):
            try:
                auth = session.authorize(toolkit)
                return {"connected": True, "auth": _safe_json(auth)}
            except Exception as exc:  # pragma: no cover - runtime signal from Composio
                return {"connected": False, "message": str(exc)}
        return {"connected": False, "message": "No active connection confirmed"}

    def execute_tool(
        self, session_id: str, tool_slug: str, arguments: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Execute one explicitly selected tool through the governed session."""
        session = self._get_session(session_id)
        toolkit = _SESSIONS[session_id]["snapshot"]["toolkit"]
        before_count = len(self.sdk.audit_log())
        try:
            output = session.execute(tool_slug, arguments or {})
        except Exception as exc:
            if "NoActiveConnection" in str(exc) or "No active connection" in str(exc):
                conn = session.execute("COMPOSIO_MANAGE_CONNECTIONS", {"toolkits": [toolkit]})
                conn_data = _safe_json(conn)
                redirect_url = None
                results = conn_data.get("results", {}) if isinstance(conn_data, dict) else {}
                if toolkit in results:
                    redirect_url = results[toolkit].get("redirect_url")
                raise ConnectionPendingError(toolkit, redirect_url) from exc
            raise
        # Session stays live — WorkflowCompleted is only sent on explicit end_session.
        audit = _safe_json(self.sdk.audit_log()[before_count:])
        return {
            "session_id": _extract_session_id(session),
            "tool_slug": tool_slug,
            "arguments": arguments or {},
            "output": _safe_json(output),
            "audit": audit,
            "event_count": len(audit),
        }

    def end_session(self, session_id: str) -> dict[str, Any]:
        """Explicitly close a governed session — sends WorkflowCompleted to OpenBox.

        This is the ONLY place WorkflowCompleted is sent. The session stays live
        across multiple tool executions and workflow runs until the user explicitly
        terminates it.
        """
        session = self._get_session(session_id)
        before_count = len(self.sdk.audit_log())
        if hasattr(session, 'close'):
            try:
                session.close()
            except Exception:
                pass
        # Remove from in-memory store
        _SESSIONS.pop(session_id, None)
        audit = _safe_json(self.sdk.audit_log()[before_count:])
        return {
            "session_id": session_id,
            "status": "completed",
            "audit": audit,
            "event_count": len(audit),
        }

    def run(self, session_id: str, prompt: str) -> dict[str, Any]:
        """Run an agentic workflow and return the result plus audit log."""
        if prompt == "__audit__":
            return {"audit": _safe_json(self.sdk.audit_log())}

        session = self._get_session(session_id)
        before_count = len(self.sdk.audit_log())
        tools = session.tools()
        model = ChatOpenAI(model=os.getenv("OPENAI_MODEL", "gpt-4.1-mini"))
        agent = create_react_agent(model=model, tools=tools)
        response = agent.invoke({"messages": [{"role": "user", "content": prompt}]})

        # Session stays live — WorkflowCompleted is only sent on explicit end_session.

        messages: list[dict[str, Any]] = []
        for msg in response.get("messages", []):
            content = msg.content if isinstance(msg.content, str) else ""
            tool_calls = getattr(msg, "tool_calls", None) or []
            messages.append(
                {
                    "role": type(msg).__name__.replace("Message", "").upper(),
                    "content": content,
                    "tool_calls": [
                        {"name": tc.get("name"), "args": tc.get("args")} for tc in tool_calls
                    ],
                }
            )

        audit = _safe_json(self.sdk.audit_log()[before_count:])
        return {
            "session_id": _extract_session_id(session),
            "prompt": prompt,
            "messages": _safe_json(messages),
            "audit": audit,
            "event_count": len(audit),
        }


def _extract_session_id(session: Any) -> str:
    """Best-effort extraction of a session identifier."""
    if session is None:
        return "unknown"
    for attr in ("id", "session_id", "_session_id"):
        value = getattr(session, attr, None)
        if value:
            return str(value)
    return str(session)


# In-memory session store. Use Redis for production horizontal scaling.
_SESSIONS: dict[str, dict[str, Any]] = {}

_DEFAULT_TOOLS: dict[str, list[str]] = {
    "github": [
        "GITHUB_LIST_REPOSITORIES_FOR_THE_AUTHENTICATED_USER",
        "GITHUB_GET_THE_AUTHENTICATED_USER",
    ],
    "gmail": [
        "GMAIL_FETCH_EMAILS",
        "GMAIL_CREATE_EMAIL_DRAFT",
    ],
    "slack": [
        "SLACK_LIST_ALL_CHANNELS",
        "SLACK_SEND_MESSAGE",
    ],
    "notion": [
        "NOTION_FETCH_ALL_BLOCK_CONTENTS",
        "NOTION_CREATE_NOTION_PAGE",
    ],
    "googlesheets": [
        "GOOGLESHEETS_BATCH_GET",
        "GOOGLESHEETS_BATCH_UPDATE",
    ],
    "jira": [
        "JIRA_CREATE_ISSUE",
        "JIRA_ADD_COMMENT",
    ],
}


def _safe_json(value: Any) -> Any:
    """Recursively convert any object to JSON-safe primitives."""
    if hasattr(value, "data"):
        return _safe_json(value.data)
    if hasattr(value, "model_dump"):
        return _safe_json(value.model_dump())
    if isinstance(value, list):
        return [_safe_json(v) for v in value]
    if isinstance(value, dict):
        return {k: _safe_json(v) for k, v in value.items()}
    try:
        return json.loads(json.dumps(value, default=str))
    except Exception:
        return str(value)
