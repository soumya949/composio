# Governance Event Model

Every governed operation emits a JSON-serializable event envelope.

```text
event_id
event_type
stage
session_id
user_id
workspace_id
toolkit
tool_slug
intent
risk
input
output
trace_id
parent_event_id
metadata
```

Implemented stages:

- `session.creating`
- `session.created`
- `tools.discovering`
- `tools.discovered`
- `tool.before_execute`
- `tool.after_execute`
- `auth.before_use`
- `auth.after_use`
- `sandbox.before_execute`
- `sandbox.after_execute`
- `trigger.before_create`
- `trigger.after_create`
- `trigger.received`
- `mcp.before_tool_call`
- `mcp.after_tool_call`
- `output.before_return`

For OpenBox Core compatibility, SDK payloads also include:

- `event_type`: mapped Core lifecycle label such as `WorkflowStarted`, `ActivityStarted`, `ActivityCompleted`, or `SignalReceived`
- `composio_event_type`: original Composio SDK event name
- `composio_stage`: original Composio stage
- `workflow_id`, `run_id`, `activity_id`, and `activity_type` fields derived from the local event identifiers
- optional `multi_agent_session_id`, `task_queue`, and `tool_type` fields from SDK config

Event emission can be disabled by stage with `skip_stages` or by family with:

- `send_session_events`
- `send_tool_events`
- `send_auth_events`
- `send_sandbox_events`
- `send_trigger_events`
- `send_mcp_events`
- `send_output_events`
