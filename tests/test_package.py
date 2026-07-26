from types import SimpleNamespace

import pytest

import openbox_composio
from openbox_composio import OpenBoxComposio, get_governed_langgraph_tools
from openbox_composio.exceptions import (
    GovernanceBlockedError,
    GuardrailsValidationError,
    OpenBoxComposioConfigError,
)
from openbox_composio.governance import (
    OpenBoxGovernanceAdapter,
    _resolve_maybe_awaitable,
    _resolve_maybe_awaitable_async,
)
from openbox_composio.output import govern_output
from openbox_composio.types import GovernanceDecision, GovernanceEvent, GovernanceResult


def test_public_wrapper_can_attach_composio_client() -> None:
    composio = object()
    sdk = OpenBoxComposio(load_env=False).wrap(composio)

    assert sdk.composio is composio


def test_config_uses_constructor_values() -> None:
    sdk = OpenBoxComposio(
        openbox_api_key="obx_test_openbox_key",
        composio_api_key="composio-key",
        openbox_url="https://example.test",
        agent_name="agent",
        workspace_id="workspace",
        fail_open=False,
        governance_timeout=5,
        load_env=False,
        skip_stages={"tools.discovering"},
        tool_type_map={"GITHUB_GET_REPO": "external_api"},
        session_id="session",
        multi_agent_session_id="multi",
        task_queue="custom",
        deduplicate_events=False,
    )

    assert sdk.config.openbox_api_key == "obx_test_openbox_key"
    assert sdk.config.composio_api_key == "composio-key"
    assert sdk.config.openbox_url == "https://example.test"
    assert sdk.config.agent_name == "agent"
    assert sdk.config.workspace_id == "workspace"
    assert sdk.config.fail_open is False
    assert sdk.config.on_api_error == "fail_closed"
    assert sdk.config.skip_stages == {"tools.discovering"}
    assert sdk.config.tool_type_map == {"GITHUB_GET_REPO": "external_api"}
    assert sdk.config.session_id == "session"
    assert sdk.config.multi_agent_session_id == "multi"
    assert sdk.config.task_queue == "custom"
    assert sdk.config.deduplicate_events is False


def test_prd_style_api_key_alias_sets_openbox_api_key() -> None:
    sdk = OpenBoxComposio(api_key="obx_test_openbox_key", load_env=False)

    assert sdk.config.openbox_api_key == "obx_test_openbox_key"


def test_invalid_openbox_key_is_rejected() -> None:
    with pytest.raises(OpenBoxComposioConfigError):
        OpenBoxComposio(api_key="not-a-key", load_env=False)


def test_insecure_non_localhost_openbox_url_is_rejected() -> None:
    with pytest.raises(OpenBoxComposioConfigError):
        OpenBoxComposio(openbox_url="http://example.com", load_env=False)


class FakeSessions:
    def __init__(self) -> None:
        self.created_with = None

    def create(self, *, user_id: str, **kwargs: object) -> object:
        self.created_with = {"user_id": user_id, **kwargs}
        return FakeSession("session-1")


class FakeSession:
    def __init__(self, session_id: str) -> None:
        self.id = session_id
        self.tools_called_with = None

    def tools(self, *args: object, **kwargs: object) -> list[str]:
        self.tools_called_with = {"args": args, "kwargs": kwargs}
        return ["tool"]


class FakeComposio:
    def __init__(self) -> None:
        self.sessions = FakeSessions()
        self.tools = FakeTools()
        self.auth_configs = FakeAuthResource()
        self.connected_accounts = FakeAuthResource()
        self.triggers = FakeTriggers()
        self.mcp = FakeMCP()


def test_session_create_is_proxied_through_governed_sessions() -> None:
    composio = FakeComposio()
    sdk = OpenBoxComposio(composio=composio, workspace_id="workspace", load_env=False)

    session = sdk.sessions.create(user_id="user", mcp=True)

    assert session.raw_session is not None
    assert session.session_id == "session-1"
    assert composio.sessions.created_with == {"user_id": "user", "mcp": True}


class FakeTools:
    def __init__(self) -> None:
        self.get_called_with = None
        self.execute_called_with = None

    def get(self, user_id: str, **kwargs: object) -> list[str]:
        self.get_called_with = {"user_id": user_id, **kwargs}
        return ["GITHUB_GET_REPO"]

    def execute(
        self,
        slug: str,
        arguments: dict[str, object],
        **kwargs: object,
    ) -> dict[str, object]:
        self.execute_called_with = {"slug": slug, "arguments": arguments, **kwargs}
        return {"ok": True}


class FakeAuthResource:
    def __init__(self) -> None:
        self.created_with = None

    def create(self, **kwargs: object) -> dict[str, object]:
        self.created_with = kwargs
        return {"id": "auth-1"}


def test_tools_get_attaches_governance_modifiers() -> None:
    composio = FakeComposio()
    sdk = OpenBoxComposio(composio=composio, load_env=False)

    tools = sdk.tools.get("user", toolkits=["github"])

    assert tools == ["GITHUB_GET_REPO"]
    assert composio.tools.get_called_with["user_id"] == "user"
    assert "modifiers" in composio.tools.get_called_with
    assert sdk.governance.events[-1].stage == "tools.discovered"


def test_tools_execute_records_before_and_after_events() -> None:
    composio = FakeComposio()
    sdk = OpenBoxComposio(composio=composio, load_env=False)

    response = sdk.tools.execute("GITHUB_CREATE_ISSUE", {"title": "hello"}, user_id="user")

    assert response == {"ok": True}
    assert composio.tools.execute_called_with["slug"] == "GITHUB_CREATE_ISSUE"
    assert [event.stage for event in sdk.governance.events] == [
        "session.creating",
        "signal.received",
        "tool.before_execute",
        "tool.after_execute",
        "session.closing",
        "output.before_return",
    ]


def test_session_tools_are_governed() -> None:
    composio = FakeComposio()
    sdk = OpenBoxComposio(composio=composio, load_env=False)

    session = sdk.sessions.create(user_id="user")
    tools = session.tools()

    assert tools == ["tool"]
    assert session.raw_session.tools_called_with is not None
    assert "modifiers" in session.raw_session.tools_called_with["kwargs"]


def test_auth_resource_calls_are_governed() -> None:
    composio = FakeComposio()
    sdk = OpenBoxComposio(composio=composio, load_env=False)

    response = sdk.auth_configs.create(toolkit="github")

    assert response == {"id": "auth-1"}
    assert composio.auth_configs.created_with == {"toolkit": "github"}
    assert [event.stage for event in sdk.governance.events] == [
        "auth.before_use",
        "auth.after_use",
    ]


def test_sandbox_tool_uses_sandbox_stages() -> None:
    composio = FakeComposio()
    sdk = OpenBoxComposio(composio=composio, load_env=False)

    sdk.tools.execute("COMPOSIO_REMOTE_BASH_TOOL", {"cmd": "ls"})

    assert [event.stage for event in sdk.governance.events] == [
        "session.creating",
        "signal.received",
        "sandbox.before_execute",
        "sandbox.after_execute",
        "session.closing",
        "output.before_return",
    ]


class FakeTriggers:
    def __init__(self) -> None:
        self.created_with = None

    def create(self, **kwargs: object) -> dict[str, object]:
        self.created_with = kwargs
        return {"id": "trigger-1"}


class FakeMCP:
    def __init__(self) -> None:
        self.created_with = None

    def create(self, **kwargs: object) -> dict[str, object]:
        self.created_with = kwargs
        return {"id": "mcp-1"}


def test_trigger_operations_are_governed() -> None:
    composio = FakeComposio()
    sdk = OpenBoxComposio(composio=composio, load_env=False)

    response = sdk.triggers.create(slug="github.star")

    assert response == {"id": "trigger-1"}
    assert composio.triggers.created_with == {"slug": "github.star"}
    assert [event.stage for event in sdk.governance.events] == [
        "trigger.before_create",
        "trigger.after_create",
    ]


def test_received_trigger_payload_is_governed() -> None:
    composio = FakeComposio()
    sdk = OpenBoxComposio(composio=composio, load_env=False)

    payload = sdk.triggers.govern_event({"event": "push"}, user_id="user")

    assert payload == {"event": "push"}
    assert sdk.governance.events[-1].stage == "trigger.received"


def test_mcp_operations_are_governed() -> None:
    composio = FakeComposio()
    sdk = OpenBoxComposio(composio=composio, load_env=False)

    response = sdk.mcp.create(name="server")

    assert response == {"id": "mcp-1"}
    assert composio.mcp.created_with == {"name": "server"}
    assert [event.stage for event in sdk.governance.events] == [
        "mcp.before_tool_call",
        "mcp.after_tool_call",
    ]


def test_audit_log_serializes_recorded_events() -> None:
    composio = FakeComposio()
    sdk = OpenBoxComposio(composio=composio, load_env=False)

    sdk.tools.execute("GITHUB_GET_REPO", {"repo": "openbox"})

    audit_log = sdk.audit_log()
    assert audit_log[0]["stage"] == "session.creating"
    assert audit_log[-1]["stage"] == "output.before_return"
    assert audit_log[0]["trace_id"] == audit_log[-1]["trace_id"]


def test_governance_normalizes_block_decision() -> None:
    result = OpenBoxGovernanceAdapter._normalize_response(
        {"verdict": "block", "reason": "policy denied"}
    )

    assert result.decision == GovernanceDecision.BLOCK
    assert result.reason == "policy denied"


def test_governance_normalizes_constrain_and_metadata() -> None:
    result = OpenBoxGovernanceAdapter._normalize_response(
        {
            "verdict": "constrain",
            "reason": "use safer tool",
            "metadata": {"route": "safe"},
            "approval_id": "approval-1",
            "guardrails_result": {
                "validation_passed": False,
                "reasons": [{"type": "pii", "field": "output", "reason": "email"}],
            },
            "fallback_used": True,
            "diagnostics": [{"code": "fallback"}],
        }
    )

    assert result.decision == GovernanceDecision.CONSTRAIN
    assert result.metadata == {"route": "safe"}
    assert result.approval_id == "approval-1"
    assert result.guardrails_result is not None
    assert result.guardrails_result.validation_passed is False
    assert result.fallback_used is True
    assert result.diagnostics == [{"code": "fallback"}]


def test_guardrails_failure_raises() -> None:
    sdk = OpenBoxComposio(load_env=False)
    result = OpenBoxGovernanceAdapter._normalize_response(
        {
            "verdict": "allow",
            "guardrails_result": {
                "validation_passed": False,
                "reasons": [{"type": "pii", "field": "output", "reason": "email"}],
            },
        }
    )

    with pytest.raises(GuardrailsValidationError):
        sdk.governance.enforce(result)


class RedactingGovernance:
    def __init__(self) -> None:
        self.events = []

    def enforce_gate(self, event: GovernanceEvent, *, turn: Any = None, orphan_close: bool = False) -> GovernanceResult:
        self.events.append(event)
        return OpenBoxGovernanceAdapter._normalize_response(
            {
                "verdict": "allow",
                "guardrails_result": {
                    "validation_passed": True,
                    "redacted_input": {"safe": True},
                },
            }
        )


def test_output_governance_can_return_redacted_output() -> None:
    governance = RedactingGovernance()

    output = govern_output({"secret": "value"}, governance=governance, event_type="test.output")

    assert output == {"safe": True}


def test_constrain_warns_but_does_not_raise() -> None:
    sdk = OpenBoxComposio(load_env=False)

    with pytest.warns(UserWarning):
        sdk.governance.enforce(
            GovernanceResult(
                decision=GovernanceDecision.CONSTRAIN,
                reason="continue with constraint",
            )
        )


def test_governance_enforce_raises_on_block() -> None:
    sdk = OpenBoxComposio(load_env=False)

    with pytest.raises(GovernanceBlockedError):
        sdk.governance.enforce(
            GovernanceResult(decision=GovernanceDecision.BLOCK, reason="policy denied")
        )


def test_governance_resolves_awaitable_response() -> None:
    async def response() -> dict[str, str]:
        return {"verdict": "allow"}

    assert _resolve_maybe_awaitable(response()) == {"verdict": "allow"}


@pytest.mark.asyncio
async def test_governance_resolves_awaitable_response_async() -> None:
    async def response() -> dict[str, str]:
        return {"verdict": "allow"}

    assert await _resolve_maybe_awaitable_async(response()) == {"verdict": "allow"}


@pytest.mark.asyncio
async def test_governance_evaluate_async_records_event() -> None:
    sdk = OpenBoxComposio(load_env=False)
    result = await sdk.governance.evaluate_async(
        GovernanceEvent(stage="tool.before_execute", event_type="tools.execute")
    )

    assert result.decision == GovernanceDecision.ALLOW
    assert result.fallback_used is True
    assert sdk.governance.events[-1].stage == "tool.before_execute"


def test_governance_event_core_payload_maps_stage() -> None:
    event = GovernanceEvent(
        stage="tool.before_execute",
        event_type="tools.execute",
        tool_slug="HACKERNEWS_GET_TOP_STORIES",
    )

    payload = event.to_core_payload()

    assert payload["event_type"] == "ActivityStarted"
    assert payload["composio_event_type"] == "tools.execute"
    assert payload["composio_stage"] == "tool.before_execute"
    assert payload["activity_type"] == "HACKERNEWS_GET_TOP_STORIES"


def test_skip_stages_bypasses_recording() -> None:
    sdk = OpenBoxComposio(skip_stages={"tool.before_execute"}, load_env=False)

    result = sdk.governance.evaluate(
        GovernanceEvent(stage="tool.before_execute", event_type="tools.execute")
    )

    assert result.decision == GovernanceDecision.ALLOW
    assert sdk.governance.events == []


def test_deduplicate_events_skips_repeated_event_keys() -> None:
    sdk = OpenBoxComposio(load_env=False)
    event = GovernanceEvent(stage="tool.before_execute", event_type="tools.execute")

    sdk.governance.evaluate(event)
    sdk.governance.evaluate(
        GovernanceEvent(stage="tool.before_execute", event_type="tools.execute")
    )

    assert len(sdk.governance.events) == 1


def test_config_enriches_core_payload() -> None:
    sdk = OpenBoxComposio(
        session_id="session-1",
        multi_agent_session_id="multi-1",
        task_queue="queue",
        tool_type_map={"GITHUB_GET_REPO": "external_api"},
        load_env=False,
    )
    event = GovernanceEvent(
        stage="tool.before_execute",
        event_type="tools.execute",
        tool_slug="GITHUB_GET_REPO",
    )

    sdk.governance.evaluate(event)
    payload = sdk.governance.events[0].to_core_payload()

    assert payload["workflow_id"] == "session-1"
    assert payload["multi_agent_session_id"] == "multi-1"
    assert payload["task_queue"] == "queue"
    assert payload["tool_type"] == "external_api"


def test_did_identity_is_forwarded_to_openbox_client() -> None:
    sdk = OpenBoxComposio(
        api_key="obx_test_key",
        agent_did="did:aip:9846ffa5-acf6-5b7a-91d7-2915d2a508fe",
        agent_private_key="UtBn2vGCcKapLXiRfuzSD1IVdNjAngZiQ24WhTRvSeg=",
        load_env=False,
    )

    identity = sdk.governance._client._agent_identity
    assert identity.did == "did:aip:9846ffa5-acf6-5b7a-91d7-2915d2a508fe"


def test_public_exports_baseline() -> None:
    assert set(openbox_composio.__all__) == {
        "OpenBoxComposio",
        "create_governed_langgraph_session",
        "get_governed_langgraph_tools",
    }


def test_event_family_toggle_skips_tool_events() -> None:
    sdk = OpenBoxComposio(send_tool_events=False, load_env=False)

    result = sdk.governance.evaluate(
        GovernanceEvent(stage="tool.before_execute", event_type="tools.execute")
    )

    assert result.decision == GovernanceDecision.ALLOW
    assert sdk.governance.events == []


def test_dedup_allows_same_stage_with_different_inputs() -> None:
    sdk = OpenBoxComposio(load_env=False)

    sdk.governance.evaluate(
        GovernanceEvent(
            stage="tool.before_execute",
            event_type="tools.execute",
            input={"call": 1},
        )
    )
    sdk.governance.evaluate(
        GovernanceEvent(
            stage="tool.before_execute",
            event_type="tools.execute",
            input={"call": 2},
        )
    )

    assert len(sdk.governance.events) == 2


def test_golden_core_payload_shape() -> None:
    event = GovernanceEvent(
        stage="trigger.received",
        event_type="trigger.received",
        user_id="user",
        input={"event": "push"},
        event_id="event-1",
        trace_id="trace-1",
    )

    payload = event.to_core_payload()

    # ── Core lifecycle fields ──────────────────────────────────────────
    assert payload["event_type"] == "SignalReceived"
    assert payload["workflow_id"] == "trace-1"
    assert payload["run_id"] == "trace-1"
    assert payload["workflow_type"] == "ComposioRun"
    assert payload["task_queue"] == "composio"
    assert payload["source"] == "workflow-telemetry"
    assert payload["activity_id"] == "event-1"
    assert payload["activity_type"] == "trigger.received"
    assert payload["status"] == "started"
    assert payload["hook_trigger"] is False

    # ── Input / output ─────────────────────────────────────────────────
    assert payload["activity_input"] == [{"event": "push"}]
    assert "activity_output" not in payload  # None stripped

    # ── Composio context ───────────────────────────────────────────────
    assert payload["event_id"] == "event-1"
    assert payload["trace_id"] == "trace-1"
    assert payload["composio_event_type"] == "trigger.received"
    assert payload["composio_stage"] == "trigger.received"
    assert payload["user_id"] == "user"
    # spans and span_count are NOT in lifecycle payloads — they go in hook events
    assert "span_count" not in payload
    assert "spans" not in payload

    # ── Stripped None fields ───────────────────────────────────────────
    for key in ("session_id", "workspace_id", "toolkit", "tool_slug",
                "intent", "risk", "parent_event_id", "cost",
                "duration_ms", "activity_output"):
        assert key not in payload, f"{key} should have been stripped (None)"

    # ── Timestamp present ──────────────────────────────────────────────
    assert "timestamp" in payload
    assert payload["timestamp"].endswith("Z")


def test_fail_closed_fake_client_error_propagates() -> None:
    class FailingClient:
        def evaluate_raw(self, payload: dict[str, object]) -> None:
            raise RuntimeError("network down")

        def close(self) -> None:
            return None

    sdk = OpenBoxComposio(fail_open=False, load_env=False)
    sdk.governance._client = FailingClient()

    with pytest.raises(RuntimeError, match="network down"):
        sdk.governance.evaluate(
            GovernanceEvent(stage="tool.before_execute", event_type="tools.execute")
        )


@pytest.mark.asyncio
async def test_hitl_polling_resolves_to_allow() -> None:
    class ApprovalClient:
        def __init__(self) -> None:
            self.polls = 0

        async def evaluate_raw(self, payload: dict[str, object]) -> dict[str, object]:
            return {"verdict": "require_approval", "approval_id": "event-1"}

        async def poll_approval(self, params: object) -> object:
            self.polls += 1
            return SimpleNamespace(verdict="allow", reason="approved", expired=False)

        async def close(self) -> None:
            return None

    sdk = OpenBoxComposio(
        hitl_enabled=True,
        hitl_poll_interval_ms=0,
        load_env=False,
    )
    client = ApprovalClient()
    sdk.governance._client = client

    result = await sdk.governance.evaluate_and_enforce_async(
        GovernanceEvent(stage="tool.before_execute", event_type="tools.execute")
    )

    assert result.decision == GovernanceDecision.ALLOW
    assert client.polls == 1


def test_did_signed_headers_are_available_through_openbox_client() -> None:
    from openbox_langgraph.client import build_auth_headers
    from openbox_langgraph.identity import parse_optional_agent_identity_config

    identity = parse_optional_agent_identity_config(
        did="did:aip:9846ffa5-acf6-5b7a-91d7-2915d2a508fe",
        private_key="UtBn2vGCcKapLXiRfuzSD1IVdNjAngZiQ24WhTRvSeg=",
    )
    headers = build_auth_headers(
        "obx_test_key",
        method="POST",
        pathname="/api/v1/governance/evaluate",
        body=b"{}",
        agent_identity=identity,
    )

    assert headers["Authorization"] == "Bearer obx_test_key"
    assert "X-OpenBox-Agent-DID" in headers
    assert "X-OpenBox-Agent-Signature" in headers


def test_langgraph_helper_returns_governed_tools() -> None:
    composio = FakeComposio()
    sdk = OpenBoxComposio(composio=composio, load_env=False)

    tools = get_governed_langgraph_tools(sdk, user_id="user", toolkits=["github"])

    assert tools == ["tool"]
    assert composio.sessions.created_with["toolkits"] == ["github"]
