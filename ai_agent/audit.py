"""ai_agent/audit.py: R6 audit metadata for AI Agent v1.1 external requests (contract §15).

An AuditRecord holds the approved minimum metadata plus two owner-approved additions (contract §15):
`delivery_result` (delivery state, kept separate from `validation_result`) and `execution_key` (audit-only internal
correlation key; not transmitted to the external AI provider). Every
field has a closed format that is checked at construction, so the record cannot carry raw market data, a raw
ExecutionRecord, a payload (raw, rejected or validated) or an offending value. Only `payload_sha256` stands in for
the payload: retaining the validated payload itself awaits the security review (contract §15, class 3; O-4).

Storage is an injected AuditSink. The storage location is not decided by the contract (v1 AI-OPEN-04 was only a
recommendation), so no file store is created here.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
import re
from typing import Any, Protocol

from ai_agent.egress import (APPROVED_FIELDS, CONTRACT_VERSION, SCHEMA_VERSION, UNLISTED, VALIDATION_POLICY_VERSION,
                             ExternalPayloadRejected, RejectionCode)
from execution.identity import ExecutionKey
from execution.record import iso_utc, parse_utc


class ValidationResult(str, Enum):
    PASSED = "PASSED"
    REJECTED = "REJECTED"


class DeliveryResult(str, Enum):
    """Delivery state, separate from validation (contract §15)."""

    NOT_ATTEMPTED = "NOT_ATTEMPTED"  # validation rejected; nothing was sent
    SENT = "SENT"                    # validation passed; the provider returned a request id
    SEND_FAILED = "SEND_FAILED"      # validation passed; transmission failed or the response was unusable


class AuditBoundaryError(ValueError):
    """An audit record would violate the R6 retention boundary; nothing is written."""


_SHA256_RE = re.compile(r"[0-9a-f]{64}")
PROVIDER_ID_RE = re.compile(r"[a-z][a-z0-9._-]{0,63}")
REQUEST_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,128}")
_REASON_RE = re.compile(
    "(" + "|".join(re.escape(c.value) for c in RejectionCode) + ")"
    "(:(" + "|".join(re.escape(f) for f in (*APPROVED_FIELDS, UNLISTED)) + "))?")
_EXECUTION_KEY_RE = re.compile(r"[a-z0-9-]{1,80}\|[a-z0-9-]{1,80}\|[0-9a-f]{16}")


@dataclass(frozen=True)
class AuditRecord:
    contract_version: str
    schema_version: str
    payload_sha256: str | None
    validation_result: ValidationResult
    delivery_result: DeliveryResult
    validation_policy_version: str
    timestamp: str
    provider_id: str
    request_id: str | None
    rejection_reason: str | None
    execution_key: str | None

    def __post_init__(self) -> None:
        def bad(name: str) -> AuditBoundaryError:
            return AuditBoundaryError(f"audit field {name} violates the R6 boundary")

        if self.contract_version != CONTRACT_VERSION:
            raise bad("contract_version")
        if self.schema_version != SCHEMA_VERSION:
            raise bad("schema_version")
        if self.validation_policy_version != VALIDATION_POLICY_VERSION:
            raise bad("validation_policy_version")
        if type(self.validation_result) is not ValidationResult:
            raise bad("validation_result")
        if type(self.delivery_result) is not DeliveryResult:
            raise bad("delivery_result")
        if self.payload_sha256 is not None and not (type(self.payload_sha256) is str
                                                    and _SHA256_RE.fullmatch(self.payload_sha256)):
            raise bad("payload_sha256")
        try:
            if type(self.timestamp) is not str:
                raise ValueError
            parse_utc(self.timestamp)
        except Exception:
            raise bad("timestamp") from None
        if type(self.provider_id) is not str or not PROVIDER_ID_RE.fullmatch(self.provider_id):
            raise bad("provider_id")
        if self.request_id is not None and not (type(self.request_id) is str
                                                and REQUEST_ID_RE.fullmatch(self.request_id)):
            raise bad("request_id")
        if self.rejection_reason is not None and not (type(self.rejection_reason) is str
                                                      and _REASON_RE.fullmatch(self.rejection_reason)):
            raise bad("rejection_reason")
        if self.execution_key is not None and not (type(self.execution_key) is str
                                                   and _EXECUTION_KEY_RE.fullmatch(self.execution_key)):
            raise bad("execution_key")
        # The only allowed (validation, delivery) states (contract §15).
        if self.validation_result is ValidationResult.REJECTED:
            if (self.delivery_result is not DeliveryResult.NOT_ATTEMPTED or self.rejection_reason is None
                    or self.request_id is not None or self.payload_sha256 is not None):
                raise bad("validation_result")
        else:
            if self.rejection_reason is not None or self.payload_sha256 is None:
                raise bad("validation_result")
            if self.delivery_result is DeliveryResult.SENT:
                if self.request_id is None:
                    raise bad("delivery_result")
            elif self.delivery_result is DeliveryResult.SEND_FAILED:
                if self.request_id is not None:
                    raise bad("delivery_result")
            else:
                raise bad("delivery_result")

    def to_dict(self) -> dict[str, str | None]:
        return {
            "contract_version": self.contract_version,
            "schema_version": self.schema_version,
            "payload_sha256": self.payload_sha256,
            "validation_result": self.validation_result.value,
            "delivery_result": self.delivery_result.value,
            "validation_policy_version": self.validation_policy_version,
            "timestamp": self.timestamp,
            "provider_id": self.provider_id,
            "request_id": self.request_id,
            "rejection_reason": self.rejection_reason,
            "execution_key": self.execution_key,
        }


def _key_str(execution_key: Any) -> str | None:
    return execution_key.as_str() if type(execution_key) is ExecutionKey else None


def sent_record(*, payload_sha256: str, provider_id: str, request_id: str, now: datetime,
                execution_key: Any) -> AuditRecord:
    return AuditRecord(CONTRACT_VERSION, SCHEMA_VERSION, payload_sha256, ValidationResult.PASSED,
                       DeliveryResult.SENT, VALIDATION_POLICY_VERSION, iso_utc(now), provider_id, request_id, None,
                       _key_str(execution_key))


def send_failed_record(*, payload_sha256: str, provider_id: str, now: datetime, execution_key: Any) -> AuditRecord:
    """Validation passed but delivery failed. No provider error detail is recorded."""
    return AuditRecord(CONTRACT_VERSION, SCHEMA_VERSION, payload_sha256, ValidationResult.PASSED,
                       DeliveryResult.SEND_FAILED, VALIDATION_POLICY_VERSION, iso_utc(now), provider_id, None, None,
                       _key_str(execution_key))


def rejected_record(*, rejection: ExternalPayloadRejected, provider_id: str, now: datetime,
                    execution_key: Any) -> AuditRecord:
    return AuditRecord(CONTRACT_VERSION, SCHEMA_VERSION, None, ValidationResult.REJECTED,
                       DeliveryResult.NOT_ATTEMPTED, VALIDATION_POLICY_VERSION, iso_utc(now), provider_id, None,
                       rejection.reason, _key_str(execution_key))


class AuditSink(Protocol):
    """Append-only destination for AuditRecord (private storage; location decided outside this contract)."""

    def append(self, record: AuditRecord) -> None: ...
