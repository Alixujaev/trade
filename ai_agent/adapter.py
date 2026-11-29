"""ai_agent/adapter.py: the external provider boundary and the send pipeline (contract §4, §12, §15).

`ExternalProviderAdapter.send()` accepts only a sealed `CanonicalPayload` from `ai_agent.egress.serialize()`.
A raw ExecutionRecord, a TradeSetup, market-data objects, dicts, JSON text or bytes are refused before any
transmission. Subclasses implement only `_transmit(body)`; overriding `send()` is refused at class creation.

`submit_external_advisory()` runs projection -> allowlist -> non-reversibility -> serialization -> send, and writes
one R6 audit record per attempt. Any rejection stops the send (no partial send, no sanitising, no retry).
No concrete provider is implemented here (none is approved).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from ai_agent.audit import (PROVIDER_ID_RE, REQUEST_ID_RE, AuditRecord, AuditSink, DeliveryResult, ValidationResult,
                            rejected_record, send_failed_record, sent_record)
from ai_agent.egress import CanonicalPayload, ExternalPayloadRejected, build_canonical_payload, verify_canonical


class AdapterBoundaryError(TypeError):
    """The adapter was offered something other than a validated CanonicalPayload; nothing was transmitted."""


class ProviderResponseError(RuntimeError):
    """The provider returned a request identifier outside the audit format."""


@dataclass(frozen=True)
class ProviderReceipt:
    request_id: str


class ExternalProviderAdapter(ABC):
    provider_id: str

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if "send" in cls.__dict__:
            raise TypeError("ExternalProviderAdapter.send() is sealed; implement _transmit() only")

    def send(self, payload: Any) -> ProviderReceipt:
        if type(payload) is not CanonicalPayload:
            raise AdapterBoundaryError(f"adapter accepts only CanonicalPayload, got {type(payload).__name__}")
        try:
            verify_canonical(payload)
        except ExternalPayloadRejected as e:
            raise AdapterBoundaryError(f"payload failed boundary re-verification ({e.reason})") from None
        request_id = self._transmit(payload.body)
        if type(request_id) is not str or not REQUEST_ID_RE.fullmatch(request_id):
            raise ProviderResponseError("provider request id is outside the audit format")
        return ProviderReceipt(request_id)

    @abstractmethod
    def _transmit(self, body: bytes) -> str:
        """Send exactly `body` (validated canonical bytes) and return the provider's request id."""


@dataclass(frozen=True)
class AttemptOutcome:
    result: ValidationResult
    delivery: DeliveryResult
    audit: AuditRecord
    request_id: str | None


def submit_external_advisory(record: Any, setup: Any, *, adapter: ExternalProviderAdapter, audit_sink: AuditSink,
                             now: datetime) -> AttemptOutcome:
    if not isinstance(adapter, ExternalProviderAdapter):
        raise AdapterBoundaryError("adapter must be an ExternalProviderAdapter")
    provider_id = getattr(adapter, "provider_id", None)
    if type(provider_id) is not str or not PROVIDER_ID_RE.fullmatch(provider_id):
        raise AdapterBoundaryError("adapter provider_id is outside the audit format")
    execution_key = getattr(record, "execution_key", None)

    try:
        canonical = build_canonical_payload(record, setup)
    except ExternalPayloadRejected as rejection:
        audit = rejected_record(rejection=rejection, provider_id=provider_id, now=now, execution_key=execution_key)
        audit_sink.append(audit)
        return AttemptOutcome(ValidationResult.REJECTED, DeliveryResult.NOT_ATTEMPTED, audit, None)

    try:
        receipt = adapter.send(canonical)
    except BaseException:
        # Validation passed; delivery failed. Audit SEND_FAILED (no error detail stored), then surface the failure.
        audit_sink.append(send_failed_record(payload_sha256=canonical.sha256, provider_id=provider_id, now=now,
                                             execution_key=execution_key))
        raise
    audit = sent_record(payload_sha256=canonical.sha256, provider_id=provider_id, request_id=receipt.request_id,
                        now=now, execution_key=execution_key)
    audit_sink.append(audit)
    return AttemptOutcome(ValidationResult.PASSED, DeliveryResult.SENT, audit, receipt.request_id)
