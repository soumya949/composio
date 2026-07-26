"""Comprehensive test suite for OpenBox Composio SDK lifecycle, governance, spans, and block paths.

Tests are organized by PRD governance domains and GAP_ANALYSIS closure items.
No main code files are modified — this is a test-only file.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from openbox_composio import OpenBoxComposio
from openbox_composio.core_events import (
    composio_stage_to_core_event_type,
    is_after_stage,
    is_before_stage,
    is_workflow_stage,
    CORE_ACTIVITY_COMPLETED,
    CORE_ACTIVITY_STARTED,
    CORE_SIGNAL_RECEIVED,
    CORE_WORKFLOW_COMPLETED,
    CORE_WORKFLOW_FAILED,
    CORE_WORKFLOW_STARTED,
)
from openbox_composio.exceptions import (
    GovernanceBlockedError,
    GuardrailsValidationError,
)
from openbox_composio.governance import OpenBoxGovernanceAdapter
from openbox_composio.types import (
    GovernanceDecision,
    GovernanceEvent,
    GovernanceResult,
    GovernanceStage,
    TurnIdentity,
)


# ──────────────────────────────────────────────────────────────────────────────
# Test Fakes (self-contained — do not reuse from test_package.py)
# ──────────────────────────────────────────────────────────────────────────────

class FakeSession:
    def __init__(self, session_id: str = "session-1") -> None:
        self.id = session_id
        self.tools_called_with: dict | None = None

    def tools(self, *args: object, **kwargs: object) -> list[str]:
        self.tools_called_with = {"args": args, "kwargs": kwargs}
        return ["tool"]


class FakeSessions:
    def __init__(self) -> None:
        self.created_with: dict | None = None

    def create(self, *, user_id: str, **kwargs: object) -> FakeSession:
        self.created_with = {"user_id": user_id, **kwargs}
        return FakeSession("session-1")


class FakeTools:
    def __init__(self) -> None:
        self.get_called_with: dict | None = None
        self.execute_called_with: dict | None = None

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
        self.created_with: dict | None = None

    def create(self, **kwargs: object) -> dict[str, object]:
        self.created_with = kwargs
        return {"id": "auth-1"}


class FakeTriggers:
    def __init__(self) -> None:
        self.created_with: dict | None = None

    def create(self, **kwargs: object) -> dict[str, object]:
        self.created_with = kwargs
        return {"id": "trigger-1"}


class FakeMCP:
    def __init__(self) -> None:
        self.created_with: dict | None = None

    def create(self, **kwargs: object) -> dict[str, object]:
        self.created_with = kwargs
        return {"id": "mcp-1"}


class FakeComposio:
    def __init__(self) -> None:
        self.sessions = FakeSessions()
        self.tools = FakeTools()
        self.auth_configs = FakeAuthResource()
        self.connected_accounts = FakeAuthResource()
        self.triggers = FakeTriggers()
        self.mcp = FakeMCP()


def _make_sdk(**kwargs: Any) -> OpenBoxComposio:
    """Create an SDK with a FakeComposio and no env loading."""
    composio = FakeComposio()
    return OpenBoxComposio(composio=composio, load_env=False, **kwargs)


# ──────────────────────────────────────────────────────────────────────────────
# 1. Core Event Mapping (GAP #3, PRD §Governance Domains)
# ──────────────────────────────────────────────────────────────────────────────

class TestCoreEventMapping:
    """Verify Composio stages map to OpenBox Core lifecycle labels."""

    def test_session_creating_maps_to_workflow_started(self) -> None:
        assert composio_stage_to_core_event_type("session.creating") == CORE_WORKFLOW_STARTED

    def test_session_closing_maps_to_workflow_completed(self) -> None:
        assert composio_stage_to_core_event_type("session.closing") == CORE_WORKFLOW_COMPLETED

    def test_signal_received_maps_to_signal_received(self) -> None:
        assert composio_stage_to_core_event_type("signal.received") == CORE_SIGNAL_RECEIVED

    def test_trigger_received_maps_to_signal_received(self) -> None:
        assert composio_stage_to_core_event_type("trigger.received") == CORE_SIGNAL_RECEIVED

    def test_tool_before_execute_maps_to_activity_started(self) -> None:
        assert composio_stage_to_core_event_type("tool.before_execute") == CORE_ACTIVITY_STARTED

    def test_tool_after_execute_maps_to_activity_completed(self) -> None:
        assert composio_stage_to_core_event_type("tool.after_execute") == CORE_ACTIVITY_COMPLETED

    def test_sandbox_before_execute_maps_to_activity_started(self) -> None:
        assert composio_stage_to_core_event_type("sandbox.before_execute") == CORE_ACTIVITY_STARTED

    def test_sandbox_after_execute_maps_to_activity_completed(self) -> None:
        assert composio_stage_to_core_event_type("sandbox.after_execute") == CORE_ACTIVITY_COMPLETED

    def test_workflow_failed_maps_to_workflow_failed(self) -> None:
        assert composio_stage_to_core_event_type("workflow.failed") == CORE_WORKFLOW_FAILED

    def test_auth_before_use_maps_to_activity_started(self) -> None:
        assert composio_stage_to_core_event_type("auth.before_use") == CORE_ACTIVITY_STARTED

    def test_mcp_before_tool_call_maps_to_activity_started(self) -> None:
        assert composio_stage_to_core_event_type("mcp.before_tool_call") == CORE_ACTIVITY_STARTED

    def test_output_before_return_maps_to_activity_started(self) -> None:
        assert composio_stage_to_core_event_type("output.before_return") == CORE_ACTIVITY_STARTED

    def test_is_workflow_stage_for_creating(self) -> None:
        assert is_workflow_stage("session.creating") is True

    def test_is_workflow_stage_for_closing(self) -> None:
        assert is_workflow_stage("session.closing") is True

    def test_is_workflow_stage_for_failed(self) -> None:
        assert is_workflow_stage("workflow.failed") is True

    def test_is_workflow_stage_for_tool_execute(self) -> None:
        assert is_workflow_stage("tool.before_execute") is False

    def test_is_before_stage_for_signal_received(self) -> None:
        assert is_before_stage("signal.received") is True

    def test_is_after_stage_for_tool_after_execute(self) -> None:
        assert is_after_stage("tool.after_execute") is True


# ──────────────────────────────────────────────────────────────────────────────
# 2. Per-Tool-Call Lifecycle Event Ordering (PRD §Tool Execution Governance)
# ──────────────────────────────────────────────────────────────────────────────

class TestToolCallLifecycleOrdering:
    """Verify the full lifecycle sequence for a successful tool call."""

    def test_direct_tool_execute_emits_full_lifecycle(self) -> None:
        sdk = _make_sdk()
        sdk.tools.execute("GITHUB_CREATE_ISSUE", {"title": "hello"}, user_id="user")

        stages = [e.stage for e in sdk.governance.events]
        assert stages == [
            "session.creating",       # WorkflowStarted
            "signal.received",        # SignalReceived
            "tool.before_execute",    # ActivityStarted
            "tool.after_execute",     # ActivityCompleted
            "session.closing",        # WorkflowCompleted
            "output.before_return",   # output governance
        ]

    def test_sandbox_tool_execute_emits_full_lifecycle(self) -> None:
        sdk = _make_sdk()
        sdk.tools.execute("COMPOSIO_REMOTE_BASH_TOOL", {"cmd": "ls"})

        stages = [e.stage for e in sdk.governance.events]
        assert stages == [
            "session.creating",
            "signal.received",
            "sandbox.before_execute",
            "sandbox.after_execute",
            "session.closing",
            "output.before_return",
        ]

    def test_workflow_started_has_no_activity_fields(self) -> None:
        """GAP #3: WorkflowStarted must not include activity_id/activity_type."""
        sdk = _make_sdk()
        sdk.tools.execute("GITHUB_GET_REPO", {"repo": "test"}, user_id="user")

        wf_started = sdk.governance.events[0]
        assert wf_started.stage == "session.creating"
        payload = wf_started.to_core_payload()
        assert payload["event_type"] == "WorkflowStarted"
        assert "activity_id" not in payload
        assert "activity_type" not in payload
        assert "status" not in payload
        assert "activity_input" not in payload
        assert "activity_output" not in payload

    def test_workflow_completed_has_no_activity_fields(self) -> None:
        """GAP #3: WorkflowCompleted must not include activity_id/activity_type."""
        sdk = _make_sdk()
        sdk.tools.execute("GITHUB_GET_REPO", {"repo": "test"}, user_id="user")

        wf_completed = [e for e in sdk.governance.events if e.stage == "session.closing"][0]
        payload = wf_completed.to_core_payload()
        assert payload["event_type"] == "WorkflowCompleted"
        assert "activity_id" not in payload
        assert "activity_type" not in payload

    def test_activity_started_has_activity_fields(self) -> None:
        """ActivityStarted must include activity_id, activity_type, status."""
        sdk = _make_sdk()
        sdk.tools.execute("GITHUB_GET_REPO", {"repo": "test"}, user_id="user")

        activity_started = [e for e in sdk.governance.events if e.stage == "tool.before_execute"][0]
        payload = activity_started.to_core_payload()
        assert payload["event_type"] == "ActivityStarted"
        assert "activity_id" in payload
        assert "activity_type" in payload
        assert payload["status"] == "started"

    def test_activity_completed_has_activity_fields(self) -> None:
        """ActivityCompleted must include activity_id, activity_type, status."""
        sdk = _make_sdk()
        sdk.tools.execute("GITHUB_GET_REPO", {"repo": "test"}, user_id="user")

        activity_completed = [e for e in sdk.governance.events if e.stage == "tool.after_execute"][0]
        payload = activity_completed.to_core_payload()
        assert payload["event_type"] == "ActivityCompleted"
        assert "activity_id" in payload
        assert "activity_type" in payload
        assert payload["status"] == "completed"

    def test_signal_received_has_signal_fields(self) -> None:
        """SignalReceived must have signal_name, not activity fields."""
        sdk = _make_sdk()
        sdk.tools.execute("GITHUB_GET_REPO", {"repo": "test"}, user_id="user")

        signal_event = [e for e in sdk.governance.events if e.stage == "signal.received"][0]
        payload = signal_event.to_core_payload()
        assert payload["event_type"] == "SignalReceived"
        assert "signal_name" in payload
        assert "activity_id" not in payload
        assert "activity_type" not in payload

    def test_single_activity_started_per_tool_call(self) -> None:
        """Only one ActivityStarted should appear per tool call (no duplicates)."""
        sdk = _make_sdk()
        sdk.tools.execute("GITHUB_CREATE_ISSUE", {"title": "test"}, user_id="user")

        activity_started_count = sum(
            1 for e in sdk.governance.events if e.stage == "tool.before_execute"
        )
        assert activity_started_count == 1

    def test_single_workflow_started_per_tool_call(self) -> None:
        """Only one WorkflowStarted should appear per tool call."""
        sdk = _make_sdk()
        sdk.tools.execute("GITHUB_CREATE_ISSUE", {"title": "test"}, user_id="user")

        wf_started_count = sum(
            1 for e in sdk.governance.events if e.stage == "session.creating"
        )
        assert wf_started_count == 1

    def test_single_workflow_completed_per_tool_call(self) -> None:
        """Only one WorkflowCompleted should appear per tool call."""
        sdk = _make_sdk()
        sdk.tools.execute("GITHUB_CREATE_ISSUE", {"title": "test"}, user_id="user")

        wf_completed_count = sum(
            1 for e in sdk.governance.events if e.stage == "session.closing"
        )
        assert wf_completed_count == 1

    def test_trace_id_correlation_across_lifecycle(self) -> None:
        """All events in a tool call should share the same trace_id."""
        sdk = _make_sdk()
        sdk.tools.execute("GITHUB_GET_REPO", {"repo": "test"}, user_id="user")

        trace_ids = {e.trace_id for e in sdk.governance.events if e.trace_id}
        assert len(trace_ids) == 1, f"Expected 1 trace_id, got {trace_ids}"

    def test_workflow_id_correlation_across_lifecycle(self) -> None:
        """All events in a tool call should share the same workflow_id."""
        sdk = _make_sdk()
        sdk.tools.execute("GITHUB_GET_REPO", {"repo": "test"}, user_id="user")

        wf_ids = {e.workflow_id for e in sdk.governance.events if e.workflow_id}
        assert len(wf_ids) == 1, f"Expected 1 workflow_id, got {wf_ids}"


# ──────────────────────────────────────────────────────────────────────────────
# 3. Session Creation — No Standalone WorkflowStarted (user-reported fix)
# ──────────────────────────────────────────────────────────────────────────────

class TestSessionCreationNoStandaloneWorkflow:
    """Session creation should NOT emit a standalone WorkflowStarted event."""

    def test_session_create_does_not_emit_workflow_started(self) -> None:
        sdk = _make_sdk()
        sdk.sessions.create(user_id="user")

        stages = [e.stage for e in sdk.governance.events]
        assert "session.creating" not in stages, (
            "Session creation should not emit WorkflowStarted — "
            "each tool call emits its own lifecycle."
        )

    def test_session_create_still_registers_span_processor(self) -> None:
        sdk = _make_sdk()
        session = sdk.sessions.create(user_id="user")

        assert session.session_id == "session-1"
        assert session.raw_session is not None


# ──────────────────────────────────────────────────────────────────────────────
# 4. Block Path — WorkflowCompleted on Block (PRD §Policy Enforcement)
# ──────────────────────────────────────────────────────────────────────────────

class TestBlockPathWorkflowCompletion:
    """Blocked tool calls must emit WorkflowFailed + WorkflowCompleted."""

    def test_block_verdict_closes_workflow(self) -> None:
        """_close_workflow should send both WorkflowFailed and WorkflowCompleted."""
        sdk = _make_sdk()
        event = GovernanceEvent(
            stage=GovernanceStage.TOOL_BEFORE_EXECUTE,
            event_type="tools.execute",
            tool_slug="GITHUB_DELETE_REPO",
            workflow_id="wf-test",
            trace_id="run-test",
        )
        turn = TurnIdentity(workflow_id="wf-test", run_id="run-test")
        error_info = {"type": "block", "message": "policy denied"}

        with patch("openbox_composio.governance._sync_post_event") as mock_post:
            sdk.governance._close_workflow(event, turn, error_info)
            assert mock_post.call_count == 2
            sent_events = [call.args[1] for call in mock_post.call_args_list]
            assert sent_events[0].stage == "workflow.failed"
            assert sent_events[1].stage == "session.closing"

    def test_block_verdict_marks_turn_closed(self) -> None:
        """_close_workflow should set turn.workflow_closed = True."""
        sdk = _make_sdk()
        event = GovernanceEvent(
            stage=GovernanceStage.TOOL_BEFORE_EXECUTE,
            event_type="tools.execute",
            workflow_id="wf-test",
            trace_id="run-test",
        )
        turn = TurnIdentity(workflow_id="wf-test", run_id="run-test")

        with patch("openbox_composio.governance._sync_post_event"):
            sdk.governance._close_workflow(event, turn, {"type": "block"})
            assert turn.workflow_closed is True

    def test_close_workflow_is_idempotent(self) -> None:
        """Calling _close_workflow twice should not send events twice."""
        sdk = _make_sdk()
        event = GovernanceEvent(
            stage=GovernanceStage.TOOL_BEFORE_EXECUTE,
            event_type="tools.execute",
            workflow_id="wf-test",
            trace_id="run-test",
        )
        turn = TurnIdentity(workflow_id="wf-test", run_id="run-test")

        with patch("openbox_composio.governance._sync_post_event") as mock_post:
            sdk.governance._close_workflow(event, turn, {"type": "block"})
            sdk.governance._close_workflow(event, turn, {"type": "block"})
            assert mock_post.call_count == 2  # only first call sends

    def test_workflow_completed_on_block_has_blocked_status(self) -> None:
        """The WorkflowCompleted event on block should have blocked=True in output."""
        sdk = _make_sdk()
        event = GovernanceEvent(
            stage=GovernanceStage.TOOL_BEFORE_EXECUTE,
            event_type="tools.execute",
            workflow_id="wf-test",
            trace_id="run-test",
        )
        turn = TurnIdentity(workflow_id="wf-test", run_id="run-test")

        with patch("openbox_composio.governance._sync_post_event") as mock_post:
            sdk.governance._close_workflow(event, turn, {"type": "block", "message": "denied"})
            completed_event = mock_post.call_args_list[1].args[1]
            assert completed_event.stage == "session.closing"
            assert completed_event.output["blocked"] is True

    def test_enforce_gate_calls_close_workflow_on_block(self) -> None:
        """enforce_gate should call _close_workflow when decision is BLOCK."""
        sdk = _make_sdk(fail_open=False)
        event = GovernanceEvent(
            stage=GovernanceStage.TOOL_BEFORE_EXECUTE,
            event_type="tools.execute",
            tool_slug="DANGEROUS_TOOL",
            workflow_id="wf-block",
            trace_id="run-block",
        )
        turn = TurnIdentity(workflow_id="wf-block", run_id="run-block")

        # Set a client so evaluate doesn't short-circuit to allow.
        # The mock on _sync_post_event returns a block verdict.
        class StubClient:
            def evaluate_raw(self, payload: dict) -> dict:
                return {"verdict": "block", "reason": "policy denied"}

            def close(self) -> None:
                pass

        sdk.governance._client = StubClient()

        with patch("openbox_composio.governance._sync_post_event", return_value={"verdict": "block", "reason": "policy denied"}) as mock_post:
            with pytest.raises(GovernanceBlockedError):
                sdk.governance.enforce_gate(event, turn=turn, orphan_close=True)

            sent_stages = [call.args[1].stage for call in mock_post.call_args_list]
            assert "workflow.failed" in sent_stages
            assert "session.closing" in sent_stages

    def test_orphan_completion_sent_on_block(self) -> None:
        """enforce_gate with orphan_close should send failed ActivityCompleted on block."""
        sdk = _make_sdk(fail_open=False)
        event = GovernanceEvent(
            stage=GovernanceStage.TOOL_BEFORE_EXECUTE,
            event_type="tools.execute",
            tool_slug="DANGEROUS_TOOL",
            workflow_id="wf-block",
            trace_id="run-block",
        )
        turn = TurnIdentity(workflow_id="wf-block", run_id="run-block")

        class StubClient:
            def evaluate_raw(self, payload: dict) -> dict:
                return {"verdict": "block", "reason": "denied"}

            def close(self) -> None:
                pass

        sdk.governance._client = StubClient()

        with patch("openbox_composio.governance._sync_post_event", return_value={"verdict": "block", "reason": "denied"}) as mock_post:
            with pytest.raises(GovernanceBlockedError):
                sdk.governance.enforce_gate(event, turn=turn, orphan_close=True)

            sent_stages = [call.args[1].stage for call in mock_post.call_args_list]
            assert "tool.after_execute" in sent_stages  # orphan completion


# ──────────────────────────────────────────────────────────────────────────────
# 5. Guardrails (GAP #8, PRD §Output Governance)
# ──────────────────────────────────────────────────────────────────────────────

class TestGuardrails:
    """Verify guardrails parsing, validation, and redaction."""

    def test_guardrails_validation_failure_raises(self) -> None:
        sdk = _make_sdk()
        result = OpenBoxGovernanceAdapter._normalize_response({
            "verdict": "allow",
            "guardrails_result": {
                "validation_passed": False,
                "reasons": [{"type": "pii", "field": "output", "reason": "email found"}],
            },
        })
        with pytest.raises(GuardrailsValidationError):
            sdk.governance.enforce(result)

    def test_guardrails_redacted_input_returned(self) -> None:
        from openbox_composio.output import govern_output

        class RedactingGovernance:
            def __init__(self) -> None:
                self.events: list = []

            def enforce_gate(self, event: GovernanceEvent, **kwargs: Any) -> GovernanceResult:
                self.events.append(event)
                return OpenBoxGovernanceAdapter._normalize_response({
                    "verdict": "allow",
                    "guardrails_result": {
                        "validation_passed": True,
                        "redacted_input": {"safe": True},
                    },
                })

        governance = RedactingGovernance()
        output = govern_output(
            {"secret": "value"},
            governance=governance,
            event_type="test.output",
        )
        assert output == {"safe": True}

    def test_guardrails_passed_does_not_raise(self) -> None:
        sdk = _make_sdk()
        result = OpenBoxGovernanceAdapter._normalize_response({
            "verdict": "allow",
            "guardrails_result": {
                "validation_passed": True,
                "reasons": [],
            },
        })
        sdk.governance.enforce(result)  # should not raise

    def test_guardrails_with_redacted_input_in_normalize(self) -> None:
        result = OpenBoxGovernanceAdapter._normalize_response({
            "verdict": "constrain",
            "guardrails_result": {
                "validation_passed": True,
                "redacted_input": {"redacted": True},
            },
        })
        assert result.guardrails_result is not None
        assert result.guardrails_result.redacted_input == {"redacted": True}


# ──────────────────────────────────────────────────────────────────────────────
# 6. Verdict Model (GAP #1, PRD §Intent Classification & Risk Engine)
# ──────────────────────────────────────────────────────────────────────────────

class TestVerdictModel:
    """Verify all GovernanceDecision values are handled."""

    def test_allow_verdict_normalizes(self) -> None:
        result = OpenBoxGovernanceAdapter._normalize_response({"verdict": "allow"})
        assert result.decision == GovernanceDecision.ALLOW

    def test_block_verdict_normalizes(self) -> None:
        result = OpenBoxGovernanceAdapter._normalize_response({"verdict": "block", "reason": "no"})
        assert result.decision == GovernanceDecision.BLOCK
        assert result.reason == "no"

    def test_constrain_verdict_normalizes(self) -> None:
        result = OpenBoxGovernanceAdapter._normalize_response({
            "verdict": "constrain",
            "reason": "use safer tool",
            "metadata": {"route": "safe"},
        })
        assert result.decision == GovernanceDecision.CONSTRAIN
        assert result.metadata == {"route": "safe"}

    def test_require_approval_verdict_normalizes(self) -> None:
        result = OpenBoxGovernanceAdapter._normalize_response({
            "verdict": "require_approval",
            "approval_id": "approval-1",
        })
        assert result.decision == GovernanceDecision.REQUIRE_APPROVAL
        assert result.approval_id == "approval-1"

    def test_halt_verdict_normalizes(self) -> None:
        result = OpenBoxGovernanceAdapter._normalize_response({"verdict": "halt", "reason": "stop"})
        assert result.decision == GovernanceDecision.HALT

    def test_fallback_used_flag_preserved(self) -> None:
        result = OpenBoxGovernanceAdapter._normalize_response({
            "verdict": "allow",
            "fallback_used": True,
        })
        assert result.fallback_used is True

    def test_diagnostics_preserved(self) -> None:
        result = OpenBoxGovernanceAdapter._normalize_response({
            "verdict": "allow",
            "diagnostics": [{"code": "circuit_open"}],
        })
        assert result.diagnostics == [{"code": "circuit_open"}]


# ──────────────────────────────────────────────────────────────────────────────
# 7. Config Surface (GAP #11, PRD §Enterprise Features)
# ──────────────────────────────────────────────────────────────────────────────

class TestConfigSurface:
    """Verify config controls are properly accepted and applied."""

    def test_skip_stages_bypasses_recording(self) -> None:
        sdk = _make_sdk(skip_stages={"tool.before_execute"})
        result = sdk.governance.evaluate(
            GovernanceEvent(stage="tool.before_execute", event_type="tools.execute")
        )
        assert result.decision == GovernanceDecision.ALLOW
        assert sdk.governance.events == []

    def test_send_tool_events_false_skips_tool_events(self) -> None:
        sdk = _make_sdk(send_tool_events=False)
        result = sdk.governance.evaluate(
            GovernanceEvent(stage="tool.before_execute", event_type="tools.execute")
        )
        assert result.decision == GovernanceDecision.ALLOW
        assert sdk.governance.events == []

    def test_send_auth_events_false_skips_auth_events(self) -> None:
        sdk = _make_sdk(send_auth_events=False)
        result = sdk.governance.evaluate(
            GovernanceEvent(stage="auth.before_use", event_type="auth.create")
        )
        assert result.decision == GovernanceDecision.ALLOW
        assert sdk.governance.events == []

    def test_send_sandbox_events_false_skips_sandbox_events(self) -> None:
        sdk = _make_sdk(send_sandbox_events=False)
        result = sdk.governance.evaluate(
            GovernanceEvent(stage="sandbox.before_execute", event_type="sandbox.execute")
        )
        assert result.decision == GovernanceDecision.ALLOW
        assert sdk.governance.events == []

    def test_send_trigger_events_false_skips_trigger_events(self) -> None:
        sdk = _make_sdk(send_trigger_events=False)
        result = sdk.governance.evaluate(
            GovernanceEvent(stage="trigger.before_create", event_type="trigger.create")
        )
        assert result.decision == GovernanceDecision.ALLOW
        assert sdk.governance.events == []

    def test_send_mcp_events_false_skips_mcp_events(self) -> None:
        sdk = _make_sdk(send_mcp_events=False)
        result = sdk.governance.evaluate(
            GovernanceEvent(stage="mcp.before_tool_call", event_type="mcp.create")
        )
        assert result.decision == GovernanceDecision.ALLOW
        assert sdk.governance.events == []

    def test_send_output_events_false_skips_output_events(self) -> None:
        sdk = _make_sdk(send_output_events=False)
        result = sdk.governance.evaluate(
            GovernanceEvent(stage="output.before_return", event_type="output.return")
        )
        assert result.decision == GovernanceDecision.ALLOW
        assert sdk.governance.events == []

    def test_deduplicate_events(self) -> None:
        sdk = _make_sdk()
        event = GovernanceEvent(stage="tool.before_execute", event_type="tools.execute")
        sdk.governance.evaluate(event)
        sdk.governance.evaluate(
            GovernanceEvent(stage="tool.before_execute", event_type="tools.execute")
        )
        assert len(sdk.governance.events) == 1

    def test_dedup_preserves_different_inputs(self) -> None:
        sdk = _make_sdk()
        sdk.governance.evaluate(
            GovernanceEvent(stage="tool.before_execute", event_type="tools.execute", input={"call": 1})
        )
        sdk.governance.evaluate(
            GovernanceEvent(stage="tool.before_execute", event_type="tools.execute", input={"call": 2})
        )
        assert len(sdk.governance.events) == 2

    def test_tool_type_map_enriches_payload(self) -> None:
        sdk = _make_sdk(tool_type_map={"GITHUB_GET_REPO": "external_api"})
        event = GovernanceEvent(
            stage="tool.before_execute",
            event_type="tools.execute",
            tool_slug="GITHUB_GET_REPO",
        )
        sdk.governance.evaluate(event)
        payload = sdk.governance.events[0].to_core_payload()
        assert payload["tool_type"] == "external_api"

    def test_multi_agent_session_id_enriches_payload(self) -> None:
        sdk = _make_sdk(multi_agent_session_id="multi-1")
        event = GovernanceEvent(stage="tool.before_execute", event_type="tools.execute")
        sdk.governance.evaluate(event)
        payload = sdk.governance.events[0].to_core_payload()
        assert payload["multi_agent_session_id"] == "multi-1"

    def test_task_queue_enriches_payload(self) -> None:
        sdk = _make_sdk(task_queue="custom-queue")
        event = GovernanceEvent(stage="tool.before_execute", event_type="tools.execute")
        sdk.governance.evaluate(event)
        payload = sdk.governance.events[0].to_core_payload()
        assert payload["task_queue"] == "custom-queue"


# ──────────────────────────────────────────────────────────────────────────────
# 8. Fail-Open / Fail-Closed (GAP #4)
# ──────────────────────────────────────────────────────────────────────────────

class TestFailOpenFailClosed:
    """Verify fail-open and fail-closed behavior."""

    def test_fail_closed_propagates_network_error(self) -> None:
        class FailingClient:
            def evaluate_raw(self, payload: dict) -> None:
                raise RuntimeError("network down")

            def close(self) -> None:
                pass

        sdk = _make_sdk(fail_open=False)
        sdk.governance._client = FailingClient()

        with pytest.raises(RuntimeError, match="network down"):
            sdk.governance.evaluate(
                GovernanceEvent(stage="tool.before_execute", event_type="tools.execute")
            )

    def test_fail_open_returns_allow_on_no_client(self) -> None:
        sdk = _make_sdk()  # no client by default with load_env=False
        result = sdk.governance.evaluate(
            GovernanceEvent(stage="tool.before_execute", event_type="tools.execute")
        )
        assert result.decision == GovernanceDecision.ALLOW
        assert result.fallback_used is True


# ──────────────────────────────────────────────────────────────────────────────
# 9. HITL (GAP #2, PRD §Enterprise Features — Human Approval Workflows)
# ──────────────────────────────────────────────────────────────────────────────

class TestHITL:
    """Verify HITL approval polling."""

    @pytest.mark.asyncio
    async def test_hitl_polling_resolves_to_allow(self) -> None:
        class ApprovalClient:
            def __init__(self) -> None:
                self.polls = 0

            async def evaluate_raw(self, payload: dict) -> dict:
                return {"verdict": "require_approval", "approval_id": "event-1"}

            async def poll_approval(self, params: object) -> object:
                self.polls += 1
                return SimpleNamespace(verdict="allow", reason="approved", expired=False)

            async def close(self) -> None:
                pass

        sdk = _make_sdk(hitl_enabled=True, hitl_poll_interval_ms=0)
        client = ApprovalClient()
        sdk.governance._client = client

        result = await sdk.governance.evaluate_and_enforce_async(
            GovernanceEvent(stage="tool.before_execute", event_type="tools.execute")
        )
        assert result.decision == GovernanceDecision.ALLOW
        assert client.polls == 1


# ──────────────────────────────────────────────────────────────────────────────
# 10. Governance Domains (PRD §1-9)
# ──────────────────────────────────────────────────────────────────────────────

class TestGovernanceDomains:
    """Verify all PRD governance domains have before/after event pairs."""

    def test_auth_governance_emits_before_after(self) -> None:
        sdk = _make_sdk()
        sdk.auth_configs.create(toolkit="github")
        stages = [e.stage for e in sdk.governance.events]
        assert stages == ["auth.before_use", "auth.after_use"]

    def test_trigger_governance_emits_before_after(self) -> None:
        sdk = _make_sdk()
        sdk.triggers.create(slug="github.star")
        stages = [e.stage for e in sdk.governance.events]
        assert stages == ["trigger.before_create", "trigger.after_create"]

    def test_mcp_governance_emits_before_after(self) -> None:
        sdk = _make_sdk()
        sdk.mcp.create(name="server")
        stages = [e.stage for e in sdk.governance.events]
        assert stages == ["mcp.before_tool_call", "mcp.after_tool_call"]

    def test_trigger_received_governed(self) -> None:
        sdk = _make_sdk()
        payload = sdk.triggers.govern_event({"event": "push"}, user_id="user")
        assert payload == {"event": "push"}
        assert sdk.governance.events[-1].stage == "trigger.received"

    def test_tool_discovery_governed(self) -> None:
        sdk = _make_sdk()
        sdk.tools.get("user", toolkits=["github"])
        assert sdk.governance.events[-1].stage == "tools.discovered"

    def test_session_tools_are_governed(self) -> None:
        sdk = _make_sdk()
        session = sdk.sessions.create(user_id="user")
        tools = session.tools()
        assert tools == ["tool"]
        assert "modifiers" in session.raw_session.tools_called_with["kwargs"]


# ──────────────────────────────────────────────────────────────────────────────
# 11. Audit Log (PRD §Audit Logs, GAP #9)
# ──────────────────────────────────────────────────────────────────────────────

class TestAuditLog:
    """Verify audit log serialization and trace correlation."""

    def test_audit_log_contains_all_events(self) -> None:
        sdk = _make_sdk()
        sdk.tools.execute("GITHUB_GET_REPO", {"repo": "test"}, user_id="user")
        audit = sdk.audit_log()
        assert len(audit) == 6  # full lifecycle
        assert audit[0]["stage"] == "session.creating"
        assert audit[-1]["stage"] == "output.before_return"

    def test_audit_log_trace_id_correlation(self) -> None:
        sdk = _make_sdk()
        sdk.tools.execute("GITHUB_GET_REPO", {"repo": "test"}, user_id="user")
        audit = sdk.audit_log()
        trace_ids = {entry["trace_id"] for entry in audit if entry.get("trace_id")}
        assert len(trace_ids) == 1

    def test_audit_log_includes_signal_name(self) -> None:
        sdk = _make_sdk()
        sdk.tools.execute("GITHUB_GET_REPO", {"repo": "test"}, user_id="user")
        audit = sdk.audit_log()
        signal_entry = [e for e in audit if e["stage"] == "signal.received"][0]
        assert signal_entry.get("signal_name") == "tool_call"


# ──────────────────────────────────────────────────────────────────────────────
# 12. TurnIdentity (mirrors TS SDK ObTurn)
# ──────────────────────────────────────────────────────────────────────────────

class TestTurnIdentity:
    """Verify TurnIdentity behavior for workflow correlation."""

    def test_turn_identity_defaults(self) -> None:
        turn = TurnIdentity(workflow_id="wf-1", run_id="run-1")
        assert turn.workflow_closed is False
        assert turn.pre_screen is None

    def test_turn_identity_workflow_closed_flag(self) -> None:
        turn = TurnIdentity(workflow_id="wf-1", run_id="run-1")
        turn.workflow_closed = True
        assert turn.workflow_closed is True

    def test_turn_identity_with_pre_screen(self) -> None:
        from openbox_composio.types import PreScreenSummary
        turn = TurnIdentity(
            workflow_id="wf-1",
            run_id="run-1",
            pre_screen=PreScreenSummary(verdict="allow", activity_id="act-1"),
        )
        assert turn.pre_screen is not None
        assert turn.pre_screen.verdict == "allow"


# ──────────────────────────────────────────────────────────────────────────────
# 13. Hook Payload (Spans)
# ──────────────────────────────────────────────────────────────────────────────

class TestHookPayload:
    """Verify hook payload structure for span submission."""

    def test_hook_payload_has_correct_structure(self) -> None:
        event = GovernanceEvent(
            stage="tool.after_execute",
            event_type="tools.executed",
            tool_slug="GITHUB_GET_REPO",
            parent_event_id="parent-1",
            workflow_id="wf-1",
            trace_id="run-1",
        )
        spans = [{"span_id": "abc", "name": "test", "stage": "completed"}]
        payload = event.to_hook_payload(spans)

        assert payload["event_type"] == "ActivityStarted"
        assert payload["hook_trigger"] is True
        assert payload["spans"] == spans
        assert payload["span_count"] == 1
        assert payload["workflow_id"] == "wf-1"
        assert payload["run_id"] == "run-1"
        assert payload["activity_id"] == "parent-1"

    def test_hook_payload_strips_none_values(self) -> None:
        event = GovernanceEvent(
            stage="tool.after_execute",
            event_type="tools.executed",
            parent_event_id="parent-1",
        )
        payload = event.to_hook_payload([])
        assert "toolkit" not in payload
        assert "tool_slug" not in payload


# ──────────────────────────────────────────────────────────────────────────────
# 14. Core Payload — Golden Shape (GAP #3)
# ──────────────────────────────────────────────────────────────────────────────

class TestCorePayloadGoldenShape:
    """Verify Core payload structure matches OpenBox wire spec."""

    def test_activity_started_payload_shape(self) -> None:
        event = GovernanceEvent(
            stage="tool.before_execute",
            event_type="tools.execute",
            tool_slug="GITHUB_GET_REPO",
            user_id="user",
            input={"slug": "GITHUB_GET_REPO"},
            event_id="event-1",
            trace_id="trace-1",
        )
        p = event.to_core_payload()
        assert p["event_type"] == "ActivityStarted"
        assert p["activity_id"] == "event-1"
        assert p["activity_type"] == "GITHUB_GET_REPO"
        assert p["status"] == "started"
        assert p["hook_trigger"] is False
        assert p["source"] == "workflow-telemetry"
        assert p["task_queue"] == "composio"
        assert p["workflow_type"] == "Github"
        assert "timestamp" in p
        assert p["timestamp"].endswith("Z")

    def test_activity_completed_payload_shape(self) -> None:
        event = GovernanceEvent(
            stage="tool.after_execute",
            event_type="tools.executed",
            tool_slug="GITHUB_GET_REPO",
            user_id="user",
            input={"slug": "GITHUB_GET_REPO"},
            output={"ok": True},
            latency_ms=42.5,
            parent_event_id="parent-1",
            event_id="event-2",
            trace_id="trace-1",
        )
        p = event.to_core_payload()
        assert p["event_type"] == "ActivityCompleted"
        assert p["activity_id"] == "parent-1"
        assert p["status"] == "completed"
        assert p["duration_ms"] == 42.5

    def test_signal_received_payload_shape(self) -> None:
        event = GovernanceEvent(
            stage="signal.received",
            event_type="signal.received",
            signal_name="tool_call",
            user_id="user",
            input={"slug": "GITHUB_GET_REPO"},
            event_id="event-1",
            trace_id="trace-1",
        )
        p = event.to_core_payload()
        assert p["event_type"] == "SignalReceived"
        assert p["signal_name"] == "tool_call"
        assert p["signal_args"] == [{"slug": "GITHUB_GET_REPO"}]
        assert "activity_id" not in p
        assert "activity_type" not in p
        assert "status" not in p

    def test_workflow_started_payload_shape(self) -> None:
        event = GovernanceEvent(
            stage="session.creating",
            event_type="workflow.started",
            toolkit="github",
            workflow_id="wf-1",
            trace_id="run-1",
            event_id="event-1",
        )
        p = event.to_core_payload()
        assert p["event_type"] == "WorkflowStarted"
        assert p["workflow_id"] == "wf-1"
        assert p["run_id"] == "run-1"
        assert p["workflow_type"] == "github"
        assert "activity_id" not in p
        assert "activity_type" not in p

    def test_workflow_completed_payload_shape(self) -> None:
        event = GovernanceEvent(
            stage="session.closing",
            event_type="workflow.completed",
            toolkit="github",
            output={"status": "completed"},
            workflow_id="wf-1",
            trace_id="run-1",
            event_id="event-1",
        )
        p = event.to_core_payload()
        assert p["event_type"] == "WorkflowCompleted"
        assert p["workflow_id"] == "wf-1"
        assert "activity_id" not in p
        assert "activity_type" not in p

    def test_workflow_failed_payload_shape(self) -> None:
        event = GovernanceEvent(
            stage="workflow.failed",
            event_type="workflow.failed",
            workflow_id="wf-1",
            trace_id="run-1",
            event_id="event-1",
            metadata={"error": {"type": "block", "message": "denied"}},
        )
        p = event.to_core_payload()
        assert p["event_type"] == "WorkflowFailed"
        assert p["workflow_id"] == "wf-1"
        assert "activity_id" not in p
        assert "activity_type" not in p

    def test_trigger_received_payload_preserves_activity_fields(self) -> None:
        """GAP #3: trigger.received (legacy) should keep activity fields, unlike signal.received."""
        event = GovernanceEvent(
            stage="trigger.received",
            event_type="trigger.received",
            user_id="user",
            input={"event": "push"},
            event_id="event-1",
            trace_id="trace-1",
        )
        p = event.to_core_payload()
        assert p["event_type"] == "SignalReceived"
        assert p["activity_id"] == "event-1"
        assert p["activity_type"] == "trigger.received"
        assert p["status"] == "started"
        assert "signal_name" not in p  # only signal.received gets signal fields

    def test_none_fields_stripped(self) -> None:
        event = GovernanceEvent(
            stage="tool.before_execute",
            event_type="tools.execute",
            event_id="event-1",
            trace_id="trace-1",
        )
        p = event.to_core_payload()
        for key in ("session_id", "workspace_id", "toolkit", "tool_slug",
                    "intent", "risk", "parent_event_id", "cost",
                    "activity_output", "duration_ms"):
            assert key not in p, f"{key} should have been stripped (None)"


# ──────────────────────────────────────────────────────────────────────────────
# 15. API Key / URL Validation (GAP #6)
# ──────────────────────────────────────────────────────────────────────────────

class TestAPIKeyValidation:
    """Verify OpenBox key shape and URL validation."""

    def test_invalid_api_key_rejected(self) -> None:
        from openbox_composio.exceptions import OpenBoxComposioConfigError
        with pytest.raises(OpenBoxComposioConfigError):
            OpenBoxComposio(api_key="not-a-key", load_env=False)

    def test_insecure_url_rejected(self) -> None:
        from openbox_composio.exceptions import OpenBoxComposioConfigError
        with pytest.raises(OpenBoxComposioConfigError):
            OpenBoxComposio(openbox_url="http://example.com", load_env=False)

    def test_api_key_alias_works(self) -> None:
        sdk = OpenBoxComposio(api_key="obx_test_openbox_key", load_env=False)
        assert sdk.config.openbox_api_key == "obx_test_openbox_key"


# ──────────────────────────────────────────────────────────────────────────────
# 16. DID Identity Forwarding (GAP #7)
# ──────────────────────────────────────────────────────────────────────────────

class TestDIDIdentity:
    """Verify DID identity is forwarded to the OpenBox client."""

    def test_did_forwarded_to_client(self) -> None:
        sdk = OpenBoxComposio(
            api_key="obx_test_key",
            agent_did="did:aip:9846ffa5-acf6-5b7a-91d7-2915d2a508fe",
            agent_private_key="UtBn2vGCcKapLXiRfuzSD1IVdNjAngZiQ24WhTRvSeg=",
            load_env=False,
        )
        identity = sdk.governance._client._agent_identity
        assert identity.did == "did:aip:9846ffa5-acf6-5b7a-91d7-2915d2a508fe"


# ──────────────────────────────────────────────────────────────────────────────
# 17. Async Support (GAP #5)
# ──────────────────────────────────────────────────────────────────────────────

class TestAsyncSupport:
    """Verify async evaluate/enforce methods."""

    @pytest.mark.asyncio
    async def test_evaluate_async_records_event(self) -> None:
        sdk = _make_sdk()
        result = await sdk.governance.evaluate_async(
            GovernanceEvent(stage="tool.before_execute", event_type="tools.execute")
        )
        assert result.decision == GovernanceDecision.ALLOW
        assert result.fallback_used is True
        assert sdk.governance.events[-1].stage == "tool.before_execute"

    @pytest.mark.asyncio
    async def test_resolve_awaitable_async(self) -> None:
        from openbox_composio.governance import _resolve_maybe_awaitable_async

        async def response() -> dict[str, str]:
            return {"verdict": "allow"}

        assert await _resolve_maybe_awaitable_async(response()) == {"verdict": "allow"}


# ──────────────────────────────────────────────────────────────────────────────
# 18. Public Exports (GAP #13)
# ──────────────────────────────────────────────────────────────────────────────

class TestPublicExports:
    """Verify public API surface."""

    def test_public_exports_baseline(self) -> None:
        import openbox_composio
        assert set(openbox_composio.__all__) == {
            "OpenBoxComposio",
            "create_governed_langgraph_session",
            "get_governed_langgraph_tools",
        }

    def test_langgraph_helper_returns_governed_tools(self) -> None:
        from openbox_composio import get_governed_langgraph_tools
        sdk = _make_sdk()
        tools = get_governed_langgraph_tools(sdk, user_id="user", toolkits=["github"])
        assert tools == ["tool"]


# ──────────────────────────────────────────────────────────────────────────────
# 19. Enforce Behavior (PRD §Policy Enforcement)
# ──────────────────────────────────────────────────────────────────────────────

class TestEnforceBehavior:
    """Verify enforce() behavior for each decision."""

    def test_block_raises_governance_blocked_error(self) -> None:
        sdk = _make_sdk()
        with pytest.raises(GovernanceBlockedError):
            sdk.governance.enforce(
                GovernanceResult(decision=GovernanceDecision.BLOCK, reason="denied")
            )

    def test_constrain_warns_but_does_not_raise(self) -> None:
        sdk = _make_sdk()
        with pytest.warns(UserWarning):
            sdk.governance.enforce(
                GovernanceResult(
                    decision=GovernanceDecision.CONSTRAIN,
                    reason="continue with constraint",
                )
            )

    def test_allow_does_not_raise(self) -> None:
        sdk = _make_sdk()
        sdk.governance.enforce(
            GovernanceResult(decision=GovernanceDecision.ALLOW, reason="ok")
        )

    def test_require_approval_raises_approval_error(self) -> None:
        from openbox_composio.exceptions import GovernanceApprovalRequiredError
        sdk = _make_sdk()
        with pytest.raises(GovernanceApprovalRequiredError):
            sdk.governance.enforce(
                GovernanceResult(
                    decision=GovernanceDecision.REQUIRE_APPROVAL,
                    reason="needs approval",
                    approval_id="approval-1",
                )
            )

    def test_halt_raises_halt_error(self) -> None:
        from openbox_composio.exceptions import GovernanceHaltError
        sdk = _make_sdk()
        with pytest.raises(GovernanceHaltError):
            sdk.governance.enforce(
                GovernanceResult(decision=GovernanceDecision.HALT, reason="stop")
            )
