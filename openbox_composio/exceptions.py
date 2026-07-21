"""SDK exception types."""

from __future__ import annotations

from openbox_composio.types import GovernanceResult


class OpenBoxComposioError(Exception):
    """Base SDK error."""


class OpenBoxComposioConfigError(OpenBoxComposioError):
    """Raised when SDK configuration is invalid."""


class GovernanceRejectedError(OpenBoxComposioError):
    """Raised when OpenBox rejects a governed operation."""

    def __init__(self, result: GovernanceResult) -> None:
        self.result = result
        message = result.reason or f"Governance decision: {result.decision}"
        super().__init__(message)


class GovernanceApprovalRequiredError(GovernanceRejectedError):
    """Raised when OpenBox requires human approval."""


class GovernanceBlockedError(GovernanceRejectedError):
    """Raised when OpenBox blocks an operation."""


class GovernanceHaltError(GovernanceRejectedError):
    """Raised when OpenBox halts an operation."""


class GuardrailsValidationError(GovernanceRejectedError):
    """Raised when OpenBox guardrails reject input or output."""
