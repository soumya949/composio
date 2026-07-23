"""Public SDK entrypoint."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from openbox_composio.config import OpenBoxComposioConfig
from openbox_composio.governance import OpenBoxGovernanceAdapter
from openbox_composio.wrappers.auth import GovernedAuthResource
from openbox_composio.wrappers.mcp import GovernedMCP
from openbox_composio.wrappers.sessions import GovernedSessions, wrap_session
from openbox_composio.wrappers.toolkits import GovernedToolkits
from openbox_composio.wrappers.tools import GovernedTools
from openbox_composio.wrappers.triggers import GovernedTriggers


@dataclass(slots=True)
class OpenBoxComposio:
    """Governed wrapper around a Composio client."""

    composio: Any | None = None
    api_key: str | None = None
    openbox_api_key: str | None = None
    composio_api_key: str | None = None
    provider: Any | None = None
    openbox_url: str | None = None
    agent_name: str | None = None
    workspace_id: str | None = None
    fail_open: bool | None = None
    governance_timeout: float | None = None
    agent_did: str | None = None
    agent_private_key: str | None = None
    hitl_enabled: bool | None = None
    hitl_poll_interval_ms: int | None = None
    validate_openbox_config: bool = True
    load_env: bool = True
    skip_stages: set[str] | list[str] | tuple[str, ...] | None = None
    tool_type_map: dict[str, str] | None = None
    session_id: str | None = None
    multi_agent_session_id: str | None = None
    agent_id: str | None = None
    parent_agent_id: str | None = None
    task_queue: str | None = None
    deduplicate_events: bool | None = None
    send_session_events: bool | None = None
    send_tool_events: bool | None = None
    send_auth_events: bool | None = None
    send_sandbox_events: bool | None = None
    send_trigger_events: bool | None = None
    send_mcp_events: bool | None = None
    send_output_events: bool | None = None
    config: OpenBoxComposioConfig = field(init=False)
    governance: OpenBoxGovernanceAdapter = field(init=False)

    def wrap(self, composio: Any) -> OpenBoxComposio:
        """Attach an existing Composio client to this SDK wrapper."""
        self.composio = composio
        return self

    def __post_init__(self) -> None:
        self.config = OpenBoxComposioConfig.from_values(
            openbox_api_key=self.openbox_api_key or self.api_key,
            composio_api_key=self.composio_api_key,
            openbox_url=self.openbox_url,
            agent_name=self.agent_name,
            workspace_id=self.workspace_id,
            fail_open=self.fail_open,
            governance_timeout=self.governance_timeout,
            agent_did=self.agent_did,
            agent_private_key=self.agent_private_key,
            hitl_enabled=self.hitl_enabled,
            hitl_poll_interval_ms=self.hitl_poll_interval_ms,
            validate_openbox_config=self.validate_openbox_config,
            load_env=self.load_env,
            skip_stages=self.skip_stages,
            tool_type_map=self.tool_type_map,
            session_id=self.session_id,
            multi_agent_session_id=self.multi_agent_session_id,
            agent_id=self.agent_id,
            parent_agent_id=self.parent_agent_id,
            task_queue=self.task_queue,
            deduplicate_events=self.deduplicate_events,
            send_session_events=self.send_session_events,
            send_tool_events=self.send_tool_events,
            send_auth_events=self.send_auth_events,
            send_sandbox_events=self.send_sandbox_events,
            send_trigger_events=self.send_trigger_events,
            send_mcp_events=self.send_mcp_events,
            send_output_events=self.send_output_events,
        )
        self.governance = OpenBoxGovernanceAdapter(self.config)

        if self.composio is None and self.config.composio_api_key:
            from composio import Composio

            composio_kwargs: dict[str, Any] = {"api_key": self.config.composio_api_key}
            if self.provider is not None:
                composio_kwargs["provider"] = self.provider
            self.composio = Composio(**composio_kwargs)

    def __getattr__(self, name: str) -> Any:
        if self.composio is None:
            raise AttributeError(name)
        return getattr(self.composio, name)

    @property
    def sessions(self) -> GovernedSessions:
        """Return governed Composio sessions."""
        if self.composio is None:
            raise AttributeError("sessions")
        return GovernedSessions(
            self.composio.sessions,
            governance=self.governance,
            workspace_id=self.config.workspace_id,
        )

    def create(self, *, user_id: str, **kwargs: Any) -> "GovernedSession":
        """Govern `composio.create(...)` session creation."""
        if self.composio is None:
            raise AttributeError("create")
        return self.sessions.create(user_id=user_id, **kwargs)

    def use(self, session_id: str, **kwargs: Any) -> "GovernedSession":
        """Govern `composio.use(...)` session reuse."""
        if self.composio is None:
            raise AttributeError("use")
        return self.sessions.use(session_id, **kwargs)

    @property
    def tools(self) -> GovernedTools:
        """Return governed Composio tools."""
        if self.composio is None:
            raise AttributeError("tools")
        return GovernedTools(
            self.composio.tools,
            governance=self.governance,
            workspace_id=self.config.workspace_id,
        )

    @property
    def auth_configs(self) -> GovernedAuthResource:
        """Return governed Composio auth config operations."""
        if self.composio is None:
            raise AttributeError("auth_configs")
        return GovernedAuthResource(
            self.composio.auth_configs,
            governance=self.governance,
            workspace_id=self.config.workspace_id,
            resource_name="auth_configs",
        )

    @property
    def connected_accounts(self) -> GovernedAuthResource:
        """Return governed Composio connected account operations."""
        if self.composio is None:
            raise AttributeError("connected_accounts")
        return GovernedAuthResource(
            self.composio.connected_accounts,
            governance=self.governance,
            workspace_id=self.config.workspace_id,
            resource_name="connected_accounts",
        )

    @property
    def triggers(self) -> GovernedTriggers:
        """Return governed Composio trigger operations."""
        if self.composio is None:
            raise AttributeError("triggers")
        return GovernedTriggers(
            self.composio.triggers,
            governance=self.governance,
            workspace_id=self.config.workspace_id,
        )

    @property
    def toolkits(self) -> GovernedToolkits:
        """Return governed Composio toolkit operations."""
        if self.composio is None:
            raise AttributeError("toolkits")
        if not hasattr(self.composio, "toolkits"):
            raise AttributeError(
                "The installed Composio client does not expose a 'toolkits' attribute. "
                "Upgrade composio or use sdk.composio directly."
            )
        return GovernedToolkits(
            self.composio.toolkits,
            governance=self.governance,
            workspace_id=self.config.workspace_id,
        )

    @property
    def mcp(self) -> GovernedMCP:
        """Return governed Composio MCP operations."""
        if self.composio is None:
            raise AttributeError("mcp")
        return GovernedMCP(
            self.composio.mcp,
            governance=self.governance,
            workspace_id=self.config.workspace_id,
        )

    def audit_log(self) -> list[dict[str, Any]]:
        """Return serialized governance events collected by this SDK."""
        return self.governance.audit_log()

    @property
    def raw_composio(self) -> Any | None:
        """Return the underlying Composio client."""
        return self.composio
