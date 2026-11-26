"""execution/broker.py: broker-independent port types. No implementation of any real broker lives here.

EntryOrderRequest encodes the LX-01 FROZEN entry order (BUY / MARKET / AT_THE_OPENING / target session D+1 /
no extended hours) and the broker-policy whole-share rule; any other value is refused at construction, so a
fallback order (DAY, GTC, limit, extended hours) cannot even be expressed.

OPEN and therefore abstract (not decided here):
- SubmissionGuard: the broker's on-open acceptance cutoff and D+1 routing check (LX-01.5 local guard; IBKR
  values LX-12.1 / 12.2 / 12.3 are UNKNOWN);
- how execution_key maps to a broker-side id, error classes, retries (LX-07);
- reconciliation and source of truth (LX-08); interface (LX-14).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Protocol

from execution.identity import ExecutionKey
from execution.record import ExecutionRecord, whole_shares

ORDER_SIDE = "BUY"
ORDER_TYPE = "MARKET"
TIME_IN_FORCE = "AT_THE_OPENING"


@dataclass(frozen=True)
class EntryOrderRequest:
    execution_key: ExecutionKey
    symbol: str
    quantity: int
    target_session: str
    side: str = ORDER_SIDE
    order_type: str = ORDER_TYPE
    time_in_force: str = TIME_IN_FORCE
    extended_hours: bool = False

    def __post_init__(self) -> None:
        whole_shares(self.quantity)
        if (self.side, self.order_type, self.time_in_force, self.extended_hours) != \
                (ORDER_SIDE, ORDER_TYPE, TIME_IN_FORCE, False):
            raise ValueError("LX-01: only BUY / MARKET / AT_THE_OPENING / extended_hours=False is allowed")


@dataclass(frozen=True)
class SubmitResult:
    accepted: bool
    broker_ref: str | None = None
    reason: str | None = None

    def __post_init__(self) -> None:
        if self.accepted and not (isinstance(self.broker_ref, str) and self.broker_ref):
            raise ValueError("an accepted submission must carry an opaque broker_ref")
        if not self.accepted and self.broker_ref is not None:
            raise ValueError("a rejected submission carries no broker_ref")


class UpdateKind(str, Enum):
    FILL = "FILL"            # one execution of `quantity` shares at `price` (partial or final is derived locally)
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"
    REJECTED = "REJECTED"


@dataclass(frozen=True)
class OrderUpdate:
    broker_ref: str
    kind: UpdateKind
    at: datetime
    quantity: int | None = None
    price: float | None = None
    reason: str | None = None


class BrokerTimeout(Exception):
    """The broker call timed out or its response was lost: the outcome is unknown."""


class BrokerPort(Protocol):
    def submit_entry(self, request: EntryOrderRequest) -> SubmitResult:
        """Send the entry order once. May raise BrokerTimeout (or any error): the core records UNKNOWN."""
        ...


class SubmissionGuard(Protocol):
    def allows_submission(self, record: ExecutionRecord, now: datetime) -> bool:
        """LX-01.5: True only if now is before the broker's on-open acceptance cutoff for D+1 AND the broker would
        route the order to D+1. Broker-specific; no implementation is provided."""
        ...
