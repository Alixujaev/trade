"""execution/fake_broker.py: deterministic in-memory test double for execution.broker.BrokerPort.

Not a market simulator and not a model of any real broker: no network, no clock, no randomness, no broker-specific
status semantics. Scenarios exist only to drive the OIM-01 state machine:

ACCEPT       accepted; no further events
REJECT       rejected at submission
TIMEOUT      submit raises BrokerTimeout (outcome unknown to the caller)
PARTIAL_FILL accepted; one FILL event for `partial_quantity` (< ordered quantity)
FULL_FILL    accepted; one FILL event for the whole ordered quantity
CANCEL       accepted; one CANCELLED event
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum

from execution.broker import BrokerTimeout, EntryOrderRequest, OrderUpdate, SubmitResult, UpdateKind


class Scenario(str, Enum):
    ACCEPT = "ACCEPT"
    REJECT = "REJECT"
    TIMEOUT = "TIMEOUT"
    PARTIAL_FILL = "PARTIAL_FILL"
    FULL_FILL = "FULL_FILL"
    CANCEL = "CANCEL"


FIXED_EVENT_TIME = datetime(2000, 1, 3, 15, 0, tzinfo=timezone.utc)


class FakeBroker:
    def __init__(self, scenario: Scenario, *, fill_price: float = 100.0, partial_quantity: int = 1,
                 event_time: datetime = FIXED_EVENT_TIME) -> None:
        self.scenario = Scenario(scenario)
        self.fill_price, self.partial_quantity, self.event_time = fill_price, partial_quantity, event_time
        self.submissions: list[EntryOrderRequest] = []
        self._orders: dict[str, EntryOrderRequest] = {}

    def submit_entry(self, request: EntryOrderRequest) -> SubmitResult:
        self.submissions.append(request)
        if self.scenario is Scenario.TIMEOUT:
            raise BrokerTimeout("fake timeout")
        if self.scenario is Scenario.REJECT:
            return SubmitResult(accepted=False, reason="fake reject")
        ref = f"FAKE-{len(self.submissions)}"
        self._orders[ref] = request
        return SubmitResult(accepted=True, broker_ref=ref)

    def updates_for(self, broker_ref: str) -> list[OrderUpdate]:
        req = self._orders[broker_ref]
        t = self.event_time
        if self.scenario is Scenario.FULL_FILL:
            return [OrderUpdate(broker_ref, UpdateKind.FILL, t, quantity=req.quantity, price=self.fill_price)]
        if self.scenario is Scenario.PARTIAL_FILL:
            if not 0 < self.partial_quantity < req.quantity:
                raise ValueError("partial_quantity must be smaller than the ordered quantity")
            return [OrderUpdate(broker_ref, UpdateKind.FILL, t, quantity=self.partial_quantity, price=self.fill_price)]
        if self.scenario is Scenario.CANCEL:
            return [OrderUpdate(broker_ref, UpdateKind.CANCELLED, t, reason="fake cancel")]
        return []
