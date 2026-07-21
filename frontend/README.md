# OpenBox × Composio Control Plane

A browser-safe visual control plane for governed Composio sessions. The FastAPI backend holds all API keys; the browser never receives them.

## Run

From this directory:

```powershell
python -m uvicorn backend.main:app --host 127.0.0.1 --port 5173
```

Open `http://localhost:5173`.

Required environment variables:

- `COMPOSIO_API_KEY`
- `OPENAI_API_KEY`
- `OPENBOX_API_KEY` (optional, sends governance events to OpenBox)

## What it does

1. Creates a governed Composio session for the chosen user/toolkit.
2. Preloads GitHub tools (`GITHUB_LIST_REPOSITORIES_FOR_THE_AUTHENTICATED_USER`, etc.).
3. Runs a LangGraph `create_react_agent` against the governed tools.
4. Captures the OpenBox governance audit log and returns it to the UI.
5. Shows workflow state, events, spans, payloads, and connection status.

The UI follows the PRD pipeline:

`User Prompt → Session Created → Tool Discovery → Policy Evaluation → Authentication → Tool Execution → Output Validation → Observability`
