"""Tool discovery and execution governance wrappers."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from openbox_composio.governance import OpenBoxGovernanceAdapter
from openbox_composio.meta_tools import classify_meta_tool_action, is_meta_tool
from openbox_composio.output import _safe_output, govern_output
from openbox_composio.risk import classify_tool_action, inspect_sandbox_payload, is_sandbox_tool
from openbox_composio.types import GovernanceEvent, GovernanceStage, TurnIdentity


class GovernedTools:
    """Proxy for `composio.tools`."""

    def __init__(
        self,
        tools: Any,
        *,
        governance: OpenBoxGovernanceAdapter,
        workspace_id: str | None,
    ) -> None:
        self._tools = tools
        self._governance = governance
        self._workspace_id = workspace_id

    def __getattr__(self, name: str) -> Any:
        return getattr(self._tools, name)

    def get(self, user_id: str, **kwargs: Any) -> Any:
        """Govern tool discovery before and after delegating to Composio."""
        payload = {"user_id": user_id, **kwargs}
        event = GovernanceEvent(
            stage=GovernanceStage.TOOLS_DISCOVERING,
            event_type="tools.get",
            user_id=user_id,
            workspace_id=self._workspace_id,
            intent="read",
            risk="low",
            input=payload,
        )
        self._governance.enforce_gate(event)

        modifiers = kwargs.get("modifiers")
        kwargs["modifiers"] = compose_governance_modifiers(
            modifiers,
            governance=self._governance,
            workspace_id=self._workspace_id,
            user_id=user_id,
        )
        tools = self._tools.get(user_id, **kwargs)
        self._governance.send_telemetry(
            GovernanceEvent(
                stage=GovernanceStage.TOOLS_DISCOVERED,
                event_type="tools.discovered",
                user_id=user_id,
                workspace_id=self._workspace_id,
                intent="read",
                risk="low",
                input=payload,
                output={"count": _safe_len(tools)},
                parent_event_id=event.event_id,
            ),
        )
        return tools

    def execute(self, slug: str, arguments: dict[str, Any], **kwargs: Any) -> Any:
        """Govern direct tool execution."""
        user_id = kwargs.get("user_id")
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
            event_type="tools.execute",
            user_id=user_id,
            workspace_id=self._workspace_id,
            tool_slug=slug,
            intent=intent,
            risk=risk,
            input=input_payload,
        )
        self._governance.enforce_gate(event, orphan_close=True)

        _t0 = time.perf_counter()
        # Correlate real OTel spans with this governed activity (no session_id available here)
        activity_token = self._governance.trace_collector.begin_activity(
            None,
            None,
            event.event_id,
        )
        try:
            response = self._tools.execute(slug, arguments, **kwargs)
        finally:
            self._governance.trace_collector.end_activity(activity_token)
            self._governance.trace_collector.clear_activity(event.event_id)
        _latency_ms = (time.perf_counter() - _t0) * 1000

        # Collect real OTel spans and submit as separate hook events.
        # OpenBox Core rejects spans embedded in lifecycle events.
        import json as _json
        collected_spans = self._governance.trace_collector.get_spans(None, event.event_id) or []
        collected_spans = _json.loads(_json.dumps(collected_spans, default=str))

        after_event = GovernanceEvent(
            stage=after_stage,
            event_type="tools.executed",
            user_id=user_id,
            workspace_id=self._workspace_id,
            tool_slug=slug,
            intent=intent,
            risk=risk,
            input={"slug": slug, "arguments": arguments},
            output=_safe_output(response),
            latency_ms=round(_latency_ms, 2),
            parent_event_id=event.event_id,
        )
        self._governance.send_telemetry(after_event)

        if collected_spans:
            self._governance.submit_hook_spans(after_event, collected_spans)
        return govern_output(
            response,
            governance=self._governance,
            event_type="tools.output",
            workspace_id=self._workspace_id,
            user_id=user_id,
            tool_slug=slug,
            parent_event_id=after_event.event_id,
        )

    def proxy(
        self,
        endpoint: str,
        method: str,
        **kwargs: Any,
    ) -> Any:
        """Govern direct proxy execution to a connected service."""
        user_id = kwargs.get("user_id")
        event = GovernanceEvent(
            stage=GovernanceStage.TOOL_BEFORE_EXECUTE,
            event_type="tools.proxy",
            user_id=user_id,
            workspace_id=self._workspace_id,
            intent="external_api",
            risk="high",
            input={"endpoint": endpoint, "method": method, **kwargs},
        )
        self._governance.enforce_gate(event, orphan_close=True)

        response = self._tools.proxy(endpoint, method, **kwargs)
        after_event = GovernanceEvent(
            stage=GovernanceStage.TOOL_AFTER_EXECUTE,
            event_type="tools.proxy.completed",
            user_id=user_id,
            workspace_id=self._workspace_id,
            intent="external_api",
            risk="high",
            input={"endpoint": endpoint, "method": method, **kwargs},
            output=_safe_output(response),
            parent_event_id=event.event_id,
        )
        self._governance.send_telemetry(after_event)
        return govern_output(
            response,
            governance=self._governance,
            event_type="tools.proxy.output",
            workspace_id=self._workspace_id,
            user_id=user_id,
            parent_event_id=after_event.event_id,
        )


def emit_after_modifier_event(
    *,
    governance: OpenBoxGovernanceAdapter,
    workspace_id: str | None,
    user_id: str | None,
    slug: str | None,
    arguments: dict[str, Any],
    payload: Any,
) -> Any:
    intent, risk = classify_tool_action(slug, arguments)
    event = GovernanceEvent(
        stage=(
            GovernanceStage.SANDBOX_AFTER_EXECUTE
            if is_sandbox_tool(slug)
            else GovernanceStage.TOOL_AFTER_EXECUTE
        ),
        event_type="modifier.after_execute",
        user_id=user_id,
        workspace_id=workspace_id,
        tool_slug=slug,
        intent=intent,
        risk=risk,
        input={"arguments": arguments},
        output=_safe_output(payload),
    )
    governance.send_telemetry(event)
    return govern_output(
        payload,
        governance=governance,
        event_type="modifier.output",
        workspace_id=workspace_id,
        user_id=user_id,
        tool_slug=slug,
        parent_event_id=event.event_id,
    )


def compose_governance_modifiers(
    existing_modifiers: Any,
    *,
    governance: OpenBoxGovernanceAdapter,
    workspace_id: str | None,
    user_id: str | None = None,
) -> list[Any]:
    """Append Composio before/after modifiers that enforce OpenBox governance."""
    from composio import after_execute, before_execute

    modifiers = _as_modifier_list(existing_modifiers)

    def before(tool: str, toolkit: str, params: Any) -> Any:
        slug = tool
        arguments = params.get("arguments", {}) if isinstance(params, dict) else {}
        intent, risk = classify_tool_action(slug, arguments)
        governance.enforce_gate(
            GovernanceEvent(
                stage=(
                    GovernanceStage.SANDBOX_BEFORE_EXECUTE
                    if is_sandbox_tool(slug)
                    else GovernanceStage.TOOL_BEFORE_EXECUTE
                ),
                event_type="modifier.before_execute",
                user_id=user_id,
                workspace_id=workspace_id,
                tool_slug=slug,
                intent=intent,
                risk=risk,
                input={"tool": tool, "toolkit": toolkit, "arguments": arguments},
            ),
            orphan_close=True,
        )
        return params

    def after(tool: str, toolkit: str, response: Any) -> Any:
        arguments = {}
        if isinstance(response, dict):
            arguments = response.get("arguments", {})
        return emit_after_modifier_event(
            governance=governance,
            workspace_id=workspace_id,
            user_id=user_id,
            slug=tool,
            arguments=arguments if isinstance(arguments, dict) else {},
            payload=response,
        )

    return [*modifiers, before_execute(before), after_execute(after)]


def _as_modifier_list(modifiers: Any) -> list[Any]:
    if modifiers is None:
        return []
    if isinstance(modifiers, list):
        return modifiers
    if isinstance(modifiers, tuple):
        return list(modifiers)
    return [modifiers]


def _extract_tool_call(payload: Any) -> tuple[str | None, dict[str, Any]]:
    if isinstance(payload, dict):
        slug = payload.get("slug") or payload.get("tool") or payload.get("tool_slug")
        arguments = payload.get("arguments") or payload.get("args") or {}
        return str(slug) if slug else None, arguments if isinstance(arguments, dict) else {}

    slug = (
        getattr(payload, "slug", None)
        or getattr(payload, "tool", None)
        or getattr(payload, "tool_slug", None)
    )
    arguments = getattr(payload, "arguments", None) or getattr(payload, "args", None) or {}
    return str(slug) if slug else None, arguments if isinstance(arguments, dict) else {}


def _safe_len(value: Any) -> int | None:
    try:
        return len(value)
    except TypeError:
        return None


BeforeExecute = Callable[[Any], Any]
AfterExecute = Callable[[Any], Any]
