from openbox_composio import OpenBoxComposio, create_governed_langgraph_session
from openbox_composio.types import GovernanceEvent


class FakeSession:
    id = "session-phase3"

    def tools(self):
        return ["langgraph-tool"]


class FakeSessions:
    def __init__(self):
        self.created_with = None

    def create(self, *, user_id, **kwargs):
        self.created_with = {"user_id": user_id, **kwargs}
        return FakeSession()


class FakeComposio:
    def __init__(self):
        self.sessions = FakeSessions()


def test_langgraph_session_factory_preserves_session_options() -> None:
    composio = FakeComposio()
    sdk = OpenBoxComposio(
        composio=composio,
        load_env=False,
        multi_agent_session_id="multi-1",
        agent_id="worker-1",
        parent_agent_id="orchestrator-1",
    )

    session = create_governed_langgraph_session(
        sdk,
        user_id="user-1",
        toolkits=["github"],
        sandbox={"enable": True, "sandbox_size": "medium"},
    )

    assert session.session_id == "session-phase3"
    assert composio.sessions.created_with == {
        "user_id": "user-1",
        "toolkits": ["github"],
        "sandbox": {"enable": True, "sandbox_size": "medium"},
    }


def test_langgraph_events_include_agent_hierarchy_metadata() -> None:
    sdk = OpenBoxComposio(
        composio=FakeComposio(),
        load_env=False,
        session_id="workflow-1",
        multi_agent_session_id="multi-1",
        agent_id="worker-1",
        parent_agent_id="orchestrator-1",
    )

    sdk.create(user_id="user-1")
    metadata = sdk.governance.events[0].metadata["openbox_config"]

    assert metadata == {
        "session_id": "workflow-1",
        "multi_agent_session_id": "multi-1",
        "agent_id": "worker-1",
        "parent_agent_id": "orchestrator-1",
        "task_queue": "composio",
    }


def test_before_after_events_share_activity_id() -> None:
    sdk = OpenBoxComposio(load_env=False)

    before = GovernanceEvent(
        stage="tool.before_execute",
        event_type="tools.execute",
        tool_slug="GITHUB_GET_REPO",
        trace_id="trace-1",
    )
    after = GovernanceEvent(
        stage="tool.after_execute",
        event_type="tools.execute",
        tool_slug="GITHUB_GET_REPO",
        trace_id="trace-1",
        parent_event_id=before.event_id,
    )

    before_payload = before.to_core_payload()
    after_payload = after.to_core_payload()

    assert before_payload["activity_id"] == before.event_id
    assert after_payload["activity_id"] == before.event_id
    assert before_payload["workflow_id"] == "trace-1"
    assert after_payload["workflow_id"] == "trace-1"
    assert before_payload["run_id"] == "trace-1"
    assert after_payload["run_id"] == "trace-1"
    assert before_payload["event_type"] == "ActivityStarted"
    assert after_payload["event_type"] == "ActivityCompleted"
    assert before_payload["status"] == "started"
    assert after_payload["status"] == "completed"

