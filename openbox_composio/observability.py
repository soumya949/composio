"""Trace and audit event helpers — mirrors the n8n SDK WorkflowSpanProcessor design."""

from __future__ import annotations

import contextvars
import time
import threading
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

from openbox_composio.types import GovernanceEvent


_active_activity: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar(
    "openbox_composio_active_activity", default=None
)

# Trace-to-activity map for OTel span correlation fallback.
# Mirrors the TS SDK's ActivitySpanCollector._trace_to_activity and the
# LangGraph SDK's WorkflowSpanProcessor._trace_to_activity — when a child
# OTel span's trace_id doesn't match the ContextVar (e.g. asyncio.Task
# spawns a new trace context), this map provides exact trace_id → activity
# resolution so base instrumentation can still correlate detached spans.
_trace_to_activity: dict[int, str] = {}
_activity_contexts: dict[str, dict[str, Any]] = {}
_last_activity_key: str | None = None
_trace_lock = threading.Lock()


class _ActivitySpanProcessor:
    """Collect real OTel spans while a governed Composio activity is active."""

    def __init__(self, collector: "WorkflowSpanProcessor") -> None:
        self._collector = collector

    def on_start(self, span: Any, parent_context: Any = None) -> None:
        return None

    def on_end(self, span: Any) -> None:
        # HTTP instrumentation may populate semantic attributes after OTel
        # creates the span. Serialize both lifecycle stages at completion so
        # both representations contain the same real span metadata.
        self._capture(span, "started")
        self._capture(span, "completed")

    def shutdown(self) -> None:
        return None

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return True

    def _capture(self, span: Any, stage: str) -> None:
        import os as _os
        _dbg = _os.environ.get("OPENBOX_DEBUG") == "1"
        activity = _active_activity.get()
        if not activity:
            # Fallback: resolve via trace_id → activity_id map (mirrors TS SDK
            # runWithCorrelation trace-map fallback for detached OTel spans).
            activity = self._collector._resolve_activity_by_trace(span)
            if activity is None:
                # Single-active fallback: if exactly one activity is registered,
                # assume the span belongs to it (mirrors LangGraph SDK fallback).
                activity = self._collector._resolve_single_activity()
            if not activity:
                if _dbg:
                    print(f"[OpenBox Debug] _capture: no active activity for span "
                          f"stage={stage} name={getattr(span, 'name', '?')}")
                return
        url = _span_url(span)
        if self._collector.is_openbox_url(url):
            return
        try:
            from openbox_core.contracts.otel_spans import from_otel_span

            attributes = dict(getattr(span, "attributes", None) or {})
            hook_type = "http_request" if (attributes.get("http.url") or attributes.get("url.full")) else None
            wire_span = from_otel_span(
                span,
                stage=stage,
                hook_type=hook_type,
                fields={
                    "workflow_id": activity["workflow_id"],
                    "activity_id": activity["activity_id"],
                    "session_id": activity["session_id"],
                },
            )
            if stage == "started" and hook_type == "http_request":
                wire_span["http_status_code"] = None
            self._collector.record_otel_span(activity["session_id"], wire_span)
            if _dbg:
                print(f"[OpenBox Debug] _capture: recorded span stage={stage} "
                      f"name={wire_span.get('name')} hook_type={hook_type} "
                      f"activity_id={activity['activity_id']}")
        except Exception as exc:
            if _dbg:
                print(f"[OpenBox Debug] _capture ERROR: {exc}")
            return


def _span_url(span: Any) -> str | None:
    attributes = getattr(span, "attributes", None) or {}
    value = attributes.get("http.url") or attributes.get("url.full")
    return str(value) if value else None

# Circuit-breaker constants (mirrors n8n transport defaults)
_CIRCUIT_FAILURE_THRESHOLD = 5
_CIRCUIT_COOLDOWN_S = 30.0


@dataclass
class _SessionRecord:
    """Per-session state — mirrors n8n's sessions Map entry."""

    session_id: str
    workflow_type: str
    start_time: float = field(default_factory=time.monotonic)
    start_wall_ms: float = field(default_factory=lambda: time.time() * 1000)
    spans: list[dict[str, Any]] = field(default_factory=list)


class WorkflowSpanProcessor:
    """Central governance state store — mirrors n8n WorkflowSpanProcessor / openbox-hooks-state.

    Responsibilities (matching n8n reference design):
    - **Session registry** keyed by session_id (sessions Map)
    - **Abort flags** for BLOCK/HALT sessions (abortedExecutions Set)
    - **Span buffer** per session — collected into spans[] on session close
    - **Circuit breaker** — stops submitting after consecutive transport failures
    - **Self-filter** — never records events targeting the OpenBox API itself
    - **Deduplication** — drops duplicate (stage, tool, event_type, input) tuples
    """

    def __init__(self, openbox_url: str | None = None) -> None:
        self._openbox_url: str | None = openbox_url.rstrip("/") if openbox_url else None
        self._lock = threading.Lock()

        # Session registry: session_id -> _SessionRecord
        self._sessions: dict[str, _SessionRecord] = {}
        # Activity-only buffer for executions without a session
        self._activity_spans: dict[str, list[dict[str, Any]]] = {}

        # Abort flags: session_ids whose verdict came back BLOCK/HALT
        self._aborted: set[str] = set()

        # Flat event list (all sessions combined) for audit_log()
        self._events: list[GovernanceEvent] = []

        # Deduplication keys
        self._seen_keys: set[tuple[str, str | None, str | None, str | None, str]] = set()

        # Shared trace_id for the lifetime of this processor instance
        self.trace_id: str = str(uuid4())

        # Circuit-breaker state
        self._consecutive_failures: int = 0
        self._circuit_open_until: float = 0.0  # monotonic seconds; 0 = closed
        self._span_sink: Any | None = None
        self._otel_processor: _ActivitySpanProcessor | None = None
        self._install_otel_collection()

    def _install_otel_collection(self) -> None:
        """Attach span processor first, then instrument HTTP clients individually."""
        import os as _os
        _dbg = _os.environ.get("OPENBOX_DEBUG") == "1"

        # Step 1: Install the span processor on the tracer provider.
        # This MUST succeed independently of any instrumentation library.
        try:
            from openbox_core.otel.provider import get_or_create_tracer_provider

            provider = get_or_create_tracer_provider()
            self._otel_processor = _ActivitySpanProcessor(self)
            provider.add_span_processor(self._otel_processor)
            if _dbg:
                print("[OpenBox Debug] _install_otel_collection: span processor installed")
        except Exception as exc:
            if _dbg:
                print(f"[OpenBox Debug] _install_otel_collection: FAILED to install processor: {exc}")
            self._otel_processor = None
            return

        # Step 2: Instrument each HTTP client library individually.
        # A failure in one must not affect the others.
        for _name, _import_path, _cls_name in (
            ("httpx", "opentelemetry.instrumentation.httpx", "HTTPXClientInstrumentor"),
            ("requests", "opentelemetry.instrumentation.requests", "RequestsInstrumentor"),
            ("urllib3", "opentelemetry.instrumentation.urllib3", "URLLib3Instrumentor"),
        ):
            try:
                _mod = __import__(_import_path, fromlist=[_cls_name])
                _cls = getattr(_mod, _cls_name)
                _cls().instrument()
                if _dbg:
                    print(f"[OpenBox Debug] _install_otel_collection: {_name} instrumented")
            except Exception as exc:
                if _dbg:
                    print(f"[OpenBox Debug] _install_otel_collection: {_name} instrumentation skipped: {exc}")

    def set_span_sink(self, sink: Any) -> None:
        """Set the callback used to forward serialized spans to OpenBox."""
        self._span_sink = sink

    def begin_activity(
        self,
        session_id: str | None,
        workflow_id: str | None,
        activity_id: str,
    ) -> contextvars.Token:
        """Bind the current tool activity for child OTel span correlation.

        Also registers the activity in the trace-map registry so that OTel
        spans whose trace_id doesn't match the ContextVar (e.g. detached
        asyncio.Task spans) can still be correlated — mirrors TS SDK
        runWithCorrelation + ActivitySpanCollector.bind_trace.
        """
        import os as _os
        if _os.environ.get("OPENBOX_DEBUG") == "1":
            print(f"[OpenBox Debug] begin_activity: session_id={session_id} "
                  f"workflow_id={workflow_id} activity_id={activity_id} "
                  f"processor_installed={self._otel_processor is not None}")
        ctx = {
            "session_id": session_id,
            "workflow_id": workflow_id or session_id,
            "activity_id": activity_id,
        }
        global _last_activity_key
        with _trace_lock:
            _activity_contexts[activity_id] = ctx
            _last_activity_key = activity_id
        return _active_activity.set(ctx)

    def end_activity(self, token: contextvars.Token) -> None:
        """Release the current tool activity binding."""
        _active_activity.reset(token)

    def register_trace(self, trace_id: int, activity_id: str) -> None:
        """Register a trace_id → activity_id mapping for OTel span correlation.

        Mirrors TS SDK ActivitySpanCollector.bind_trace — called when a
        synthetic trace_id is generated for an activity scope, so child OTel
        spans with that trace_id can be resolved to the correct activity.
        """
        if not trace_id or not activity_id:
            return
        with _trace_lock:
            _trace_to_activity[trace_id] = activity_id

    def unregister_trace(self, trace_id: int) -> None:
        """Remove a trace_id → activity_id mapping."""
        with _trace_lock:
            _trace_to_activity.pop(trace_id, None)

    def clear_activity(self, activity_id: str | None) -> None:
        """Clear all trace mappings and context for an activity."""
        if not activity_id:
            return
        with _trace_lock:
            _activity_contexts.pop(activity_id, None)
            stale = [t for t, a in _trace_to_activity.items() if a == activity_id]
            for t in stale:
                del _trace_to_activity[t]
            global _last_activity_key
            if _last_activity_key == activity_id:
                _last_activity_key = None

    @staticmethod
    def _resolve_activity_by_trace(span: Any) -> dict[str, Any] | None:
        """Resolve activity context from a span's trace_id (fallback path).

        Mirrors LangGraph SDK WorkflowSpanProcessor.get_activity_context_by_trace.
        """
        context = getattr(span, "context", None) or getattr(span, "get_span_context", lambda: None)()
        trace_id = getattr(context, "trace_id", 0)
        if not trace_id:
            return None
        with _trace_lock:
            activity_id = _trace_to_activity.get(trace_id)
            if activity_id:
                return _activity_contexts.get(activity_id)
        return None

    @staticmethod
    def _resolve_single_activity() -> dict[str, Any] | None:
        """Fallback: when exactly one activity is registered, return it.

        Mirrors LangGraph SDK single-activity fallback for async environments
        where trace_id fragments across asyncio.Task boundaries.
        """
        with _trace_lock:
            if len(_activity_contexts) == 1:
                return list(_activity_contexts.values())[0]
        return None

    def record_otel_span(self, session_id: str | None, span: dict[str, Any]) -> None:
        """Store and forward one real OTel span."""
        import os as _os
        if _os.environ.get("OPENBOX_DEBUG") == "1":
            print(f"[OpenBox Debug] record_otel_span: session_id={session_id} "
                  f"name={span.get('name')} stage={span.get('stage')}")
        self.add_span(session_id, span)
        if self._span_sink is not None:
            try:
                self._span_sink(span)
            except Exception:
                pass

    # ─────────────────────────────────────────────────────────────
    # Session registry (mirrors n8n sessions Map)
    # ─────────────────────────────────────────────────────────────

    def register_session(self, session_id: str, workflow_type: str) -> None:
        """Register a new session. Called at session.creating."""
        with self._lock:
            self._sessions[session_id] = _SessionRecord(
                session_id=session_id,
                workflow_type=workflow_type,
            )

    def get_session(self, session_id: str) -> _SessionRecord | None:
        with self._lock:
            return self._sessions.get(session_id)

    def close_session(self, session_id: str) -> _SessionRecord | None:
        """Remove and return a session record. Called at session.created/deleted."""
        with self._lock:
            record = self._sessions.pop(session_id, None)
            self._aborted.discard(session_id)
            return record

    # ─────────────────────────────────────────────────────────────
    # Abort flags (mirrors n8n abortedExecutions Set)
    # ─────────────────────────────────────────────────────────────

    def set_aborted(self, session_id: str) -> None:
        """Mark a session as aborted after BLOCK/HALT verdict."""
        with self._lock:
            self._aborted.add(session_id)

    def is_aborted(self, session_id: str | None) -> bool:
        """Return True if this session has been aborted — short-circuits further evaluation."""
        if session_id is None:
            return False
        with self._lock:
            return session_id in self._aborted

    def clear_aborted(self, session_id: str | None) -> None:
        """Clear a previous stop marker before a new execution turn."""
        if session_id is None:
            return
        with self._lock:
            self._aborted.discard(session_id)

    # ─────────────────────────────────────────────────────────────
    # Span buffer (mirrors n8n session.spans[])
    # ─────────────────────────────────────────────────────────────

    def add_span(self, session_id: str | None, span: dict[str, Any]) -> None:
        """Append a hook-level span to the session's span buffer."""
        import os as _os
        _dbg = _os.environ.get("OPENBOX_DEBUG") == "1"
        activity_id = span.get("activity_id")
        with self._lock:
            if session_id is None:
                # Buffer by activity when no session context exists
                if activity_id:
                    self._activity_spans.setdefault(activity_id, []).append(span)
                    if _dbg:
                        print(f"[OpenBox Debug] add_span: buffered by activity_id={activity_id}")
                return
            record = self._sessions.get(session_id)
            if record is not None:
                record.spans.append(span)
                if _dbg:
                    print(f"[OpenBox Debug] add_span: stored in session={session_id} "
                          f"total_spans={len(record.spans)}")
            else:
                if _dbg:
                    print(f"[OpenBox Debug] add_span: DROPPED — session {session_id} not registered")

    def get_spans(
        self,
        session_id: str,
        activity_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return real collected spans for a session or one activity."""
        with self._lock:
            if session_id is None:
                # Activity-only retrieval path
                if activity_id is None:
                    return []
                return list(self._activity_spans.get(activity_id, []))
            record = self._sessions.get(session_id)
            if record is None:
                return []
            if activity_id is None:
                return list(record.spans)
            return [
                span for span in record.spans
                if span.get("activity_id") == activity_id
            ]

    # ─────────────────────────────────────────────────────────────
    # Circuit breaker (mirrors n8n transport circuit breaker)
    # ─────────────────────────────────────────────────────────────

    def circuit_open(self) -> bool:
        """Return True when the circuit is open and spans should be dropped."""
        with self._lock:
            if self._circuit_open_until == 0.0:
                return False
            if time.monotonic() < self._circuit_open_until:
                return True
            # Cooldown elapsed — half-open: allow one probe
            self._circuit_open_until = 0.0
            return False

    def record_transport_success(self) -> None:
        """Reset the consecutive failure counter on a successful dispatch."""
        with self._lock:
            self._consecutive_failures = 0

    def record_transport_failure(self) -> None:
        """Increment failure counter; open circuit when threshold is reached."""
        with self._lock:
            self._consecutive_failures += 1
            if self._consecutive_failures >= _CIRCUIT_FAILURE_THRESHOLD:
                self._circuit_open_until = time.monotonic() + _CIRCUIT_COOLDOWN_S
                self._consecutive_failures = 0

    # ─────────────────────────────────────────────────────────────
    # Self-filter (mirrors n8n isOpenBoxUrl check)
    # ─────────────────────────────────────────────────────────────

    def is_openbox_url(self, url: str | None) -> bool:
        """Return True if the URL targets the OpenBox API itself — these must never be traced."""
        if not url or not self._openbox_url:
            return False
        return url.startswith(self._openbox_url)

    # ─────────────────────────────────────────────────────────────
    # Event recording (mirrors n8n session registry + dedup)
    # ─────────────────────────────────────────────────────────────

    def record(
        self,
        event: GovernanceEvent,
        *,
        deduplicate: bool = False,
    ) -> bool:
        """Record a governance event, attach trace_id, and run deduplication.

        Returns True when the event was recorded, False when skipped.
        """
        with self._lock:
            # Abort-flag short-circuit: matches n8n abortedExecutions check
            if event.session_id and event.session_id in self._aborted:
                return False

            if event.trace_id is None:
                event.trace_id = self.trace_id

            if deduplicate:
                key = (
                    str(event.stage),
                    event.parent_event_id,
                    event.tool_slug,
                    event.event_type,
                    event.metadata.get("dedupe_key") or repr(event.input),
                )
                if key in self._seen_keys:
                    return False
                self._seen_keys.add(key)

            self._events.append(event)

        return True

    # ─────────────────────────────────────────────────────────────
    # Audit log / drain (mirrors n8n drainAndFlush + postExecute)
    # ─────────────────────────────────────────────────────────────

    @property
    def events(self) -> list[GovernanceEvent]:
        with self._lock:
            return list(self._events)

    def audit_log(self) -> list[dict[str, Any]]:
        """Return serialized events for audit/debug output."""
        with self._lock:
            return [event.to_payload() for event in self._events]


# ── Backwards-compatible alias ────────────────────────────────────────────────
# governance.py instantiates TraceCollector; keep the old name working.
TraceCollector = WorkflowSpanProcessor
