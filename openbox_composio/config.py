"""SDK configuration models."""

from __future__ import annotations

import os
from dataclasses import dataclass
from urllib.parse import urlparse

DEFAULT_OPENBOX_URL = "https://core.openbox.ai"


def _load_dotenv_if_available() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv()


@dataclass(slots=True)
class OpenBoxComposioConfig:
    """Runtime configuration for the SDK."""

    openbox_api_key: str | None = None
    composio_api_key: str | None = None
    openbox_url: str = DEFAULT_OPENBOX_URL
    agent_name: str | None = None
    workspace_id: str | None = None
    fail_open: bool = True
    governance_timeout: float = 30.0
    agent_did: str | None = None
    agent_private_key: str | None = None
    hitl_enabled: bool = False
    hitl_poll_interval_ms: int = 5_000
    approval_max_wait_ms: int | None = 3_600_000
    validate_openbox_config: bool = True
    skip_stages: set[str] | None = None
    tool_type_map: dict[str, str] | None = None
    session_id: str | None = None
    multi_agent_session_id: str | None = None
    agent_id: str | None = None
    parent_agent_id: str | None = None
    task_queue: str = "composio"
    deduplicate_events: bool = True
    send_session_events: bool = True
    send_tool_events: bool = True
    send_auth_events: bool = True
    send_sandbox_events: bool = True
    send_trigger_events: bool = True
    send_mcp_events: bool = True
    send_output_events: bool = True

    @classmethod
    def from_values(
        cls,
        *,
        openbox_api_key: str | None = None,
        composio_api_key: str | None = None,
        openbox_url: str | None = None,
        agent_name: str | None = None,
        workspace_id: str | None = None,
        fail_open: bool | None = None,
        governance_timeout: float | None = None,
        agent_did: str | None = None,
        agent_private_key: str | None = None,
        hitl_enabled: bool | None = None,
        hitl_poll_interval_ms: int | None = None,
        approval_max_wait_ms: int | None = None,
        validate_openbox_config: bool = True,
        load_env: bool = True,
        skip_stages: set[str] | list[str] | tuple[str, ...] | None = None,
        tool_type_map: dict[str, str] | None = None,
        session_id: str | None = None,
        multi_agent_session_id: str | None = None,
        agent_id: str | None = None,
        parent_agent_id: str | None = None,
        task_queue: str | None = None,
        deduplicate_events: bool | None = None,
        send_session_events: bool | None = None,
        send_tool_events: bool | None = None,
        send_auth_events: bool | None = None,
        send_sandbox_events: bool | None = None,
        send_trigger_events: bool | None = None,
        send_mcp_events: bool | None = None,
        send_output_events: bool | None = None,
    ) -> OpenBoxComposioConfig:
        """Build config from explicit values with environment fallbacks."""
        if load_env:
            _load_dotenv_if_available()
        config = cls(
            openbox_api_key=openbox_api_key or os.getenv("OPENBOX_API_KEY"),
            composio_api_key=composio_api_key or os.getenv("COMPOSIO_API_KEY"),
            openbox_url=openbox_url or os.getenv("OPENBOX_URL", DEFAULT_OPENBOX_URL),
            agent_name=agent_name or os.getenv("OPENBOX_AGENT_NAME"),
            workspace_id=workspace_id or os.getenv("OPENBOX_WORKSPACE_ID"),
            fail_open=(
                fail_open
                if fail_open is not None
                else os.getenv("OPENBOX_COMPOSIO_FAIL_OPEN", "true").lower()
                in {"1", "true", "yes"}
            ),
            governance_timeout=float(
                governance_timeout
                if governance_timeout is not None
                else os.getenv("OPENBOX_GOVERNANCE_TIMEOUT", "30")
            ),
            agent_did=agent_did or os.getenv("OPENBOX_AGENT_DID"),
            agent_private_key=agent_private_key or os.getenv("OPENBOX_AGENT_PRIVATE_KEY"),
            hitl_enabled=(
                hitl_enabled
                if hitl_enabled is not None
                else os.getenv("OPENBOX_COMPOSIO_HITL_ENABLED", "false").lower()
                in {"1", "true", "yes"}
            ),
            hitl_poll_interval_ms=int(
                hitl_poll_interval_ms
                if hitl_poll_interval_ms is not None
                else os.getenv("OPENBOX_COMPOSIO_HITL_POLL_INTERVAL_MS", "5000")
            ),
            approval_max_wait_ms=(
                approval_max_wait_ms
                if approval_max_wait_ms is not None
                else (
                    int(os.getenv("OPENBOX_COMPOSIO_APPROVAL_MAX_WAIT_MS", "3600000"))
                    if os.getenv("OPENBOX_COMPOSIO_APPROVAL_MAX_WAIT_MS", "") != ""
                    else 3_600_000
                )
            ),
            validate_openbox_config=validate_openbox_config,
            skip_stages=_coerce_set(skip_stages or _csv_env("OPENBOX_COMPOSIO_SKIP_STAGES")),
            tool_type_map=tool_type_map or {},
            session_id=session_id or os.getenv("OPENBOX_SESSION_ID"),
            multi_agent_session_id=multi_agent_session_id
            or os.getenv("OPENBOX_MULTI_AGENT_SESSION_ID"),
            agent_id=agent_id or os.getenv("OPENBOX_AGENT_ID"),
            parent_agent_id=parent_agent_id or os.getenv("OPENBOX_PARENT_AGENT_ID"),
            task_queue=task_queue or os.getenv("OPENBOX_TASK_QUEUE", "composio"),
            deduplicate_events=(
                deduplicate_events
                if deduplicate_events is not None
                else os.getenv("OPENBOX_COMPOSIO_DEDUPLICATE_EVENTS", "true").lower()
                in {"1", "true", "yes"}
            ),
            send_session_events=_bool_value(
                send_session_events,
                "OPENBOX_COMPOSIO_SEND_SESSION_EVENTS",
                True,
            ),
            send_tool_events=_bool_value(
                send_tool_events,
                "OPENBOX_COMPOSIO_SEND_TOOL_EVENTS",
                True,
            ),
            send_auth_events=_bool_value(
                send_auth_events,
                "OPENBOX_COMPOSIO_SEND_AUTH_EVENTS",
                True,
            ),
            send_sandbox_events=_bool_value(
                send_sandbox_events,
                "OPENBOX_COMPOSIO_SEND_SANDBOX_EVENTS",
                True,
            ),
            send_trigger_events=_bool_value(
                send_trigger_events,
                "OPENBOX_COMPOSIO_SEND_TRIGGER_EVENTS",
                True,
            ),
            send_mcp_events=_bool_value(
                send_mcp_events,
                "OPENBOX_COMPOSIO_SEND_MCP_EVENTS",
                True,
            ),
            send_output_events=_bool_value(
                send_output_events,
                "OPENBOX_COMPOSIO_SEND_OUTPUT_EVENTS",
                True,
            ),
        )
        if config.validate_openbox_config:
            config.validate_openbox_settings()
        return config

    @property
    def on_api_error(self) -> str:
        """Return the OpenBox SDK error policy string."""
        return "fail_open" if self.fail_open else "fail_closed"

    def validate_openbox_settings(self) -> None:
        """Validate OpenBox API key shape and URL safety when credentials are configured."""
        if self.openbox_api_key and not _is_valid_openbox_api_key(self.openbox_api_key):
            from openbox_composio.exceptions import OpenBoxComposioConfigError

            raise OpenBoxComposioConfigError(
                "Invalid OpenBox API key format. Expected obx_live_* or obx_test_*."
            )
        _validate_url_security(self.openbox_url)


def _is_valid_openbox_api_key(api_key: str) -> bool:
    return api_key.startswith(("obx_live_", "obx_test_"))


def _validate_url_security(url: str) -> None:
    parsed = urlparse(url)
    is_localhost = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    if parsed.scheme == "http" and not is_localhost:
        from openbox_composio.exceptions import OpenBoxComposioConfigError

        raise OpenBoxComposioConfigError("OpenBox URL must use HTTPS outside localhost.")


def _csv_env(name: str) -> list[str]:
    raw = os.getenv(name, "")
    return [part.strip() for part in raw.split(",") if part.strip()]


def _coerce_set(value: set[str] | list[str] | tuple[str, ...] | None) -> set[str]:
    if value is None:
        return set()
    return set(value)


def _bool_value(value: bool | None, env_name: str, default: bool) -> bool:
    if value is not None:
        return value
    raw = os.getenv(env_name)
    if raw is None:
        return default
    return raw.lower() in {"1", "true", "yes"}
