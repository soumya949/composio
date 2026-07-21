# OpenBox Composio SDK Documentation

## Configuration

Constructor values override environment variables.
The SDK automatically loads a local `.env` file when `python-dotenv` is installed.

```python
from openbox_composio import OpenBoxComposio

sdk = OpenBoxComposio(
    api_key="OPENBOX_API_KEY",
    composio_api_key="COMPOSIO_API_KEY",
    openbox_url="https://core.openbox.ai",
    agent_did="OPENBOX_AGENT_DID",
    agent_private_key="OPENBOX_AGENT_PRIVATE_KEY",
    agent_name="governed-agent",
    workspace_id="workspace-1",
    fail_open=True,
    governance_timeout=30,
    hitl_enabled=False,
    hitl_poll_interval_ms=5000,
    skip_stages={"tools.discovering"},
    tool_type_map={"GITHUB_GET_REPO": "external_api"},
    session_id="session-1",
    multi_agent_session_id="multi-1",
    task_queue="composio",
    deduplicate_events=True,
    send_session_events=True,
    send_tool_events=True,
    send_auth_events=True,
    send_sandbox_events=True,
    send_trigger_events=True,
    send_mcp_events=True,
    send_output_events=True,
)
```

Supported environment variables:

- `OPENBOX_API_KEY`
- `OPENBOX_URL`
- `OPENBOX_AGENT_DID`
- `OPENBOX_AGENT_PRIVATE_KEY`
- `OPENBOX_AGENT_NAME`
- `OPENBOX_WORKSPACE_ID`
- `OPENBOX_COMPOSIO_FAIL_OPEN`
- `OPENBOX_GOVERNANCE_TIMEOUT`
- `OPENBOX_COMPOSIO_HITL_ENABLED`
- `OPENBOX_COMPOSIO_HITL_POLL_INTERVAL_MS`
- `OPENBOX_COMPOSIO_SKIP_STAGES`
- `OPENBOX_SESSION_ID`
- `OPENBOX_MULTI_AGENT_SESSION_ID`
- `OPENBOX_TASK_QUEUE`
- `OPENBOX_COMPOSIO_DEDUPLICATE_EVENTS`
- `OPENBOX_COMPOSIO_SEND_SESSION_EVENTS`
- `OPENBOX_COMPOSIO_SEND_TOOL_EVENTS`
- `OPENBOX_COMPOSIO_SEND_AUTH_EVENTS`
- `OPENBOX_COMPOSIO_SEND_SANDBOX_EVENTS`
- `OPENBOX_COMPOSIO_SEND_TRIGGER_EVENTS`
- `OPENBOX_COMPOSIO_SEND_MCP_EVENTS`
- `OPENBOX_COMPOSIO_SEND_OUTPUT_EVENTS`
- `COMPOSIO_API_KEY`

Set `load_env=False` when embedding the SDK in tests or managed environments that should not read a local `.env` file.

## Policy And Risk

The SDK sends canonical governance events to OpenBox before execution and output events before returning results.
Composio-specific events are mapped to OpenBox Core lifecycle labels while preserving `composio_stage` and `composio_event_type` in the payload.

Guardrails responses are parsed. Failed guardrails raise `GuardrailsValidationError`; successful guardrails with `redacted_input` return the redacted value from output governance.

## LangGraph Helper

```python
from openbox_composio import OpenBoxComposio, get_governed_langgraph_tools

sdk = OpenBoxComposio()
tools = get_governed_langgraph_tools(
    sdk,
    user_id="user_123",
    toolkits=["github"],
)
```

This helper creates a governed Composio session and returns governed tools suitable for a LangGraph agent.

Initial risk mapping:

- Read: low
- Create: medium
- Update: high
- Delete: critical
- Financial: critical
- Administrative: critical
- Execute code: critical
- Filesystem/sandbox: high to critical
- External API: medium

## Compatibility

Validated package versions in this workspace:

- `composio==0.17.1`
- `openbox-langgraph-sdk-python==1.0.0`
- `langgraph==1.1.6`

## Known Limitations

Hosted Composio MCP calls can bypass this SDK if a client connects directly to Composio's hosted MCP endpoint instead of routing through `sdk.mcp` or governed session tooling.

Deep static analysis of Python/bash sandbox code is currently heuristic. It classifies Composio remote bash/workbench tools as critical and sends commands/arguments to OpenBox for policy enforcement.

## Real Credential Validation

Full end-to-end validation requires both OpenBox credentials and a Composio API key. Without Composio credentials, the SDK can validate local wrappers, OpenBox adapter construction, and mock Composio execution paths, but cannot create real Composio sessions or execute real tools.
