"""execution/core.py: commit points A / B / C and the broker-independent lifecycle (OIM-01 + LX-01).

Commit points (OIM-01 state_model / restart_contract), each a durable atomic store write:
- A  record_signal():  SIGNAL_DETECTED is written before any order action. Re-detection is a NOOP
                       (DUPLICATE_SIGNAL); a re-detection with different signal values is HALT_FAIL_CLOSED.
- B  submit_entry():   ORDER_SUBMISSION_PENDING (with the whole-share quantity) is written before any broker call.
                       ORDER_SUBMITTED is then written immediately before the call is issued.
- C  submit_entry():   ORDER_ACKNOWLEDGED (with the opaque broker_ref) is written once the broker accepts.
A broker timeout or any error from the call -> ORDER_SUBMISSION_UNKNOWN, never a resubmission.

Restart: a key that already left SIGNAL_DETECTED can never be submitted again (ResubmissionForbidden).
needs_reconciliation() lists the records that the restart contract says must be reconciled with the broker before
any further action; reconciliation itself is LX-07 / LX-08 (OPEN) and is not implemented.

LX-01 rules enforced here (broker-independent): the signal is valid only for the D+1 opening auction, so once the
D+1 regular open has occurred, or the injected SubmissionGuard (broker cutoff / routing) says no, the signal becomes
SIGNAL_EXPIRED and no broker call is made. Nothing is evaluated before T1 (official close of D).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum
from typing import Callable

from execution import calendar as xcal
from execution.broker import BrokerPort, EntryOrderRequest, OrderUpdate, SubmissionGuard, UpdateKind
from execution.identity import ExecutionKey, execution_key_for
from execution.record import (ExecutionRecord, Fill, InconsistentExecutionState, StateChange, iso_utc,
                              whole_shares)
from execution.states import (RECONCILE_BEFORE_ANY_ACTION, RECONCILE_ORDER_STATUS, ExecState)
from execution.store import ExecutionStore

S = ExecState

# frozen portfolio skip reasons (strategy spec portfolio_constraints.skip_reasons; OIM-01 SIGNAL_NOT_ADMITTED)
ADMISSION_SKIP_REASONS = frozenset({"equity<=0", "symbol_already_open", "max_concurrent", "degenerate_setup",
                                    "portfolio_risk_cap", "insufficient_capital"})


class NotReady(RuntimeError):
    """RETRYABLE: before T1 of session D; nothing written."""


class ResubmissionForbidden(RuntimeError):
    """At most one entry order per execution_key, ever: this key already left SIGNAL_DETECTED."""


class SignalOutcome(str, Enum):
    NEW = "NEW"
    DUPLICATE_SIGNAL = "DUPLICATE_SIGNAL"   # NOOP


@dataclass(frozen=True)
class DetectedSignal:
    symbol: str
    session: date          # D
    signal_price: float    # close[D] = TradeSetup.entry_price
    stop_price: float
    target_price: float
    detected_at: datetime  # T_detect


class ExecutionCore:
    def __init__(self, store: ExecutionStore, *, broker: BrokerPort, guard: SubmissionGuard,
                 clock: Callable[[], datetime]) -> None:
        self.store, self.broker, self.guard, self.clock = store, broker, guard, clock

    # ---------------------------------------------------------------- commit point A
    def record_signal(self, sig: DetectedSignal) -> tuple[SignalOutcome, ExecutionRecord]:
        key = execution_key_for(sig.symbol, sig.session)
        existing = self.store.get(key)
        if existing is not None:
            if (existing.signal_price, existing.stop_price, existing.target_price) != \
                    (float(sig.signal_price), float(sig.stop_price), float(sig.target_price)):
                raise InconsistentExecutionState(f"re-detection of {key.as_str()} does not reproduce the recorded signal")
            return SignalOutcome.DUPLICATE_SIGNAL, existing
        t1 = xcal.session_close(sig.session)             # raises NotASession on a holiday / weekend
        if sig.detected_at < t1:
            raise NotReady(f"T_detect {sig.detected_at.isoformat()} is before T1 {t1.isoformat()}")
        at = iso_utc(sig.detected_at)
        rec = ExecutionRecord(
            execution_key=key, symbol=sig.symbol, session=sig.session.isoformat(),
            target_session=xcal.next_session(sig.session).isoformat(),
            signal_price=float(sig.signal_price), stop_price=float(sig.stop_price),
            target_price=float(sig.target_price), detected_at=at, state=S.SIGNAL_DETECTED,
            history=(StateChange(S.SIGNAL_DETECTED, at, None),),
        )
        self.store.insert(rec)
        return SignalOutcome.NEW, rec

    # ---------------------------------------------------------------- terminal outcomes of a detected signal
    def mark_not_admitted(self, key: ExecutionKey, reason: str) -> ExecutionRecord:
        if reason not in ADMISSION_SKIP_REASONS:
            raise ValueError(f"{reason!r} is not a frozen portfolio skip reason")
        return self._advance(key, S.SIGNAL_NOT_ADMITTED, reason, terminal_reason=reason)

    def expire_signal(self, key: ExecutionKey, reason: str) -> ExecutionRecord:
        return self._advance(key, S.SIGNAL_EXPIRED, reason, terminal_reason=reason)

    # ---------------------------------------------------------------- commit points B and C
    def submit_entry(self, key: ExecutionKey, quantity: int) -> ExecutionRecord:
        rec = self._get(key)
        if rec.state is not S.SIGNAL_DETECTED:
            raise ResubmissionForbidden(f"{key.as_str()} is in {rec.state.value}; one entry order per key, ever")
        whole_shares(quantity)
        now = self.clock()
        d1_open = xcal.session_open(date.fromisoformat(rec.target_session))
        if now >= d1_open:
            return self.expire_signal(key, "LX-01: D+1 open has occurred; no broker call made")
        if not self.guard.allows_submission(rec, now):
            return self.expire_signal(key, "LX-01 local guard: outside the D+1 on-open window; no broker call made")

        rec = self._advance(key, S.ORDER_SUBMISSION_PENDING, "commit point B", intended_quantity=quantity)
        request = EntryOrderRequest(execution_key=key, symbol=rec.symbol, quantity=quantity,
                                    target_session=rec.target_session)
        rec = self._advance(key, S.ORDER_SUBMITTED, "broker call issued")
        try:
            result = self.broker.submit_entry(request)
        except Exception as e:  # timeout, lost response or any error: outcome unknown, never resubmit
            return self._advance(key, S.ORDER_SUBMISSION_UNKNOWN, f"{type(e).__name__}")
        if result.accepted:
            return self._advance(key, S.ORDER_ACKNOWLEDGED, "commit point C", broker_ref=result.broker_ref)
        return self._advance(key, S.REJECTED, result.reason, terminal_reason=result.reason or "rejected")

    # ---------------------------------------------------------------- broker-reported order events
    def apply_update(self, key: ExecutionKey, upd: OrderUpdate) -> ExecutionRecord:
        rec = self._get(key)
        if rec.broker_ref is None or upd.broker_ref != rec.broker_ref:
            raise InconsistentExecutionState(f"order update for {upd.broker_ref!r} does not match {key.as_str()}")
        if upd.kind is UpdateKind.FILL:
            fill = Fill(quantity=upd.quantity, price=upd.price, at=iso_utc(upd.at))
            total = rec.filled_quantity + fill.quantity
            if total > rec.intended_quantity:
                raise InconsistentExecutionState("reported fills exceed the intended quantity")
            if total == rec.intended_quantity:
                return self._advance(key, S.FILLED, None, at=upd.at, fills=rec.fills + (fill,))
            if rec.state is S.PARTIALLY_FILLED:
                new = rec.with_fill(fill)
                self.store.update(new)
                return new
            return self._advance(key, S.PARTIALLY_FILLED, None, at=upd.at, fills=rec.fills + (fill,))
        to = {UpdateKind.CANCELLED: S.CANCELLED, UpdateKind.EXPIRED: S.EXPIRED, UpdateKind.REJECTED: S.REJECTED}[upd.kind]
        return self._advance(key, to, upd.reason, at=upd.at, terminal_reason=upd.reason or upd.kind.value)

    # ---------------------------------------------------------------- restart
    def needs_reconciliation(self) -> list[ExecutionRecord]:
        """Records the restart contract requires to be reconciled with the broker before any further action."""
        return [r for r in self.store.all() if r.state in RECONCILE_BEFORE_ANY_ACTION | RECONCILE_ORDER_STATUS]

    # ---------------------------------------------------------------- helpers
    def _get(self, key: ExecutionKey) -> ExecutionRecord:
        rec = self.store.get(key)
        if rec is None:
            raise KeyError(key.as_str())
        return rec

    def _advance(self, key: ExecutionKey, to: ExecState, note: str | None, *, at: datetime | None = None,
                 **changes) -> ExecutionRecord:
        new = self._get(key).advance(to, at or self.clock(), note, **changes)   # InvalidTransition -> nothing written
        self.store.update(new)
        return new
