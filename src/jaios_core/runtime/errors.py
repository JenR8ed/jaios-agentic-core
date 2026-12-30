"""Canonical JAIOS runtime error taxonomy (contract-freeze.md Section 3.2)."""

from __future__ import annotations

from enum import StrEnum


class RuntimeErrorCode(StrEnum):
    VALIDATION_ERROR = "VALIDATION_ERROR"
    POLICY_DENIED = "POLICY_DENIED"
    APPROVAL_REQUIRED = "APPROVAL_REQUIRED"
    APPROVAL_INVALID = "APPROVAL_INVALID"
    TIMEOUT = "TIMEOUT"
    PROVIDER_ERROR = "PROVIDER_ERROR"
    BUDGET_EXCEEDED = "BUDGET_EXCEEDED"
    CANCELLED = "CANCELLED"


RETRYABLE_ERROR_CODES: frozenset[RuntimeErrorCode] = frozenset(
    {
        RuntimeErrorCode.TIMEOUT,
        RuntimeErrorCode.PROVIDER_ERROR,
    }
)


class JaiosRuntimeError(Exception):
    """Structured runtime exception translating all internal/adapter failures."""

    def __init__(
        self,
        code: RuntimeErrorCode,
        message: str,
        *,
        retryable: bool | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = (
            retryable if retryable is not None else code in RETRYABLE_ERROR_CODES
        )
