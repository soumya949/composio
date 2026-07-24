"""FastAPI backend that serves the OpenBox / Composio control-plane frontend and API."""

from __future__ import annotations

import logging
import os
import sys
import traceback
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

# Ensure the repository root is importable when running from the backend folder.
ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from frontend.backend.runner import WorkflowRunner, ConnectionPendingError
from openbox_composio.exceptions import (
    GovernanceBlockedError,
    GovernanceHaltError,
    GovernanceApprovalRequiredError,
    GuardrailsValidationError,
)

APP_DIR = Path(__file__).resolve().parent
FRONTEND_DIR = APP_DIR.parent

app = FastAPI(title="OpenBox Composio Control Plane")
runner = WorkflowRunner()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class SessionRequest(BaseModel):
    user_id: str
    toolkit: str = "github"


class RunRequest(BaseModel):
    session_id: str
    prompt: str


class ToolExecuteRequest(BaseModel):
    session_id: str
    tool_slug: str
    arguments: dict[str, Any] = {}


@app.get("/api/config")
def get_config() -> dict[str, Any]:
    """Return the available toolkits and environment hints."""
    return {
        "toolkits": [
            {"slug": "github", "label": "GitHub"},
            {"slug": "gmail", "label": "Gmail"},
            {"slug": "slack", "label": "Slack"},
            {"slug": "notion", "label": "Notion"},
            {"slug": "googlesheets", "label": "Google Sheets"},
            {"slug": "jira", "label": "Jira"},
        ],
        "openbox_url": os.getenv("OPENBOX_URL", "https://app.openbox.ai"),
        "composio_url": "https://app.composio.dev",
    }


@app.get("/api/sessions")
def list_sessions() -> dict[str, Any]:
    """List sessions created by this runner."""
    return {"sessions": runner.list_sessions()}


@app.post("/api/sessions")
def create_session(payload: SessionRequest) -> dict[str, Any]:
    """Create a governed Composio session."""
    try:
        return runner.create_session(payload.user_id, payload.toolkit)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/sessions/{session_id}/connection")
def check_connection(session_id: str) -> dict[str, Any]:
    """Check whether the session's toolkit has an active connection."""
    try:
        return runner.check_connection(session_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/sessions/{session_id}")
def end_session(session_id: str) -> dict[str, Any]:
    """Explicitly end a governed session — sends WorkflowCompleted to OpenBox."""
    try:
        return runner.end_session(session_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/tools/execute")
def execute_tool(payload: ToolExecuteRequest) -> dict[str, Any]:
    """Execute one explicitly selected governed Composio tool."""
    before_count = len(runner.sdk.audit_log())
    try:
        return runner.execute_tool(payload.session_id, payload.tool_slug, payload.arguments)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ConnectionPendingError as exc:
        return {
            "connection_pending": True,
            "toolkit": exc.toolkit,
            "redirect_url": exc.redirect_url,
            "message": f"Click the link to connect {exc.toolkit}, then retry.",
        }
    except GovernanceBlockedError as exc:
        audit = runner.sdk.audit_log()[before_count:]
        return JSONResponse({
            "governance_blocked": True,
            "verdict": "BLOCK",
            "tool_slug": payload.tool_slug,
            "reason": str(exc),
            "audit": audit,
            "event_count": len(audit),
        }, status_code=200)
    except GovernanceHaltError as exc:
        audit = runner.sdk.audit_log()[before_count:]
        return JSONResponse({
            "governance_blocked": True,
            "verdict": "HALT",
            "tool_slug": payload.tool_slug,
            "reason": str(exc),
            "audit": audit,
            "event_count": len(audit),
        }, status_code=200)
    except GovernanceApprovalRequiredError as exc:
        audit = runner.sdk.audit_log()[before_count:]
        return JSONResponse({
            "governance_blocked": True,
            "verdict": "REQUIRE_APPROVAL",
            "tool_slug": payload.tool_slug,
            "reason": str(exc),
            "audit": audit,
            "event_count": len(audit),
        }, status_code=200)
    except GuardrailsValidationError as exc:
        audit = runner.sdk.audit_log()[before_count:]
        return JSONResponse({
            "governance_blocked": True,
            "verdict": "GUARDRAILS_FAILED",
            "tool_slug": payload.tool_slug,
            "reason": str(exc),
            "audit": audit,
            "event_count": len(audit),
        }, status_code=200)
    except Exception as exc:
        traceback.print_exc()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/run")
def run_workflow(payload: RunRequest) -> dict[str, Any]:
    """Execute a prompt against the session and return results + audit log."""
    try:
        return runner.run(payload.session_id, payload.prompt)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/run/{session_id}/events")
def get_events(session_id: str) -> dict[str, Any]:
    """Return the most recent governance events for a session."""
    try:
        result = runner.run(session_id, "__audit__")
        return {"audit": result["audit"]}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# Mount static frontend files last so API routes take priority.
if (FRONTEND_DIR / "index.html").exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="static")


@app.exception_handler(404)
async def not_found_handler(request, exc) -> FileResponse:
    """Serve the SPA fallback for unknown routes."""
    index = FRONTEND_DIR / "index.html"
    if index.exists():
        return FileResponse(str(index))
    return JSONResponse({"detail": "Not found"}, status_code=404)
