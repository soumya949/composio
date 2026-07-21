# OpenBox Composio SDK

LangGraph-first Python SDK for governing Composio-powered agents with OpenBox.

The SDK wraps Composio sessions, tool discovery, tool execution, sandbox/workbench calls, triggers, MCP operations, and output validation while preserving the native Composio developer experience.

See `BUILD_PLAN_OPENBOX_COMPOSIO_SDK.md` for the active implementation plan.

## Quickstart

```python
from composio import Composio
from openbox_composio import OpenBoxComposio, get_governed_langgraph_tools

composio = Composio(api_key="COMPOSIO_API_KEY")

sdk = OpenBoxComposio(
    composio=composio,
    api_key="OPENBOX_API_KEY",
    agent_did="OPENBOX_AGENT_DID",
    agent_private_key="OPENBOX_AGENT_PRIVATE_KEY",
    agent_name="my-agent",
)

session = sdk.sessions.create(user_id="user_123", toolkits=["github"])
tools = session.tools()

langgraph_tools = get_governed_langgraph_tools(
    sdk,
    user_id="user_123",
    toolkits=["github"],
)
```

Environment variables are also supported:

```text
OPENBOX_API_KEY
OPENBOX_AGENT_DID
OPENBOX_AGENT_PRIVATE_KEY
OPENBOX_URL
OPENBOX_AGENT_NAME
OPENBOX_WORKSPACE_ID
COMPOSIO_API_KEY
OPENAI_API_KEY
```

The SDK automatically loads a local `.env` file when `python-dotenv` is installed.

## Governed Surfaces

- `sdk.sessions.create(...)`
- `session.tools(...)`
- `sdk.tools.get(...)`
- `sdk.tools.execute(...)`
- `sdk.auth_configs.*`
- `sdk.connected_accounts.*`
- `sdk.triggers.*`
- `sdk.triggers.govern_event(...)`
- `sdk.mcp.*`
- `sdk.audit_log()`

Calls are classified by intent and risk, evaluated by OpenBox, delegated to Composio when allowed, then output-checked before returning.
