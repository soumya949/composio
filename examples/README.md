# Examples

- `direct_tool_execution.py`: govern `sdk.tools.execute(...)`
- `session_tools.py`: govern `sdk.sessions.create(...)` and `session.tools(...)`
- `langgraph_agent.py`: pass governed Composio tools into a LangGraph agent
- `trigger_governance.py`: govern trigger creation and received trigger payloads
- `sandbox_governance.py`: govern remote bash/workbench-style execution
- `mcp_governance.py`: govern Composio MCP operations

Provide credentials through environment variables before running examples:

```text
OPENBOX_API_KEY
OPENBOX_AGENT_DID
OPENBOX_AGENT_PRIVATE_KEY
COMPOSIO_API_KEY
OPENAI_API_KEY
```
