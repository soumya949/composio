# Composio Compatibility Matrix

Validated locally:

- `composio==0.17.1`
- `openbox-langgraph-sdk-python==1.0.0`
- `langgraph==1.1.6`

Validated real paths:

- Composio client construction from `COMPOSIO_API_KEY`
- Session creation
- Hacker News tool discovery
- Read-only `HACKERNEWS_GET_TOP_STORIES` execution
- Sandbox governance attempt for `COMPOSIO_REMOTE_BASH_TOOL`

Known behavior:

- Manual direct execution may require a toolkit version. For safe validation, `dangerously_skip_version_check=True` was used only on read-only Hacker News execution.
- `COMPOSIO_REMOTE_BASH_TOOL` must run inside a tool-router session; direct execution is governed but rejected by Composio.
