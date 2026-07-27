# OpenBox Composio SDK

Govern every AI action — not just every API call.

OpenBox Composio SDK wraps the [Composio](https://composio.dev) platform with
governance, policy enforcement, observability, and auditability powered by
[OpenBox](https://openbox.ai). It preserves the native Composio developer
experience while adding enterprise-grade control over sessions, tool execution,
authentication, triggers, MCP, sandbox, and output validation.

## Installation

### From GitHub (recommended for now)

```bash
pip install git+https://github.com/soumya949/composio.git
```

### From source (for development)

```bash
git clone https://github.com/soumya949/composio.git
cd composio
pip install -e .
```

### With LangGraph support

The core SDK has no hard dependency on LangGraph. Install the `langgraph` extra
only if you need the LangGraph convenience helpers:

```bash
pip install "openbox-composio[langgraph]"
# or from GitHub:
pip install "git+https://github.com/soumya949/composio.git#egg=openbox-composio[langgraph]"
```

### With example / frontend support

```bash
pip install "openbox-composio[examples]"
```

## Prerequisites

- Python 3.11+
- An OpenBox API key (get one at [app.openbox.ai](https://app.openbox.ai))
- A Composio API key (get one at [app.composio.dev](https://app.composio.dev))

## Quickstart

### 1. Set up environment variables

Create a `.env` file in your project root:

```text
OPENBOX_API_KEY=obx_your_openbox_key
COMPOSIO_API_KEY=your_composio_key
OPENBOX_URL=https://app.openbox.ai
OPENBOX_AGENT_NAME=my-agent
```

Or pass keys directly in code (see below).

### 2. Govern a Composio client

```python
from composio import Composio
from openbox_composio import OpenBoxComposio

composio = Composio(api_key="COMPOSIO_API_KEY")

sdk = OpenBoxComposio(
    composio=composio,
    api_key="OPENBOX_API_KEY",
    agent_name="my-agent",
)

# Create a governed session
session = sdk.sessions.create(user_id="user_123", toolkits=["github"])

# Execute a tool — governance is applied automatically
result = sdk.tools.execute("GITHUB_GET_REPO", {"repo": "openbox"}, user_id="user_123")

# View the audit log
audit = sdk.audit_log()
```

### 3. Use with LangGraph

```python
from composio import Composio
from openbox_composio import OpenBoxComposio, get_governed_langgraph_tools

composio = Composio(api_key="COMPOSIO_API_KEY")

sdk = OpenBoxComposio(
    composio=composio,
    api_key="OPENBOX_API_KEY",
    agent_name="my-agent",
)

tools = get_governed_langgraph_tools(
    sdk,
    user_id="user_123",
    toolkits=["github"],
)
# Pass `tools` to your LangGraph agent
```

## How It Works

The SDK wraps every Composio surface with a governance layer:

```
User Request
    |
    +-- Session Creation (governed)
    +-- Tool Discovery (governed)
    +-- Tool Execution (governed)
    |     +-- SignalReceived (user intent)
    |     +-- ActivityStarted (tool call begins)
    |     +-- ActivityCompleted (tool call finishes)
    |     +-- WorkflowCompleted (lifecycle sealed)
    +-- Auth Operations (governed)
    +-- Trigger Operations (governed)
    +-- MCP Operations (governed)
    +-- Sandbox/Workbench (governed)
    +-- Output Validation (governed)
```

Each governed call flows through:

1. **Pre-evaluation** — OpenBox policy engine evaluates intent, risk, and input
2. **Enforcement** — ALLOW, BLOCK, CONSTRAIN, REQUIRE_APPROVAL, or HALT
3. **Execution** — Composio executes the call (if allowed)
4. **Post-evaluation** — Output is validated by guardrails
5. **Telemetry** — Full audit log with OpenTelemetry spans

## Governed Surfaces

| Surface | Method | Governance |
|---|---|---|
| Sessions | `sdk.sessions.create(...)` | Session lifecycle |
| Session Tools | `session.tools(...)` | Tool discovery + modifiers |
| Direct Tools | `sdk.tools.get(...)` / `sdk.tools.execute(...)` | Tool routing + execution |
| Auth | `sdk.auth_configs.*` / `sdk.connected_accounts.*` | Auth policy |
| Triggers | `sdk.triggers.*` / `sdk.triggers.govern_event(...)` | Event governance |
| MCP | `sdk.mcp.*` | MCP connection governance |
| Sandbox | `sdk.tools.execute("COMPOSIO_REMOTE_BASH_TOOL", ...)` | Code execution governance |
| Output | Automatic on every tool return | Output validation + redaction |
| Audit | `sdk.audit_log()` | Full event log |

## Configuration

All options can be passed to `OpenBoxComposio(...)` or set via environment variables:

| Option | Env Var | Default | Description |
|---|---|---|---|
| `api_key` | `OPENBOX_API_KEY` | — | OpenBox API key (required) |
| `composio_api_key` | `COMPOSIO_API_KEY` | — | Composio API key |
| `openbox_url` | `OPENBOX_URL` | `https://app.openbox.ai` | OpenBox server URL |
| `agent_name` | `OPENBOX_AGENT_NAME` | `composio-agent` | Agent identifier |
| `workspace_id` | `OPENBOX_WORKSPACE_ID` | — | Workspace scope |
| `fail_open` | `OPENBOX_COMPOSIO_FAIL_OPEN` | `true` | Allow on eval error |
| `governance_timeout` | `OPENBOX_GOVERNANCE_TIMEOUT` | `30` | Eval timeout (seconds) |
| `agent_did` | `OPENBOX_AGENT_DID` | — | DID identity for signing |
| `agent_private_key` | `OPENBOX_AGENT_PRIVATE_KEY` | — | Private key for signing |
| `hitl_enabled` | `OPENBOX_COMPOSIO_HITL_ENABLED` | `false` | Human-in-the-loop |
| `hitl_poll_interval_ms` | `OPENBOX_COMPOSIO_HITL_POLL_INTERVAL_MS` | `5000` | Approval poll interval |
| `skip_stages` | `OPENBOX_COMPOSIO_SKIP_STAGES` | — | Stages to skip |
| `deduplicate_events` | `OPENBOX_COMPOSIO_DEDUPLICATE_EVENTS` | `true` | Dedup events |
| `send_tool_events` | — | `true` | Toggle tool event family |
| `send_auth_events` | — | `true` | Toggle auth event family |
| `send_sandbox_events` | — | `true` | Toggle sandbox event family |
| `send_trigger_events` | — | `true` | Toggle trigger event family |
| `send_mcp_events` | — | `true` | Toggle MCP event family |
| `send_output_events` | — | `true` | Toggle output event family |

## Governance Decisions

| Decision | Behavior |
|---|---|
| `ALLOW` | Call proceeds normally |
| `CONSTRAIN` | Call proceeds with a warning; metadata may include routing hints |
| `REQUIRE_APPROVAL` | Pauses execution, polls OpenBox for human approval |
| `BLOCK` | Call rejected; `GovernanceBlockedError` raised |
| `HALT` | Call rejected; session aborted; `GovernanceHaltError` raised |

## Lifecycle Events

The SDK emits OpenBox Core-compatible lifecycle events for each tool call:

1. **WorkflowStarted** — Tool call workflow begins
2. **SignalReceived** — User intent captured
3. **ActivityStarted** — Tool execution starts (with OTel spans)
4. **ActivityCompleted** — Tool execution finishes (with OTel spans)
5. **WorkflowCompleted** — Tool call workflow sealed

On block/halt, the SDK emits **WorkflowFailed** + **WorkflowCompleted** to ensure
the dashboard shows a complete lifecycle.

## Examples

See the `examples/` directory for complete working examples:

- `direct_tool_execution.py` — Govern direct tool calls
- `langgraph_agent.py` — Build a governed LangGraph agent
- `session_tools.py` — Govern session-based tool discovery
- `sandbox_governance.py` — Govern bash/code execution
- `trigger_governance.py` — Govern event-driven triggers
- `mcp_governance.py` — Govern MCP connections

## Testing

```bash
pip install -e ".[dev]"
pytest
```

All 136 tests pass.

## License

MIT — see [LICENSE](LICENSE).

## Links

- [GitHub Repository](https://github.com/soumya949/composio)
- [Issue Tracker](https://github.com/soumya949/composio/issues)
- [Composio Documentation](https://docs.composio.dev)
- [OpenBox Documentation](https://docs.openbox.ai)
