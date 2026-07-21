"""Trace and audit event helpers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

from openbox_composio.types import GovernanceEvent


@dataclass(slots=True)
class TraceCollector:
    """In-memory trace collector used until dashboard publishing is configured."""

    trace_id: str = field(default_factory=lambda: str(uuid4()))
    events: list[GovernanceEvent] = field(default_factory=list)
    seen_keys: set[tuple[str, str | None, str | None, str | None, str]] = field(
        default_factory=set
    )

    def record(self, event: GovernanceEvent, *, deduplicate: bool = False) -> bool:
        """Record a governance event and attach a trace id when missing.

        Returns True when the event was recorded and False when it was skipped as a duplicate.
        """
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
            if key in self.seen_keys:
                return False
            self.seen_keys.add(key)
        self.events.append(event)
        return True

    def audit_log(self) -> list[dict[str, Any]]:
        """Return serialized events for audit/debug output."""
        return [event.to_payload() for event in self.events]
