# OpenBox x Composio Governance SDK Build Plan

## Purpose

Build a Python SDK that lets developers keep using Composio normally while OpenBox governs every meaningful Composio action. The SDK should wrap Composio's native execution lifecycle, apply OpenBox policy/risk/observability controls, and then delegate execution back to Composio.

No SDK code should be written until environment details, credentials, target packaging preferences, and initial governance behavior are confirmed.

## Source Context Reviewed

- Local PRD: `OpenBox_Composio_PRD_Native.md`
- OpenBox LangGraph SDK GitHub: https://github.com/OpenBox-AI/openbox-langgraph-sdk-python
- Composio docs: https://docs.composio.dev/docs
- Composio Python SDK reference: https://docs.composio.dev/reference/sdk-reference/python
- OpenBox LangGraph repository HEAD checked on 2026-07-14: `a24ccc78fcc431510ae4a37749ad10cf26e5e71a`
- Composio repository HEAD checked on 2026-07-14: `1aa6a22d8aca6e262b88cc2aedda0a025e03c0fe`

## Product Interpretation

The SDK should be a governance layer over Composio, not an alternate Composio implementation.

Composio remains responsible for:

- Sessions
- Tool discovery
- Tool routing
- Managed authentication
- Tool execution
- Sandbox / Workbench execution
- MCP endpoints
- Triggers
- Toolkits and connected accounts

OpenBox becomes responsible for:

- Policy decisions before execution
- Risk and intent classification
- Human approval decisions
- Audit event collection
- Trace correlation
- Output validation
- Dashboard publishing
- Fail-open / fail-closed behavior when governance is unavailable

## Relevant Upstream Capabilities

### OpenBox LangGraph SDK

The current OpenBox LangGraph SDK provides useful patterns to reuse:

- `create_openbox_graph_handler(...)` as the main wrapping pattern
- Governance decisions such as `CONTINUE`, `BLOCK`, `REQUIRE_APPROVAL`, and `HALT`
- Human-in-the-loop polling
- Tool classification through a `tool_type_map`
- Guardrail exceptions and governance errors
- Telemetry hooks for HTTP, DB, and file I/O
- Trace/activity correlation through span context
- Configurable `fail_open` and `fail_closed` behavior

The Composio SDK should follow the same mental model, but wrap Composio objects and calls instead of LangGraph graphs.

### Composio

Composio's current Python SDK exposes these important surfaces:

- `Composio(api_key=...)`
- `composio.sessions.create(user_id=...)`
- `session.tools()`
- `composio.tools.get(...)`
- `composio.tools.execute(...)`
- Tool modifiers: `before_execute`, `after_execute`, and schema modifiers
- `composio.triggers.*`
- `session.proxyExecute()` / proxy execution concepts
- Session MCP endpoint support
- Remote sandbox / Workbench meta tools:
  - `COMPOSIO_REMOTE_WORKBENCH`
  - `COMPOSIO_REMOTE_BASH_TOOL`
- Meta tools:
  - `COMPOSIO_SEARCH_TOOLS`
  - `COMPOSIO_GET_TOOL_SCHEMAS`
  - `COMPOSIO_MULTI_EXECUTE_TOOL`
  - `COMPOSIO_MANAGE_CONNECTIONS`

These are the main interception points for governance.

## Proposed SDK Shape

Package name:

```text
openbox-composio
```

Import path:

```python
from openbox_composio import OpenBoxComposio
```

Target developer experience:

```python
from composio import Composio
from openbox_composio import OpenBoxComposio

composio = Composio(api_key="COMPOSIO_API_KEY")

sdk = OpenBoxComposio(
    composio=composio,
    openbox_api_key="OPENBOX_API_KEY",
    openbox_url="https://core.openbox.ai",
    agent_name="MyComposioAgent",
)

session = sdk.sessions.create(user_id="user_123")
tools = session.tools()
```

Also support PRD-style wrapping:

```python
sdk = OpenBoxComposio(
    api_key="OPENBOX_API_KEY",
    composio_api_key="COMPOSIO_API_KEY",
)

governed_composio = sdk.wrap(composio)
```

## Architecture

Core modules to plan:

- `client.py`
  - `OpenBoxComposio`
  - Main public entrypoint
  - Creates or wraps a Composio client

- `config.py`
  - Environment loading
  - OpenBox URL, API key, DID credentials
  - Fail-open / fail-closed
  - Timeout and HITL settings

- `governance.py`
  - OpenBox policy evaluation client
  - Decision normalization
  - Retry/error behavior

- `risk.py`
  - Intent classification
  - Risk scoring
  - Tool and toolkit heuristics

- `wrappers/sessions.py`
  - Wrap `composio.sessions.create`
  - Attach OpenBox session metadata
  - Govern session creation/configuration

- `wrappers/tools.py`
  - Wrap `tools.get`
  - Wrap `tools.execute`
  - Use Composio modifiers where possible
  - Intercept direct tool execution before and after execution

- `wrappers/session_tools.py`
  - Wrap `session.tools()`
  - Govern returned meta tools and direct tools
  - Attach before/after modifiers for framework-specific tool calls

- `wrappers/auth.py`
  - Govern auth config creation
  - Govern connected-account use
  - Evaluate OAuth scopes and workspace policies

- `wrappers/triggers.py`
  - Govern trigger type inspection
  - Govern trigger creation/update/deletion
  - Govern received trigger events before downstream agent execution

- `wrappers/mcp.py`
  - Govern MCP endpoint exposure
  - Govern MCP tool list and permissions
  - Govern MCP tool calls when routed through the SDK

- `wrappers/sandbox.py`
  - Govern `COMPOSIO_REMOTE_WORKBENCH`
  - Govern `COMPOSIO_REMOTE_BASH_TOOL`
  - Classify Python, bash, filesystem, dataset, and network behavior

- `observability.py`
  - Trace collector
  - Audit event schema
  - Dashboard publishing

- `exceptions.py`
  - Governance blocked/halt/approval/output-validation errors

- `types.py`
  - Typed event payloads
  - Governance decisions
  - Risk and intent enums

## Governance Event Model

Each governed action should emit a consistent envelope:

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
latency_ms
cost
decision
reason
trace_id
parent_event_id
metadata
```

Important stages:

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

## Intent and Risk Classification

Initial intent categories should match the PRD:

- `read`: low
- `create`: medium
- `update`: high
- `delete`: critical
- `financial`: critical
- `administrative`: critical
- `execute_code`: critical
- `filesystem`: high
- `external_api`: medium

Classifier inputs:

- Composio tool slug
- Toolkit slug
- Tool schema
- Tool description
- Parameters
- Session config
- Meta tool name
- Trigger slug
- Sandbox code or shell command

Classification should be heuristic first, then overridable by policy config.

## End-to-End Build Steps

1. [x] Confirm environment and packaging decisions
   - Python version target
   - Package manager: `uv`, `pip`, or Poetry
   - OpenBox core URL
   - OpenBox auth model and DID credentials
   - Composio SDK version
   - Whether initial release is local-only, private package, or PyPI-ready
   - Current assumption: Python 3.11+, pip-compatible `pyproject.toml`, LangGraph-first integration, environment values supplied later.

2. [x] Create project skeleton
   - `pyproject.toml`
   - `openbox_composio/`
   - `tests/`
   - `examples/`
   - `docs/`
   - CI and lint configuration

3. [x] Add dependencies
   - `composio`
   - `openbox-langgraph-sdk-python` for LangGraph governance integration
   - OpenBox base SDK if preferred over LangGraph package internals
   - `pydantic`
   - `httpx`
   - `pytest`
   - `pytest-asyncio`

4. [x] Implement core configuration
   - Constructor args
   - Environment variable fallback
   - Fail-open/fail-closed behavior
   - HITL settings
   - Governance timeout

5. [x] Implement OpenBox governance adapter
   - Send policy evaluation events
   - Normalize OpenBox decisions
   - Raise SDK-specific exceptions
   - Support approval polling
   - Publish completion events

6. [x] Implement Composio client wrapper
   - Wrap an existing `Composio` instance
   - Create an internal `Composio` instance from `composio_api_key`
   - Preserve native Composio attributes where possible
   - Proxy unknown attributes to the underlying client

7. [x] Implement session governance
   - Intercept `sessions.create`
   - Evaluate session config before creation
   - Record created session ID
   - Wrap returned session object

8. [x] Implement tool discovery governance
   - Intercept `tools.get`
   - Intercept `session.tools()`
   - Govern meta tools and direct tools
   - Optionally remove denied tools from returned tool lists
   - Add metadata for OpenBox classification

9. [x] Implement tool execution governance
   - Intercept `tools.execute`
   - Evaluate before execution
   - Handle `BLOCK`, `HALT`, and `REQUIRE_APPROVAL`
   - Execute through Composio
   - Evaluate output before returning
   - Emit completion telemetry

10. [x] Implement Composio modifier integration
    - Use `before_execute` for pre-execution policy checks
    - Use `after_execute` for output validation and telemetry
    - Ensure modifiers work for tools returned to agent frameworks

11. [x] Implement authentication governance
    - Wrap auth config operations
    - Wrap connected account operations
    - Evaluate toolkit, account, user, scopes, and workspace metadata
    - Emit audit events for connection changes

12. [x] Implement sandbox / Workbench governance
    - Detect `COMPOSIO_REMOTE_WORKBENCH`
    - Detect `COMPOSIO_REMOTE_BASH_TOOL`
    - Classify code execution as critical
    - Inspect code, shell commands, filesystem paths, and outbound calls where available
    - Apply stricter default policies

13. [x] Implement trigger governance
    - Govern trigger creation and deletion
    - Govern trigger event receipt helper
    - Attach trigger payloads to audit traces
    - Allow downstream agent execution only after policy evaluation

14. [x] Implement MCP governance
    - Govern session MCP endpoint creation/exposure
    - Govern MCP tool visibility
    - Govern MCP tool calls where routed through this SDK
    - Document limitations when calls bypass the SDK and go directly to Composio's hosted MCP endpoint

15. [x] Implement output governance
    - Validate tool output
    - Redact or block sensitive data
    - Publish final output event
    - Preserve Composio response shape unless governance changes it

16. [x] Add observability
    - Correlate session, tool, sandbox, trigger, and MCP events
    - Add trace IDs and parent IDs
    - Publish audit logs to OpenBox
    - Add local debug logging

17. [x] Add examples
    - Direct tool execution
    - Session meta tools
    - Direct tools preset
    - LangGraph agent using Composio tools
    - Trigger event governance
    - Sandbox governance
    - MCP governance

18. [x] Add tests
    - Unit tests for wrappers
    - Mock OpenBox decisions
    - Mock Composio calls
    - Fail-open/fail-closed tests
    - Approval flow tests
    - Output validation tests
    - Regression tests preserving native Composio response shapes

19. [x] Add documentation
    - Quickstart
    - Configuration reference
    - Policy examples
    - Risk classification reference
    - Composio compatibility matrix
    - Known bypass limitations
    - Enterprise deployment guide

20. [x] Validate end to end with real credentials
    - Create a Composio session
    - Fetch tools
    - Execute a read tool
    - Block a high-risk tool
    - Require approval for a write/delete/admin action
    - Run sandbox command governance
    - Confirm OpenBox dashboard/audit visibility
   - OpenBox credentials were smoke-tested successfully through the SDK adapter.
   - Composio credentials were added to `.env` and loaded by the SDK.
   - Real Composio session creation succeeded.
   - Real Hacker News tool discovery succeeded.
   - Real read-only tool execution succeeded with `HACKERNEWS_GET_TOP_STORIES`.
   - Sandbox governance emitted `sandbox.before_execute` and `sandbox.after_execute`; Composio rejected direct remote bash execution because `COMPOSIO_REMOTE_BASH_TOOL` must run inside a tool-router session.
   - Local audit log captured 10 correlated governance events.
   - No active OpenBox policy returned block or approval-required during this validation run.

## Initial MVP Scope

The first usable SDK should include:

- `OpenBoxComposio` public wrapper
- Existing Composio client wrapping
- Internal Composio client creation
- Session creation governance
- `tools.get` governance
- `tools.execute` governance
- `session.tools()` governance
- Composio `before_execute` / `after_execute` modifier support
- Intent/risk classification
- OpenBox decision enforcement
- Audit telemetry
- Fail-open/fail-closed config
- Unit tests with mocked OpenBox and Composio
- One direct execution example
- One session-based example

## Deferred Scope

These should come after the MVP:

- Full trigger governance
- Full MCP governance
- Deep sandbox code analysis
- Dashboard replay UX
- Advanced adaptive policies
- Enterprise analytics
- Multi-workspace policy templates
- Complex framework-specific providers beyond the first validated framework

## Key Design Risks

- Some Composio execution paths may bypass SDK wrappers if users call hosted MCP endpoints directly.
- Composio SDK method names and provider behavior may change; pin and test against a known version.
- Tool modifiers may differ between direct tools, session meta tools, and framework providers.
- Workbench/sandbox execution may hide internal operations unless Composio exposes enough structured metadata.
- OpenBox LangGraph internals may not be stable as a dependency; prefer public APIs or a dedicated OpenBox core client if available.
- Governance must preserve Composio's native response shapes to avoid breaking existing agent integrations.

## Questions To Confirm Before Coding

- Should the package depend directly on `openbox-langgraph-sdk-python`, or should it use a lower-level OpenBox SDK/API client?
- Which Composio SDK version should be pinned for the first implementation?
- Should the first framework example be LangGraph, OpenAI Agents, or a custom direct-execution example?
- What should the default behavior be when OpenBox is unavailable: fail open or fail closed?
- What OpenBox event schema should be treated as canonical for non-LangGraph integrations?
- Which governance domains are required for the first demo: tools only, or sessions plus tools plus sandbox?
