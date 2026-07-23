"""Meta-tool classification and inspection helpers.

Composio sessions expose meta tools such as COMPOSIO_SEARCH_TOOLS and
COMPOSIO_MANAGE_CONNECTIONS. This module classifies their risk and extracts
relevant metadata so OpenBox policies can reason over them.
"""

from __future__ import annotations

from typing import Any

from openbox_composio.wrappers.sandbox import (
    classify_sandbox_action as _classify_sandbox_action,
    is_sandbox_tool,
)

META_TOOL_SLUGS = {
    "COMPOSIO_SEARCH_TOOLS",
    "COMPOSIO_MANAGE_CONNECTIONS",
    "COMPOSIO_MULTI_EXECUTE_TOOL",
    "COMPOSIO_REMOTE_WORKBENCH",
    "COMPOSIO_REMOTE_BASH_TOOL",
    "COMPOSIO_GET_TOOL_SCHEMAS",
}

# Slug fragments that indicate a search/discovery meta tool.
_SEARCH_META_TOOL_TOKENS = {"SEARCH_TOOLS", "GET_TOOL_SCHEMAS"}


def is_meta_tool(tool_slug: str | None) -> bool:
    """Return true when the slug is a known Composio meta tool."""
    if not tool_slug:
        return False
    return tool_slug.upper() in META_TOOL_SLUGS


def classify_meta_tool_action(
    tool_slug: str | None,
    arguments: dict[str, Any] | None = None,
) -> tuple[str, str, dict[str, Any]]:
    """Classify a Composio meta tool action and return (intent, risk, details)."""
    slug = (tool_slug or "").upper()
    args = arguments or {}

    if "SEARCH_TOOLS" in slug:
        return _classify_search(args)
    if "GET_TOOL_SCHEMAS" in slug:
        return _classify_get_schemas(args)
    if "MANAGE_CONNECTIONS" in slug:
        return _classify_manage_connections(args)
    if "MULTI_EXECUTE" in slug:
        return _classify_multi_execute(args)
    if is_sandbox_tool(slug):
        intent, risk, details = _classify_sandbox_action(tool_slug, arguments)
        return intent, risk, {"sandbox": details}

    return "external_api", "medium", {"tool_slug": tool_slug}


def _classify_search(args: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    query = str(args.get("query", "")).lower()
    # Queries about deletion or auth changes raise risk.
    if any(token in query for token in ("delete", "remove", "drop", "revoke")):
        return "delete", "critical", {"query": query, "reason": "search_query_destructive"}
    if any(token in query for token in ("payment", "invoice", "billing", "bank")):
        return "financial", "critical", {"query": query, "reason": "search_query_financial"}
    if any(token in query for token in ("admin", "permission", "role", "auth", "connection")):
        return "administrative", "high", {"query": query, "reason": "search_query_admin"}
    return "read", "low", {"query": query}


def _classify_get_schemas(args: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    slugs = _extract_tool_slugs(args)
    return "read", "low", {"tool_slugs": slugs}


def _classify_manage_connections(args: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    toolkits = args.get("toolkits") or args.get("apps") or []
    auth_config_id = args.get("auth_config_id") or args.get("authConfigId")
    # Initiating an auth flow or connection is authentication-class.
    return "administrative", "medium", {
        "toolkits": toolkits,
        "auth_config_id": auth_config_id,
    }


def _classify_multi_execute(args: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    # Lazy import to avoid a circular dependency with risk.py, which imports this module.
    from openbox_composio.risk import classify_tool_action

    calls = _extract_multi_execute_calls(args)
    highest_risk = "low"
    risk_rank = {"low": 0, "medium": 1, "high": 2, "critical": 3}
    call_details: list[dict[str, Any]] = []

    for call in calls:
        call_slug = call.get("tool") or call.get("tool_slug") or call.get("slug")
        call_args = call.get("arguments") or call.get("args") or {}
        if is_sandbox_tool(call_slug):
            intent, risk, details = _classify_sandbox_action(call_slug, call_args)
            intent, risk = intent, risk
        else:
            intent, risk = classify_tool_action(call_slug, call_args)
            details = {}
        if risk_rank.get(risk, 0) > risk_rank.get(highest_risk, 0):
            highest_risk = risk
        call_details.append({
            "tool_slug": call_slug,
            "intent": intent,
            "risk": risk,
            "sandbox_analysis": details.get("sandbox") if is_sandbox_tool(call_slug) else None,
        })

    # Multi-execute is at least medium because it can fan out.
    if risk_rank.get(highest_risk, 0) < risk_rank["medium"]:
        highest_risk = "medium"

    return "execute_multiple", highest_risk, {"calls": call_details}


def _extract_tool_slugs(args: dict[str, Any]) -> list[str]:
    slugs: Any = args.get("tools") or args.get("tool_slugs") or args.get("slugs") or []
    if isinstance(slugs, str):
        return [slugs]
    return [str(s) for s in slugs]


def _extract_multi_execute_calls(args: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract sub-tool call descriptors from a MULTI_EXECUTE payload."""
    # Supported shapes:
    #   { "tool": "GITHUB_CREATE_ISSUE", "arguments": {...} }
    #   { "calls": [{"tool": ..., "arguments": ...}] }
    #   { "tools": [{"tool": ..., "arguments": ...}] }
    if "calls" in args:
        calls = args["calls"]
    elif "tools" in args:
        calls = args["tools"]
    else:
        calls = [args]

    if not isinstance(calls, list):
        calls = [calls]

    normalized_calls: list[dict[str, Any]] = []
    for call in calls:
        if isinstance(call, dict):
            normalized_calls.append(call)
            continue
        if hasattr(call, "model_dump"):
            dumped = call.model_dump()
            normalized_calls.append(dumped if isinstance(dumped, dict) else {"tool": call})
            continue
        if hasattr(call, "dict"):
            dumped = call.dict()
            normalized_calls.append(dumped if isinstance(dumped, dict) else {"tool": call})
            continue
        normalized_calls.append({"tool": call})
    return normalized_calls
