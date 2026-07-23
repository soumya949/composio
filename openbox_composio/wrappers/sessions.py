"""Session governance wrappers."""

from __future__ import annotations

import time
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
from openbox_composio.output import _safe_output
from openbox_composio.wrappers.session_tools import get_governed_session_tools


def wrap_session(
    session: Any,
    *,
    governance: OpenBoxGovernanceAdapter,
    workspace_id: str | None,
    user_id: str | None,
    toolkit: str | None = None,
    parent_event_id: str | None = None,
    workflow_id: str | None = None,
) -> "GovernedSession":
    """Wrap a raw Composio session so all session methods are governed."""
    return GovernedSession(
        session,
        governance=governance,
        workspace_id=workspace_id,
        user_id=user_id,
        toolkit=toolkit,
        parent_event_id=parent_event_id,
        workflow_id=workflow_id,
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
        toolkit: str | None = None,
        parent_event_id: str | None = None,
        workflow_id: str | None = None,
    ) -> None:
        self._session = session
        self._governance = governance
        self._user_id = user_id
        self._workspace_id = workspace_id
        self._toolkit = toolkit
        self._session_id = _extract_session_id(session)
        self._parent_event_id = parent_event_id
        self._workflow_id = workflow_id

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
            toolkit=self._toolkit,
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
            toolkit=toolkit,
            intent="administrative",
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
                toolkit=toolkit,
                intent="administrative",
                risk="medium",
                input={"toolkit": toolkit, **kwargs},
                output=_safe_output(response),
                parent_event_id=event.event_id,
            ),
            fire_and_forget=True,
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
            toolkit=self._toolkit,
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
                toolkit=self._toolkit,
                intent="read",
                risk="low",
                input={"args": list(args), **kwargs},
                output=_safe_output(response),
                parent_event_id=event.event_id,
            ),
            fire_and_forget=True,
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
            ),
            fire_and_forget=True,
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
            intent="external_api",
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
                intent="external_api",
                risk="high",
                input={"endpoint": endpoint, "method": method, **kwargs},
                output=_safe_output(response),
                parent_event_id=event.event_id,
            ),
            fire_and_forget=True,
        )
        return response

    def update(self, **kwargs: Any) -> Any:
        """Govern session update."""
        event = GovernanceEvent(
            stage=GovernanceStage.SESSION_UPDATING,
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
                stage=GovernanceStage.SESSION_UPDATED,
                event_type="session.update.completed",
                session_id=self._session_id,
                user_id=self._user_id,
                workspace_id=self._workspace_id,
                intent="update",
                risk="medium",
                input=kwargs,
                output=_safe_output(response),
                parent_event_id=event.event_id,
            ),
            fire_and_forget=True,
        )
        return response

    def delete(self) -> Any:
        """Govern session deletion."""
        event = GovernanceEvent(
            stage=GovernanceStage.SESSION_DELETING,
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
                stage=GovernanceStage.SESSION_DELETED,
                event_type="session.delete.completed",
                session_id=self._session_id,
                user_id=self._user_id,
                workspace_id=self._workspace_id,
                intent="delete",
                risk="critical",
                input={},
                output=_safe_output(response),
                parent_event_id=event.event_id,
            ),
            fire_and_forget=True,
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
            toolkit=self._toolkit,
            tool_slug=slug,
            intent=intent,
            risk=risk,
            input=input_payload,
            parent_event_id=self._parent_event_id,
            workflow_id=self._workflow_id,
        )
        self._governance.evaluate_and_enforce(event)

        _t0 = time.perf_counter()
        activity_token = self._governance.trace_collector.begin_activity(
            self._session_id,
            self._workflow_id,
            event.event_id,
        )
        try:
            response = run_method()
        finally:
            self._governance.trace_collector.end_activity(activity_token)
        _latency_ms = (time.perf_counter() - _t0) * 1000

        # Collect real OTel spans produced during the tool call and submit
        # them as separate hook events (ActivityStarted + hook_trigger=true).
        # OpenBox Core rejects spans embedded in lifecycle events
        # (ACTIVITY_COMPLETED_WITH_SPANS validation rule).
        import json as _json

        collected_spans = (
            self._governance.trace_collector.get_spans(
                self._session_id,
                event.event_id,
            )
            if self._session_id
            else []
        )
        collected_spans = _json.loads(_json.dumps(collected_spans, default=str))

        after_event = GovernanceEvent(
            stage=after_stage,
            event_type=f"{event_type}.completed",
            session_id=self._session_id,
            user_id=self._user_id,
            workspace_id=self._workspace_id,
            toolkit=self._toolkit,
            tool_slug=slug,
            intent=intent,
            risk=risk,
            input={"slug": slug, "arguments": arguments, **kwargs},
            output=None,
            latency_ms=round(_latency_ms, 2),
            parent_event_id=event.event_id,
            workflow_id=self._workflow_id,
        )
        self._governance.evaluate(after_event, sync_dispatch=True)

        # Submit spans as hook events after the lifecycle event so OpenBox
        # can correlate them with the activity.
        if collected_spans:
            self._governance.submit_hook_spans(after_event, collected_spans)
        return response

    def close(self) -> None:
        """Close the governed session and send WorkflowCompleted.

        Mirrors n8n postExecute and Airbyte close() — seals the workflow
        so the dashboard shows the full lifecycle.
        """
        self._governance.evaluate(
            GovernanceEvent(
                stage=GovernanceStage.SESSION_CLOSING,
                event_type="session.close",
                session_id=self._session_id,
                user_id=self._user_id,
                workspace_id=self._workspace_id,
                toolkit=self._toolkit,
                intent="administrative",
                risk="low",
                input={"session_id": self._session_id},
                output={"status": "completed"},
                parent_event_id=self._parent_event_id,
                workflow_id=self._workflow_id,
            ),
            sync_dispatch=True,
        )
        # Clean up session from span processor
        if self._session_id:
            self._governance.trace_collector.close_session(self._session_id)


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
        toolkit: str | None = None,
        parent_event_id: str | None = None,
        workflow_id: str | None = None,
    ) -> GovernedSession:
        return wrap_session(
            session,
            governance=self._governance,
            workspace_id=self._workspace_id,
            user_id=user_id,
            toolkit=toolkit,
            parent_event_id=parent_event_id,
            workflow_id=workflow_id,
        )

    def create(self, *, user_id: str, **kwargs: Any) -> GovernedSession:
        """Govern session creation before delegating to Composio."""
        import uuid as _uuid

        payload = {"user_id": user_id, **kwargs}
        intent, risk = classify_session_create(payload)
        # Pre-generate a workflow_id so WorkflowStarted and later
        # WorkflowCompleted share the same ID. Uses full UUID to match
        # the format OpenBox Core expects (see n8n/Airbyte SDKs).
        wf_id = str(_uuid.uuid4())
        event = GovernanceEvent(
            stage=GovernanceStage.SESSION_CREATING,
            event_type="session.create",
            user_id=user_id,
            workspace_id=self._workspace_id,
            intent=intent,
            risk=risk,
            input=payload,
            workflow_id=wf_id,
        )
        # sync_dispatch ensures WorkflowStarted arrives at Core before any
        # ActivityStarted events (mirrors n8n preExecute await).
        result = self._governance.evaluate(event, sync_dispatch=True)
        self._governance.enforce(result, session_id=None)

        session = self._sessions.create(user_id=user_id, **kwargs)
        session_id = _extract_session_id(session)
        toolkit = kwargs.get("toolkits")
        if isinstance(toolkit, list) and toolkit:
            toolkit = toolkit[0]
        # Register session in span processor — mirrors n8n sessions.set(sessionId, ...)
        if session_id:
            self._governance.trace_collector.register_session(
                session_id, workflow_type=str(toolkit or "ComposioSession")
            )
        # NOTE: WorkflowCompleted is NOT sent here. The workflow stays open
        # so tool ActivityStarted/Completed events can attach. WorkflowCompleted
        # is sent when the session is explicitly closed (mirrors n8n postExecute
        # and Airbyte close()).
        return self._wrap_session(session, user_id=user_id, toolkit=toolkit, parent_event_id=event.event_id, workflow_id=wf_id)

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
        user_id = kwargs.get("user_id")
        # Register session in span processor for reuse path too
        self._governance.trace_collector.register_session(
            session_id, workflow_type="ComposioSession"
        )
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
            ),
            fire_and_forget=True,
        )
        return self._wrap_session(
            session,
            user_id=user_id,
            toolkit=None,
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
        result = self._sessions.delete(session_id, **kwargs)
        # Clear session from span processor — mirrors n8n sessions.delete + abortedExecutions.delete
        self._governance.trace_collector.close_session(session_id)
        return result


def _extract_session_id(session: Any) -> str | None:
    for attr in ("session_id", "id", "uuid"):
        value = getattr(session, attr, None)
        if value:
            return str(value)
    return None
