"""Intent classification and risk scoring helpers."""

from __future__ import annotations

from typing import Any

from openbox_composio.meta_tools import (
    classify_meta_tool_action,
    is_meta_tool,
)
from openbox_composio.wrappers.sandbox import (
    classify_sandbox_action,
    inspect_sandbox_payload,
    is_sandbox_tool,
)

CRITICAL_TOOL_TOKENS = {
    "delete",
    "remove",
    "drop",
    "revoke",
    "disable",
    "terminate",
}
HIGH_TOOL_TOKENS = {"update", "edit", "patch", "write", "send", "upload", "move"}
CREATE_TOOL_TOKENS = {"create", "add", "invite", "post", "insert"}
READ_TOOL_TOKENS = {"get", "list", "read", "search", "fetch", "find", "retrieve"}
FINANCIAL_TOOL_TOKENS = {"payment", "invoice", "charge", "refund", "bank", "billing"}
ADMIN_TOOL_TOKENS = {"admin", "permission", "role", "scope", "auth", "connection"}
CODE_TOOL_TOKENS = {"bash", "shell", "python", "code", "execute"}


def classify_session_create(payload: dict[str, Any]) -> tuple[str, str]:
    """Classify session creation intent and default risk."""
    if payload.get("sandbox") or payload.get("workbench"):
        return "execute_code", "critical"
    if payload.get("mcp"):
        return "external_api", "medium"
    if payload.get("manage_connections") or payload.get("auth_configs"):
        return "administrative", "critical"
    return "create", "medium"


def classify_tool_action(
    tool_slug: str | None,
    arguments: dict[str, Any] | None = None,
) -> tuple[str, str]:
    """Classify a tool action using conservative slug and argument heuristics."""
    text = " ".join(
        str(part).lower()
        for part in [
            tool_slug or "",
            " ".join((arguments or {}).keys()),
        ]
    )

    if is_meta_tool(tool_slug):
        intent, risk, _ = classify_meta_tool_action(tool_slug, arguments)
        return intent, risk
    if is_sandbox_tool(tool_slug):
        intent, risk, _ = classify_sandbox_action(tool_slug, arguments)
        return intent, risk
    if any(token in text for token in CODE_TOOL_TOKENS):
        return "execute_code", "critical"
    if any(token in text for token in FINANCIAL_TOOL_TOKENS):
        return "financial", "critical"
    if any(token in text for token in ADMIN_TOOL_TOKENS):
        return "administrative", "critical"
    if any(token in text for token in CRITICAL_TOOL_TOKENS):
        return "delete", "critical"
    if any(token in text for token in HIGH_TOOL_TOKENS):
        return "update", "high"
    if any(token in text for token in CREATE_TOOL_TOKENS):
        return "create", "medium"
    if any(token in text for token in READ_TOOL_TOKENS):
        return "read", "low"
    return "external_api", "medium"


# Re-exported from the sandbox governance module so callers can use either path.
__all__ = ["classify_session_create", "classify_tool_action", "is_sandbox_tool", "inspect_sandbox_payload"]
