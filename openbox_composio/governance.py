"""OpenBox governance adapter surface."""

from __future__ import annotations

import asyncio
import inspect
import warnings
from typing import Any

from openbox_composio.config import OpenBoxComposioConfig
from openbox_composio.exceptions import (
    GovernanceApprovalRequiredError,
    GovernanceBlockedError,
    GovernanceHaltError,
    GuardrailsValidationError,
)
from openbox_composio.observability import TraceCollector
from openbox_composio.types import GovernanceDecision, GovernanceEvent, GovernanceResult


class OpenBoxGovernanceAdapter:
    """Small adapter around the installed OpenBox LangGraph SDK."""

    def __init__(self, config: OpenBoxComposioConfig) -> None:
        self.config = config
        self._client: Any | None = None
        self._bg_threads: list = []
        self.trace_collector = TraceCollector(openbox_url=config.openbox_url)
        self.trace_collector.set_span_sink(self.submit_span)

        if config.openbox_api_key:
            from openbox_langgraph import GovernanceClient

            self._client = GovernanceClient(
                api_url=config.openbox_url,
                api_key=config.openbox_api_key,
                timeout=config.governance_timeout,
                on_api_error=config.on_api_error,
                agent_did=config.agent_did,
                agent_private_key=config.agent_private_key,
            )

    def evaluate(self, event: GovernanceEvent, *, fire_and_forget: bool = False, sync_dispatch: bool = False) -> GovernanceResult:
        """Evaluate an event and return a normalized decision.

        When ``fire_and_forget=True`` the HTTP call is dispatched as a background
        thread so the caller is never blocked.

        When ``sync_dispatch=True`` the HTTP call is made synchronously (blocking)
        regardless of fail_open — used for after-events that must arrive at Core
        before the response returns (mirrors n8n's awaited ActivityCompleted).
        """
        if self._should_skip(event):
            return GovernanceResult.allow("Governance stage skipped by configuration.")
        # Abort-flag short-circuit — mirrors n8n abortedExecutions check
        if self.trace_collector.is_aborted(event.session_id):
            return GovernanceResult.allow("Session aborted; skipping further evaluation.")
        # Circuit-breaker — mirrors n8n transport circuit open check
        if self.trace_collector.circuit_open():
            return GovernanceResult.allow("Circuit open; skipping evaluation.", fallback_used=True)
        self._enrich_event(event)
        recorded = self.trace_collector.record(
            event,
            deduplicate=self.config.deduplicate_events,
        )
        if not recorded:
            return GovernanceResult.allow("Duplicate governance event skipped.")
        if self._client is None:
            return GovernanceResult.allow(
                "OpenBox credentials not configured; local allow fallback used.",
                fallback_used=True,
            )

        # sync_dispatch: block on the network call (after-events must arrive
        # at Core before the response returns — mirrors n8n awaited pattern).
        if sync_dispatch:
            try:
                response = _sync_post_event(self.config, event, self.trace_collector, timeout=10.0)
                if response is None:
                    return GovernanceResult.allow("OpenBox returned no verdict.", fallback_used=True)
                return self._normalize_response(response)
            except Exception:
                self.trace_collector.record_transport_failure()
                return GovernanceResult.allow("Dispatch error; fail-open.", fallback_used=True)

        # When fail_open (default): always dispatch in background and return allow
        # immediately — network latency never blocks the caller.
        # When fail_closed: block and wait for the verdict (enforcement matters).
        background = fire_and_forget or self.config.fail_open
        if background:
            import threading
            t = threading.Thread(
                target=_sync_post_event,
                args=(self.config, event, self.trace_collector),
                daemon=True,
            )
            t.start()
            self._bg_threads.append(t)
            return GovernanceResult.allow("Event dispatched as background task.")

        # fail_closed enforcement: block on the network call.
        # Prefer the injected client (test double or GovernanceClient) when
        # available; fall back to direct httpx for the no-client path.
        try:
            if self._client is not None and hasattr(self._client, "evaluate_raw"):
                response = self._client.evaluate_raw(event.to_core_payload())
            else:
                response = _sync_post_event(self.config, event, self.trace_collector)
            if response is None:
                return GovernanceResult.allow("OpenBox returned no verdict.", fallback_used=True)
            return self._normalize_response(response)
        except Exception:
            self.trace_collector.record_transport_failure()
            raise

    async def evaluate_async(self, event: GovernanceEvent) -> GovernanceResult:
        """Async variant of `evaluate` for event-loop based applications."""
        if self._should_skip(event):
            return GovernanceResult.allow("Governance stage skipped by configuration.")
        if self.trace_collector.is_aborted(event.session_id):
            return GovernanceResult.allow("Session aborted; skipping further evaluation.")
        if self.trace_collector.circuit_open():
            return GovernanceResult.allow("Circuit open; skipping evaluation.", fallback_used=True)
        self._enrich_event(event)
        recorded = self.trace_collector.record(
            event,
            deduplicate=self.config.deduplicate_events,
        )
        if not recorded:
            return GovernanceResult.allow("Duplicate governance event skipped.")
        if self._client is None:
            return GovernanceResult.allow(
                "OpenBox credentials not configured; local allow fallback used.",
                fallback_used=True,
            )

        try:
            response = await _resolve_maybe_awaitable_async(
                self._client.evaluate_raw(event.to_core_payload())
            )
            self.trace_collector.record_transport_success()
        except Exception:
            self.trace_collector.record_transport_failure()
            raise
        if response is None:
            return GovernanceResult.allow("OpenBox returned no verdict.", fallback_used=True)
        return self._normalize_response(response)

    def enforce(self, result: GovernanceResult, *, session_id: str | None = None) -> None:
        """Raise when the normalized result should stop execution."""
        if result.decision == GovernanceDecision.ALLOW:
            self._enforce_guardrails(result, session_id=session_id)
            return
        if result.decision == GovernanceDecision.CONSTRAIN:
            self._enforce_guardrails(result, session_id=session_id)
            if result.reason:
                warnings.warn(f"[OpenBox] Governance constraint: {result.reason}", stacklevel=2)
            return
        if result.decision == GovernanceDecision.REQUIRE_APPROVAL:
            raise GovernanceApprovalRequiredError(result)
        if result.decision == GovernanceDecision.HALT:
            # Mirrors n8n: set abort flag so no further spans fire for this session
            if session_id:
                self.trace_collector.set_aborted(session_id)
            raise GovernanceHaltError(result)
        # BLOCK
        if session_id:
            self.trace_collector.set_aborted(session_id)
        raise GovernanceBlockedError(result)

    def _enforce_guardrails(self, result: GovernanceResult, *, session_id: str | None = None) -> None:
        guardrails = result.guardrails_result
        if guardrails and not guardrails.validation_passed:
            if session_id:
                self.trace_collector.set_aborted(session_id)
            raise GuardrailsValidationError(result)

    def _should_skip(self, event: GovernanceEvent) -> bool:
        stage = str(event.stage)
        if stage in (self.config.skip_stages or set()):
            return True
        family = stage.split(".", 1)[0]
        return {
            "session": not self.config.send_session_events,
            "tools": not self.config.send_tool_events,
            "tool": not self.config.send_tool_events,
            "auth": not self.config.send_auth_events,
            "sandbox": not self.config.send_sandbox_events,
            "trigger": not self.config.send_trigger_events,
            "mcp": not self.config.send_mcp_events,
            "output": not self.config.send_output_events,
        }.get(family, False)

    def _enrich_event(self, event: GovernanceEvent) -> None:
        openbox_config = event.metadata.setdefault("openbox_config", {})
        if self.config.session_id:
            openbox_config["session_id"] = self.config.session_id
        if self.config.multi_agent_session_id:
            openbox_config["multi_agent_session_id"] = self.config.multi_agent_session_id
        if self.config.agent_id:
            openbox_config["agent_id"] = self.config.agent_id
        if self.config.parent_agent_id:
            openbox_config["parent_agent_id"] = self.config.parent_agent_id
        if self.config.task_queue:
            openbox_config["task_queue"] = self.config.task_queue
        if event.tool_slug and self.config.tool_type_map:
            tool_type = self.config.tool_type_map.get(event.tool_slug)
            if tool_type:
                openbox_config["tool_type"] = tool_type

    def evaluate_and_enforce(self, event: GovernanceEvent) -> GovernanceResult:
        """Evaluate and enforce in one call."""
        result = self.evaluate(event)
        if (
            result.decision == GovernanceDecision.REQUIRE_APPROVAL
            and self.config.hitl_enabled
        ):
            result = self.wait_for_approval(event, result)
        self.enforce(result, session_id=event.session_id)
        return result

    def submit_span(self, span: dict[str, Any]) -> None:
        """Send a span to the OpenBox spans endpoint (mirrors n8n submitSpan)."""
        if self._client is None:
            return
        import threading
        t = threading.Thread(
            target=_sync_post_span,
            args=(self.config, span, self.trace_collector),
            daemon=True,
        )
        t.start()
        self._bg_threads.append(t)

    def submit_hook_spans(
        self,
        event: GovernanceEvent,
        spans: list[dict[str, Any]],
    ) -> None:
        """Send started and completed records as stage-specific hook events."""
        if not spans or self._client is None:
            return

        started_spans = [span for span in spans if span.get("stage") == "started"]
        completed_spans = [span for span in spans if span.get("stage") == "completed"]
        import os as _os
        _dbg = _os.environ.get("OPENBOX_DEBUG") == "1"

        payloads: list[dict[str, Any]] = []
        for stage_label, stage_spans in (("started", started_spans), ("completed", completed_spans)):
            if not stage_spans:
                continue
            payload = event.to_hook_payload(stage_spans)
            payloads.append(payload)
            if _dbg:
                print(f"[OpenBox Debug] submit_hook_spans: {stage_label} "
                      f"span_count={len(stage_spans)} "
                      f"activity_id={payload.get('activity_id')}")

        if not payloads:
            return
        import threading
        thread = threading.Thread(
            target=_sync_post_hook_sequence,
            args=(self.config, payloads, self.trace_collector),
            daemon=True,
        )
        thread.start()
        self._bg_threads.append(thread)

    async def evaluate_and_enforce_async(self, event: GovernanceEvent) -> GovernanceResult:
        """Async evaluate and enforce in one call."""
        result = await self.evaluate_async(event)
        if (
            result.decision == GovernanceDecision.REQUIRE_APPROVAL
            and self.config.hitl_enabled
        ):
            result = await self.wait_for_approval_async(event, result)
        self.enforce(result, session_id=event.session_id)
        return result

    def wait_for_approval(
        self,
        event: GovernanceEvent,
        result: GovernanceResult,
    ) -> GovernanceResult:
        """Synchronously poll OpenBox until a pending approval resolves."""
        return _resolve_maybe_awaitable(self.wait_for_approval_async(event, result))

    async def wait_for_approval_async(
        self,
        event: GovernanceEvent,
        result: GovernanceResult,
    ) -> GovernanceResult:
        """Poll OpenBox approval endpoint until allow/block/halt is returned."""
        if self._client is None:
            return result
        from openbox_langgraph.client import ApprovalPollParams

        workflow_id = event.trace_id or event.event_id
        run_id = event.parent_event_id or event.event_id
        activity_id = result.approval_id or result.governance_event_id or event.event_id

        while True:
            await asyncio.sleep(self.config.hitl_poll_interval_ms / 1000)
            approval = await self._client.poll_approval(
                ApprovalPollParams(
                    workflow_id=workflow_id,
                    run_id=run_id,
                    activity_id=activity_id,
                )
            )
            if approval is None:
                continue
            decision = _decision_from_verdict(getattr(approval, "verdict", None))
            resolved = GovernanceResult(
                decision=decision,
                reason=getattr(approval, "reason", None),
                approval_expiration_time=getattr(approval, "approval_expiration_time", None),
                raw={"approval": approval},
            )
            if getattr(approval, "expired", False):
                return GovernanceResult(
                    decision=GovernanceDecision.BLOCK,
                    reason=resolved.reason or "Approval expired.",
                    approval_expiration_time=resolved.approval_expiration_time,
                    raw=resolved.raw,
                )
            if decision != GovernanceDecision.REQUIRE_APPROVAL:
                return resolved

    def flush_audit_log(self) -> None:
        """Batch-publish locally collected events to OpenBox if the client supports it."""
        if self._client is None or not self.trace_collector.events:
            return
        publish = getattr(self._client, "publish_audit_log", None) or getattr(
            self._client, "batch_publish", None
        )
        if publish is None:
            return
        payloads = [e.to_core_payload() for e in self.trace_collector.events]
        try:
            _resolve_maybe_awaitable(publish(payloads))
        except Exception:  # noqa: BLE001
            pass

    async def flush_audit_log_async(self) -> None:
        """Async batch-publish locally collected events to OpenBox."""
        if self._client is None or not self.trace_collector.events:
            return
        publish = getattr(self._client, "publish_audit_log", None) or getattr(
            self._client, "batch_publish", None
        )
        if publish is None:
            return
        payloads = [e.to_core_payload() for e in self.trace_collector.events]
        try:
            await _resolve_maybe_awaitable_async(publish(payloads))
        except Exception:  # noqa: BLE001
            pass

    def close(self) -> None:
        """Flush audit log then close the underlying OpenBox client."""
        self.flush_audit_log()
        if self._client is not None:
            _resolve_maybe_awaitable(self._client.close())

    async def close_async(self) -> None:
        """Async flush audit log then close."""
        await self.flush_audit_log_async()
        if self._client is not None:
            await _resolve_maybe_awaitable_async(self._client.close())

    @property
    def events(self) -> list[GovernanceEvent]:
        """Return recorded governance events."""
        return self.trace_collector.events

    def audit_log(self) -> list[dict[str, Any]]:
        """Return serialized governance events."""
        return self.trace_collector.audit_log()

    @staticmethod
    def _normalize_response(response: Any) -> GovernanceResult:
        if not isinstance(response, dict):
            response = getattr(response, "model_dump", lambda: dict(response))()

        verdict = str(response.get("verdict", response.get("decision", "allow"))).lower()
        decision = {
            "continue": GovernanceDecision.ALLOW,
            "allow": GovernanceDecision.ALLOW,
            "constrain": GovernanceDecision.CONSTRAIN,
            "block": GovernanceDecision.BLOCK,
            "blocked": GovernanceDecision.BLOCK,
            "require_approval": GovernanceDecision.REQUIRE_APPROVAL,
            "requires_approval": GovernanceDecision.REQUIRE_APPROVAL,
            "approval_required": GovernanceDecision.REQUIRE_APPROVAL,
            "halt": GovernanceDecision.HALT,
        }.get(verdict, GovernanceDecision.ALLOW)

        return GovernanceResult(
            decision=decision,
            reason=response.get("reason"),
            policy_id=response.get("policy_id"),
            risk_score=response.get("risk_score"),
            metadata=response.get("metadata"),
            governance_event_id=response.get("governance_event_id"),
            guardrails_result=_parse_guardrails_result(response.get("guardrails_result")),
            approval_id=response.get("approval_id"),
            approval_expiration_time=response.get("approval_expiration_time"),
            trust_tier=response.get("trust_tier"),
            alignment_score=response.get("alignment_score"),
            behavioral_violations=response.get("behavioral_violations"),
            constraints=response.get("constraints"),
            fallback_used=bool(response.get("fallback_used", False)),
            diagnostics=list(response.get("diagnostics") or []),
            raw=response,
        )


def _resolve_maybe_awaitable(value: Any) -> Any:
    """Run an awaitable from a sync context (no running loop only)."""
    if not inspect.isawaitable(value):
        return value
    try:
        asyncio.get_running_loop()
        # Running loop — cannot block; close the coroutine and return None.
        value.close()
        return None
    except RuntimeError:
        return asyncio.run(value)


async def _resolve_maybe_awaitable_async(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


def _sync_post_event(config: Any, event: GovernanceEvent, collector: Any, timeout: float | None = None) -> dict | None:
    """POST one governance event synchronously via httpx.Client (no asyncio overhead).

    Used by the enforcement path (before-events that gate execution) so there is
    zero thread-pool or event-loop overhead — just a direct blocking HTTP call.
    """
    import hashlib
    import json as _json
    import os as _os

    try:
        import httpx as _httpx
    except ImportError:
        return None

    payload = event.to_core_payload()
    body = _json.dumps(payload, separators=(",", ":"), default=str).encode("utf-8")

    headers: dict[str, str] = {
        "Authorization": f"Bearer {config.openbox_api_key}",
        "Content-Type": "application/json",
        "User-Agent": "OpenBox-Composio-SDK/1.0",
    }

    if config.agent_did and config.agent_private_key:
        try:
            import base64
            import secrets as _secrets
            from datetime import UTC, datetime
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

            pk_bytes = base64.b64decode(config.agent_private_key)
            signing_key = Ed25519PrivateKey.from_private_bytes(pk_bytes)
            ts = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"
            nonce = _secrets.token_urlsafe(24)
            body_sha256 = hashlib.sha256(body).hexdigest()
            canonical = "\n".join(["POST", "/api/v1/governance/evaluate", ts, nonce, body_sha256])
            sig = base64.b64encode(signing_key.sign(canonical.encode())).decode("ascii")
            headers.update({
                "X-OpenBox-Agent-DID": config.agent_did,
                "X-OpenBox-Agent-Timestamp": ts,
                "X-OpenBox-Agent-Nonce": nonce,
                "X-OpenBox-Body-SHA256": body_sha256,
                "X-OpenBox-Agent-Signature": sig,
            })
        except Exception:
            pass

    try:
        with _httpx.Client(timeout=timeout or config.governance_timeout) as client:
            r = client.post(
                f"{config.openbox_url.rstrip('/')}/api/v1/governance/evaluate",
                headers=headers,
                content=body,
            )
        if _os.environ.get("OPENBOX_DEBUG") == "1":
            print(f"[OpenBox Debug] _sync_post_event: {payload.get('event_type')} "
                  f"workflow_id={payload.get('workflow_id')} "
                  f"HTTP {r.status_code} | {r.text[:200]}")
            if r.status_code == 400:
                print(f"[OpenBox Debug] PAYLOAD: {_json.dumps(payload, default=str)[:1000]}")
        if r.is_success:
            collector.record_transport_success()
            return r.json()
        collector.record_transport_failure()
        return None
    except Exception as e:
        if _os.environ.get("OPENBOX_DEBUG") == "1":
            print(f"[OpenBox Debug] _sync_post_event ERROR: {payload.get('event_type')} {e}")
        collector.record_transport_failure()
        return None


def _sync_post_span(config: Any, span: dict, collector: Any) -> None:
    """POST a span to /api/v1/governance/spans (mirrors n8n submitSpan)."""
    import json as _json
    import os as _os

    try:
        import httpx as _httpx
    except ImportError:
        return

    body = _json.dumps(span, separators=(",", ":"), default=str).encode("utf-8")
    headers: dict[str, str] = {
        "Authorization": f"Bearer {config.openbox_api_key}",
        "Content-Type": "application/json",
        "User-Agent": "OpenBox-Composio-SDK/1.0",
    }

    if config.agent_did and config.agent_private_key:
        try:
            import base64, hashlib, secrets as _secrets
            from datetime import UTC, datetime
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

            pk_bytes = base64.b64decode(config.agent_private_key)
            signing_key = Ed25519PrivateKey.from_private_bytes(pk_bytes)
            ts = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"
            nonce = _secrets.token_urlsafe(24)
            body_sha256 = hashlib.sha256(body).hexdigest()
            canonical = "\n".join(["POST", "/api/v1/governance/spans", ts, nonce, body_sha256])
            sig = base64.b64encode(signing_key.sign(canonical.encode())).decode("ascii")
            headers.update({
                "X-OpenBox-Agent-DID": config.agent_did,
                "X-OpenBox-Agent-Timestamp": ts,
                "X-OpenBox-Agent-Nonce": nonce,
                "X-OpenBox-Body-SHA256": body_sha256,
                "X-OpenBox-Agent-Signature": sig,
            })
        except Exception:
            pass

    try:
        with _httpx.Client(timeout=config.governance_timeout) as client:
            r = client.post(
                f"{config.openbox_url.rstrip('/')}/api/v1/governance/spans",
                headers=headers,
                content=body,
            )
        if _os.environ.get("OPENBOX_DEBUG") == "1":
            print(f"[OpenBox Debug] _sync_post_span: {span.get('name')} "
                  f"HTTP {r.status_code} | {r.text[:200]}")
        if r.is_success:
            collector.record_transport_success()
        else:
            collector.record_transport_failure()
    except Exception as e:
        if _os.environ.get("OPENBOX_DEBUG") == "1":
            print(f"[OpenBox Debug] _sync_post_span ERROR: {span.get('name')} {e}")
        collector.record_transport_failure()


def _sync_post_hook(config: Any, payload: dict, collector: Any) -> None:
    """POST a hook event (span-bearing) to /api/v1/governance/evaluate."""
    import hashlib
    import json as _json
    import os as _os

    try:
        import httpx as _httpx
    except ImportError:
        return

    body = _json.dumps(payload, separators=(",", ":"), default=str).encode("utf-8")
    headers: dict[str, str] = {
        "Authorization": f"Bearer {config.openbox_api_key}",
        "Content-Type": "application/json",
        "User-Agent": "OpenBox-Composio-SDK/1.0",
    }

    if config.agent_did and config.agent_private_key:
        try:
            import base64
            import secrets as _secrets
            from datetime import UTC, datetime
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

            pk_bytes = base64.b64decode(config.agent_private_key)
            signing_key = Ed25519PrivateKey.from_private_bytes(pk_bytes)
            ts = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"
            nonce = _secrets.token_urlsafe(24)
            body_sha256 = hashlib.sha256(body).hexdigest()
            canonical = "\n".join(["POST", "/api/v1/governance/evaluate", ts, nonce, body_sha256])
            sig = base64.b64encode(signing_key.sign(canonical.encode())).decode("ascii")
            headers.update({
                "X-OpenBox-Agent-DID": config.agent_did,
                "X-OpenBox-Agent-Timestamp": ts,
                "X-OpenBox-Agent-Nonce": nonce,
                "X-OpenBox-Body-SHA256": body_sha256,
                "X-OpenBox-Agent-Signature": sig,
            })
        except Exception:
            pass

    try:
        with _httpx.Client(timeout=config.governance_timeout) as client:
            r = client.post(
                f"{config.openbox_url.rstrip('/')}/api/v1/governance/evaluate",
                headers=headers,
                content=body,
            )
        if _os.environ.get("OPENBOX_DEBUG") == "1":
            print(f"[OpenBox Debug] _sync_post_hook: hook_trigger={payload.get('hook_trigger')} "
                  f"span_count={payload.get('span_count')} "
                  f"HTTP {r.status_code} | {r.text[:300]}")
        if r.is_success:
            collector.record_transport_success()
        else:
            collector.record_transport_failure()
    except Exception as e:
        if _os.environ.get("OPENBOX_DEBUG") == "1":
            print(f"[OpenBox Debug] _sync_post_hook ERROR: {e}")
        collector.record_transport_failure()


def _sync_post_hook_sequence(
    config: Any,
    payloads: list[dict[str, Any]],
    collector: Any,
) -> None:
    for payload in payloads:
        _sync_post_hook(config, payload, collector)


async def _fire_governance_event(client: Any, event: GovernanceEvent, collector: Any) -> None:
    """Background coroutine: POST one observability event without blocking the caller."""
    try:
        response = await _resolve_maybe_awaitable_async(
            client.evaluate_raw(event.to_core_payload())
        )
        collector.record_transport_success()
        if response is None:
            collector.record_transport_failure()
    except Exception:
        collector.record_transport_failure()


def _decision_from_verdict(verdict: Any) -> GovernanceDecision:
    value = str(getattr(verdict, "value", verdict)).lower()
    return {
        "allow": GovernanceDecision.ALLOW,
        "continue": GovernanceDecision.ALLOW,
        "constrain": GovernanceDecision.CONSTRAIN,
        "require_approval": GovernanceDecision.REQUIRE_APPROVAL,
        "block": GovernanceDecision.BLOCK,
        "halt": GovernanceDecision.HALT,
        "stop": GovernanceDecision.HALT,
    }.get(value, GovernanceDecision.REQUIRE_APPROVAL)


def _parse_guardrails_result(raw: Any) -> Any:
    if raw is None:
        return None
    from openbox_composio.types import GuardrailsReason, GuardrailsResult

    if not isinstance(raw, dict):
        raw = getattr(raw, "model_dump", lambda: dict(raw))()
    reasons = [
        GuardrailsReason(
            type=reason.get("type", ""),
            field=reason.get("field", ""),
            reason=reason.get("reason", ""),
        )
        for reason in raw.get("reasons", [])
        if isinstance(reason, dict)
    ]
    return GuardrailsResult(
        input_type=raw.get("input_type", "activity_input"),
        redacted_input=raw.get("redacted_input"),
        validation_passed=raw.get("validation_passed", True) is not False,
        reasons=reasons,
        raw_logs=raw.get("raw_logs"),
    )
