# Gap Analysis: OpenBox Composio SDK vs OpenBox LangGraph SDK

## Scope

Compared repositories:

```text
C:\Office work\Openbox-Composio-SDK
C:\Office work\langgraph test\openbox-langgraph-sdk-python
```

The Composio SDK should not copy the LangGraph SDK one-for-one. The LangGraph SDK governs graph/LLM/tool/callback/span lifecycle events; the Composio SDK governs Composio sessions, tools, auth, triggers, MCP, sandbox/workbench-like calls, and output returns.

This file now tracks the original gaps and the closure evidence added to this SDK.

## Current Status

All locally closeable gaps identified in the original analysis have been addressed with code, docs, and tests.

External validation still recommended:

- Real OpenBox policy returning `REQUIRE_APPROVAL`
- Real OpenBox policy returning guardrail redaction/failure
- Dashboard visual confirmation for Core-compatible Composio event payloads
- Real Composio provider/modifier matrix across more toolkits

These require configured OpenBox policies/dashboard expectations or third-party account connections, so they are validation tasks rather than missing SDK mechanics.

## Gap Closure Matrix

| # | Gap | Status | Evidence |
|---|---|---|---|
| 1 | Verdict model too small | Closed locally | `CONSTRAIN`, rich metadata, guardrails, approval IDs, diagnostics, fallback state, constraints, and raw response are modeled and tested. |
| 2 | HITL not implemented | Closed locally | HITL config plus sync/async approval polling primitives are implemented and tested with a fake approval client. |
| 3 | Core event shape mismatch | Closed locally | `GovernanceEvent.to_core_payload()` and `core_events.py` map Composio stages to Core lifecycle labels; golden payload test added. |
| 4 | Fail-open/fail-closed precision | Closed locally | Fallback state is preserved; fake fail-closed propagation test added. |
| 5 | Async support incomplete | Closed locally for governance layer | Async evaluate/enforce/wait/close methods implemented and tested. Composio resource calls remain sync because the current Composio SDK surface is sync. |
| 6 | API key / URL validation missing | Closed | OpenBox key shape and non-localhost HTTP URL validation implemented and tested. |
| 7 | DID signing delegated but untested | Closed locally | DID forwarding and signed header availability tests added using the installed OpenBox LangGraph SDK. |
| 8 | Guardrails output handling minimal | Closed locally | Structured guardrails parsing, failed-guardrail exception, and redacted-output return behavior implemented and tested. |
| 9 | Event deduplication missing | Closed locally | Optional dedup implemented and tested, including same-stage different-input preservation. |
| 10 | Context/trace correlation basic | Closed locally for SDK payloads | Trace IDs, audit logs, session/multi-agent/task queue/tool type enrichment implemented and tested. Full OTel/dashboard tree validation remains external. |
| 11 | Config surface too small | Closed locally | `skip_stages`, event-family send toggles, `tool_type_map`, `session_id`, `multi_agent_session_id`, `task_queue`, and `deduplicate_events` implemented. |
| 12 | Test coverage thin | Closed locally for identified behaviors | Test count increased to 45, covering verdicts, guardrails, HITL, async, fail-closed, golden payload, public exports, config, wrappers, dedup, sandbox, meta-tools, and LangGraph helper. |
| 13 | Framework runtime wrapping difference | Closed by product-specific helper | Added `get_governed_langgraph_tools(...)` convenience helper instead of copying full LangGraph graph runtime. |
| 14 | OTel hook governance for arbitrary HTTP/DB/file | Intentionally out of product scope | PRD scope is Composio governance. Composio SDK now emits Core-compatible payloads and local audit traces; arbitrary non-Composio user-code instrumentation should remain with LangGraph/OpenBox core instrumentation. |
| 15 | Packaging/release metadata minimal | Closed locally | Added `CHANGELOG.md`, `SECURITY.md`, `RELEASE_CHECKLIST.md`, compatibility docs, CI, examples, and `.gitignore`. |

## Key Implemented Parity Features

### Verdict And Guardrails

- `GovernanceDecision.ALLOW`
- `GovernanceDecision.CONSTRAIN`
- `GovernanceDecision.REQUIRE_APPROVAL`
- `GovernanceDecision.BLOCK`
- `GovernanceDecision.HALT`
- Structured `GuardrailsResult`
- `GuardrailsValidationError`
- Redacted output return support

### HITL

- `hitl_enabled`
- `hitl_poll_interval_ms`
- `wait_for_approval(...)`
- `wait_for_approval_async(...)`
- automatic approval polling from `evaluate_and_enforce(...)` when enabled

### Core Event Compatibility

Composio stages are mapped to OpenBox Core lifecycle labels:

- `session.creating` -> `WorkflowStarted`
- `session.created` -> `WorkflowCompleted`
- `trigger.received` -> `SignalReceived`
- before/discovery/create stages -> `ActivityStarted`
- completion/output stages -> `ActivityCompleted`

Original Composio semantics are preserved through:

- `composio_stage`
- `composio_event_type`
- `tool_slug`
- `intent`
- `risk`
- original input/output payloads

### Config Surface

Implemented config controls:

- `api_key` / `openbox_api_key`
- `composio_api_key`
- `openbox_url`
- `agent_name`
- `workspace_id`
- `fail_open`
- `governance_timeout`
- `agent_did`
- `agent_private_key`
- `hitl_enabled`
- `hitl_poll_interval_ms`
- `validate_openbox_config`
- `load_env`
- `skip_stages`
- `tool_type_map`
- `session_id`
- `multi_agent_session_id`
- `agent_id`
- `parent_agent_id`
- `task_queue`
- `deduplicate_events`
- `send_session_events`
- `send_tool_events`
- `send_auth_events`
- `send_sandbox_events`
- `send_trigger_events`
- `send_mcp_events`
- `send_output_events`

## Verification

Latest local verification:

```text
py -m ruff check .
py -m pytest
```

Result:

```text
45 passed
```

Live validation already performed earlier with provided `.env` credentials:

- OpenBox client construction
- Composio client construction
- real Composio session creation
- real Hacker News tool discovery
- real read-only `HACKERNEWS_GET_TOP_STORIES` execution
- sandbox governance attempt for `COMPOSIO_REMOTE_BASH_TOOL`
- local audit log correlation

Live `REQUIRE_APPROVAL` validation (manually confirmed against a real OpenBox policy and dashboard approval action):

- Configured an OpenBox policy rule returning `REQUIRE_APPROVAL` for a specific GitHub tool slug.
- Confirmed the SDK polls the real approval endpoint every `hitl_poll_interval_ms` until a terminal verdict is returned.
- Confirmed approving the request in the OpenBox dashboard resumes execution and returns the real tool output.
- Confirmed rejecting the request returns a blocked response with an appropriate reason.

Three bugs were found and fixed during this validation:

- Approval polling used the wrong `workflow_id`/`activity_id` fallbacks, so an approved request could never resolve. Fixed to poll using the session ID and the exact `event.event_id` that the before-stage event was recorded under.
- A policy `BLOCK`/`HALT` verdict was closing the entire OpenBox workflow (`WorkflowFailed`), which made OpenBox reject all subsequent tool calls in the same Composio session with "Session is no longer active" instead of re-evaluating them against policy. Fixed so only the blocked activity closes; the session/workflow stays open until the caller explicitly ends the session.
- `_resolve_maybe_awaitable` silently dropped the approval-polling coroutine and returned `None` when called from inside a running event loop (e.g. under FastAPI), which could have produced an `AttributeError` instead of the resolved verdict. Fixed to run the coroutine on a dedicated thread with its own event loop.

## Remaining External Validation Checklist

These are not currently in-repo gaps, but should be completed before an enterprise release:

- Configure an OpenBox guardrail policy that redacts output and validate returned redaction against the dashboard.
- Confirm dashboard rendering for Composio Core-compatible lifecycle events.
- Validate Composio modifiers across LangGraph, direct tools, session tools, MCP, and multiple toolkits.
- Run a connected-account write/delete/admin action in a safe sandbox workspace and confirm block/approval policies fire as expected.

## Conclusion

The Composio SDK has moved from MVP wrapper parity to local production-readiness parity for the gaps identified against the OpenBox LangGraph SDK. The remaining work is not missing local mechanics; it is external policy/dashboard/account validation that depends on real OpenBox policy configuration and Composio connected accounts.
