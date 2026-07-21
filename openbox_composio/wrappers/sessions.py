"""Session governance wrappers."""

from __future__ import annotations

from typing import Any

from openbox_composio.governance import OpenBoxGovernanceAdapter
from openbox_composio.meta_tools import classify_meta_tool_action, is_meta_tool
from openbox_composio.risk import (
    classify_session_create,
    classify_tool_action,
    inspect_sandbox_payload,
    is_sandbox_tool,
)
from openbox_composio.types import GovernanceEvent, GovernanceStage
from openbox_composio.wrappers.session_tools import get_governed_session_tools
from openbox_composio.wrappers.tools import _safe_output


def wrap_session(
    session: Any,
    *,
    governance: OpenBoxGovernanceAdapter,
    workspace_id: str | None,
    user_id: str | None,
    parent_event_id: str | None = None,
) -> "GovernedSession":
    """Wrap a raw Composio session so all session methods are governed."""
    return GovernedSession(
        session,
        governance=governance,
        workspace_id=workspace_id,
        user_id=user_id,
        parent_event_id=parent_event_id,
    )


class GovernedSession:
    """Proxy for a Composio ToolRouterSession."""

    def __init__(
        self,
        session: Any,
        *,
        governance: OpenBoxGovernanceAdapter,
        user_id: str | None,
        workspace_id: str | None,
        parent_event_id: str | None = None,
    ) -> None:
        self._session = session
        self._governance = governance
        self._user_id = user_id
        self._workspace_id = workspace_id
        self._session_id = _extract_session_id(session)
        self._parent_event_id = parent_event_id

    def __getattr__(self, name: str) -> Any:
        return getattr(self._session, name)

    @property
    def raw_session(self) -> Any:
        """Return the underlying Composio session."""
        return self._session

    @property
    def session_id(self) -> str | None:
        """Return the Composio session identifier when available."""
        return self._session_id

    def tools(self, *args: Any, **kwargs: Any) -> Any:
        """Govern session-scoped tool discovery."""
        return get_governed_session_tools(
            self._session,
            governance=self._governance,
            workspace_id=self._workspace_id,
            user_id=self._user_id,
            session_id=self._session_id,
            args=args,
            kwargs=kwargs,
            parent_event_id=self._parent_event_id,
        )

    def authorize(self, toolkit: str, **kwargs: Any) -> Any:
        """Govern session-scoped authorization flow."""
        event = GovernanceEvent(
            stage=GovernanceStage.AUTH_BEFORE_USE,
            event_type="session.authorize",
            session_id=self._session_id,
            user_id=self._user_id,
            workspace_id=self._workspace_id,
            intent="authenticate",
            risk="medium",
            input={"toolkit": toolkit, **kwargs},
            parent_event_id=self._parent_event_id,
        )
        self._governance.evaluate_and_enforce(event)
        response = self._session.authorize(toolkit, **kwargs)
        self._governance.evaluate(
            GovernanceEvent(
                stage=GovernanceStage.AUTH_AFTER_USE,
                event_type="session.authorize.completed",
                session_id=self._session_id,
                user_id=self._user_id,
                workspace_id=self._workspace_id,
                intent="authenticate",
                risk="medium",
                input={"toolkit": toolkit, **kwargs},
                output=_safe_output(response),
                parent_event_id=event.event_id,
            )
        )
        return response

    def toolkits(self, *args: Any, **kwargs: Any) -> Any:
        """Govern session toolkit listing."""
        event = GovernanceEvent(
            stage=GovernanceStage.TOOLS_DISCOVERING,
            event_type="session.toolkits",
            session_id=self._session_id,
            user_id=self._user_id,
            workspace_id=self._workspace_id,
            intent="read",
            risk="low",
            input={"args": list(args), **kwargs},
            parent_event_id=self._parent_event_id,
        )
        self._governance.evaluate_and_enforce(event)
        response = self._session.toolkits(*args, **kwargs)
        self._governance.evaluate(
            GovernanceEvent(
                stage=GovernanceStage.TOOLS_DISCOVERED,
                event_type="session.toolkits.completed",
                session_id=self._session_id,
                user_id=self._user_id,
                workspace_id=self._workspace_id,
                intent="read",
                risk="low",
                input={"args": list(args), **kwargs},
                output=_safe_output(response),
                parent_event_id=event.event_id,
            )
        )
        return response

    def execute(self, slug: str, arguments: dict[str, Any], **kwargs: Any) -> Any:
        """Govern session-scoped direct tool execution."""
        return self._run_tool(
            slug,
            arguments,
            event_type="session.execute",
            run_method=lambda: self._session.execute(tool_slug=slug, arguments=arguments, **kwargs),
            kwargs=kwargs,
        )

    def search(self, query: str, **kwargs: Any) -> Any:
        """Govern session tool search (COMPOSIO_SEARCH_TOOLS)."""
        event = GovernanceEvent(
            stage=GovernanceStage.TOOLS_DISCOVERING,
            event_type="session.search",
            session_id=self._session_id,
            user_id=self._user_id,
            workspace_id=self._workspace_id,
            intent="read",
            risk="low",
            input={"query": query, **kwargs},
            parent_event_id=self._parent_event_id,
        )
        self._governance.evaluate_and_enforce(event)
        response = self._session.search(query, **kwargs)
        self._governance.evaluate(
            GovernanceEvent(
                stage=GovernanceStage.TOOLS_DISCOVERED,
                event_type="session.search.completed",
                session_id=self._session_id,
                user_id=self._user_id,
                workspace_id=self._workspace_id,
                intent="read",
                risk="low",
                input={"query": query, **kwargs},
                output=_safe_output(response),
                parent_event_id=event.event_id,
            )
        )
        return response

    def proxy_execute(self, endpoint: str, method: str, **kwargs: Any) -> Any:
        """Govern session-scoped proxy execution."""
        event = GovernanceEvent(
            stage=GovernanceStage.TOOL_BEFORE_EXECUTE,
            event_type="session.proxy_execute",
            session_id=self._session_id,
            user_id=self._user_id,
            workspace_id=self._workspace_id,
            intent="proxy",
            risk="high",
            input={"endpoint": endpoint, "method": method, **kwargs},
            parent_event_id=self._parent_event_id,
        )
        self._governance.evaluate_and_enforce(event)
        response = self._session.proxy_execute(endpoint, method, **kwargs)
        self._governance.evaluate(
            GovernanceEvent(
                stage=GovernanceStage.TOOL_AFTER_EXECUTE,
                event_type="session.proxy_execute.completed",
                session_id=self._session_id,
                user_id=self._user_id,
                workspace_id=self._workspace_id,
                intent="proxy",
                risk="high",
                input={"endpoint": endpoint, "method": method, **kwargs},
                output=_safe_output(response),
                parent_event_id=event.event_id,
            )
        )
        return response

    def update(self, **kwargs: Any) -> Any:
        """Govern session update."""
        event = GovernanceEvent(
            stage=GovernanceStage.SESSION_CREATING,
            event_type="session.update",
            session_id=self._session_id,
            user_id=self._user_id,
            workspace_id=self._workspace_id,
            intent="update",
            risk="medium",
            input=kwargs,
            parent_event_id=self._parent_event_id,
        )
        self._governance.evaluate_and_enforce(event)
        response = self._session.update(**kwargs)
        self._governance.evaluate(
            GovernanceEvent(
                stage=GovernanceStage.SESSION_CREATED,
                event_type="session.update.completed",
                session_id=self._session_id,
                user_id=self._user_id,
                workspace_id=self._workspace_id,
                intent="update",
                risk="medium",
                input=kwargs,
                output=_safe_output(response),
                parent_event_id=event.event_id,
            )
        )
        return response

    def delete(self) -> Any:
        """Govern session deletion."""
        event = GovernanceEvent(
            stage=GovernanceStage.SESSION_CREATING,
            event_type="session.delete",
            session_id=self._session_id,
            user_id=self._user_id,
            workspace_id=self._workspace_id,
            intent="delete",
            risk="critical",
            input={},
            parent_event_id=self._parent_event_id,
        )
        self._governance.evaluate_and_enforce(event)
        response = self._session.delete()
        self._governance.evaluate(
            GovernanceEvent(
                stage=GovernanceStage.SESSION_CREATED,
                event_type="session.delete.completed",
                session_id=self._session_id,
                user_id=self._user_id,
                workspace_id=self._workspace_id,
                intent="delete",
                risk="critical",
                input={},
                output=_safe_output(response),
                parent_event_id=event.event_id,
            )
        )
        return response

    def _run_tool(
        self,
        slug: str,
        arguments: dict[str, Any],
        *,
        event_type: str,
        run_method: Any,
        kwargs: dict[str, Any],
    ) -> Any:
        before_stage = (
            GovernanceStage.SANDBOX_BEFORE_EXECUTE
            if is_sandbox_tool(slug)
            else GovernanceStage.TOOL_BEFORE_EXECUTE
        )
        after_stage = (
            GovernanceStage.SANDBOX_AFTER_EXECUTE
            if is_sandbox_tool(slug)
            else GovernanceStage.TOOL_AFTER_EXECUTE
        )
        intent, risk = classify_tool_action(slug, arguments)
        input_payload: dict[str, Any] = {"slug": slug, "arguments": arguments, **kwargs}
        if is_meta_tool(slug):
            _, _, meta_details = classify_meta_tool_action(slug, arguments)
            input_payload["meta_tool_analysis"] = meta_details
        elif is_sandbox_tool(slug):
            input_payload["sandbox_analysis"] = inspect_sandbox_payload(slug, arguments)
        event = GovernanceEvent(
            stage=before_stage,
            event_type=event_type,
            session_id=self._session_id,
            user_id=self._user_id,
            workspace_id=self._workspace_id,
            tool_slug=slug,
            intent=intent,
            risk=risk,
            input=input_payload,
            parent_event_id=self._parent_event_id,
        )
        self._governance.evaluate_and_enforce(event)
        response = run_method()
        self._governance.evaluate(
            GovernanceEvent(
                stage=after_stage,
                event_type=f"{event_type}.completed",
                session_id=self._session_id,
                user_id=self._user_id,
                workspace_id=self._workspace_id,
                tool_slug=slug,
                intent=intent,
                risk=risk,
                input={"slug": slug, "arguments": arguments, **kwargs},
                output=_safe_output(response),
                parent_event_id=event.event_id,
            )
        )
        return response


class GovernedSessions:
    """Proxy for `composio.sessions`."""

    def __init__(
        self,
        sessions: Any,
        *,
        governance: OpenBoxGovernanceAdapter,
        workspace_id: str | None,
    ) -> None:
        self._sessions = sessions
        self._governance = governance
        self._workspace_id = workspace_id

    def __getattr__(self, name: str) -> Any:
        return getattr(self._sessions, name)

    def _wrap_session(
        self,
        session: Any,
        user_id: str | None,
        parent_event_id: str | None = None,
    ) -> GovernedSession:
        return wrap_session(
            session,
            governance=self._governance,
            workspace_id=self._workspace_id,
            user_id=user_id,
            parent_event_id=parent_event_id,
        )

    def create(self, *, user_id: str, **kwargs: Any) -> GovernedSession:
        """Govern session creation before delegating to Composio."""
        payload = {"user_id": user_id, **kwargs}
        intent, risk = classify_session_create(payload)
        event = GovernanceEvent(
            stage=GovernanceStage.SESSION_CREATING,
            event_type="session.create",
            user_id=user_id,
            workspace_id=self._workspace_id,
            intent=intent,
            risk=risk,
            input=payload,
        )
        self._governance.evaluate_and_enforce(event)

        session = self._sessions.create(user_id=user_id, **kwargs)
        session_id = _extract_session_id(session)
        self._governance.evaluate(
            GovernanceEvent(
                stage=GovernanceStage.SESSION_CREATED,
                event_type="session.created",
                session_id=session_id,
                user_id=user_id,
                workspace_id=self._workspace_id,
                intent=intent,
                risk=risk,
                input=payload,
                output={"session_id": session_id},
                parent_event_id=event.event_id,
            )
        )
        return self._wrap_session(session, user_id=user_id, parent_event_id=event.event_id)

    def use(self, session_id: str, **kwargs: Any) -> GovernedSession:
        """Govern session reuse."""
        event = GovernanceEvent(
            stage=GovernanceStage.SESSION_CREATING,
            event_type="session.use",
            session_id=session_id,
            workspace_id=self._workspace_id,
            intent="read",
            risk="low",
            input={"session_id": session_id, **kwargs},
        )
        self._governance.evaluate_and_enforce(event)
        session = self._sessions.use(session_id, **kwargs)
        user_id = _extract_session_id(session) or session_id
        self._governance.evaluate(
            GovernanceEvent(
                stage=GovernanceStage.SESSION_CREATED,
                event_type="session.used",
                session_id=session_id,
                workspace_id=self._workspace_id,
                intent="read",
                risk="low",
                input={"session_id": session_id, **kwargs},
                output={"session_id": session_id},
                parent_event_id=event.event_id,
            )
        )
        return self._wrap_session(
            session,
            user_id=user_id,
            parent_event_id=event.event_id,
        )

    def delete(self, session_id: str, **kwargs: Any) -> Any:
        """Govern session deletion by ID."""
        event = GovernanceEvent(
            stage=GovernanceStage.SESSION_CREATING,
            event_type="sessions.delete",
            session_id=session_id,
            workspace_id=self._workspace_id,
            intent="delete",
            risk="critical",
            input={"session_id": session_id, **kwargs},
        )
        self._governance.evaluate_and_enforce(event)
        return self._sessions.delete(session_id, **kwargs)


def _extract_session_id(session: Any) -> str | None:
    for attr in ("session_id", "id", "uuid"):
        value = getattr(session, attr, None)
        if value:
            return str(value)
    return None
