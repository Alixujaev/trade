"""execution/record.py: the canonical execution record (one per execution_key; immutable).

Fields are the minimum the frozen contracts require:
- identity: execution_key (contract_id, spec_id, signal_id), symbol, session D, target_session D+1
  (LX-01.3: fixed when the signal is recorded, never changes);
- price_semantics.must_record_per_trade: signal_price, stop_price, target_price (from the signal at T1, never
  recomputed), fill price(s) / quantities / times;
- time_boundary: detected_at (T_detect);
- lifecycle: state plus the full, append-only state history (timestamps);
- intended_quantity: whole shares (broker policy fractional_shares: FROZEN; never rounded here);
- broker_ref: opaque broker reference once one exists (its mapping is LX-07, OPEN);
- terminal_reason: why a terminal state was reached.
order_price is not stored: LX-01 freezes a MARKET order, which has no order price.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date, datetime, timezone
import math
from typing import Any

from execution.identity import ExecutionKey, execution_key_for
from execution.states import INITIAL_STATE, ExecState, check_transition

SCHEMA = "breakout-retest-execution-record/1"


class InconsistentExecutionState(RuntimeError):
    """HALT_FAIL_CLOSED: stored or reported state contradicts the contract; operator action required."""


def iso_utc(t: datetime) -> str:
    if not isinstance(t, datetime) or t.tzinfo is None or t.utcoffset() is None:
        raise ValueError("timestamps must be timezone-aware datetimes")
    return t.astimezone(timezone.utc).isoformat()


def parse_utc(s: str) -> datetime:
    t = datetime.fromisoformat(s)
    if t.tzinfo is None:
        raise ValueError(f"naive timestamp {s!r}")
    return t


def whole_shares(q: Any) -> int:
    """Validate a whole-share quantity; anything else (float, bool, <= 0) is refused, never rounded."""
    if type(q) is not int or q <= 0:
        raise ValueError(f"quantity must be a positive whole number of shares (int), got {q!r}; no rounding is applied")
    return q


def _price(name: str, v: Any) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0:
        raise ValueError(f"{name} must be a finite positive number, got {v!r}")
    return float(v)


@dataclass(frozen=True)
class Fill:
    quantity: int
    price: float
    at: str  # ISO-8601 UTC, as reported

    def __post_init__(self) -> None:
        whole_shares(self.quantity)
        _price("fill price", self.price)
        parse_utc(self.at)


@dataclass(frozen=True)
class StateChange:
    state: ExecState
    at: str
    note: str | None = None


@dataclass(frozen=True)
class ExecutionRecord:
    execution_key: ExecutionKey
    symbol: str
    session: str          # D, ISO date
    target_session: str   # D+1, ISO date
    signal_price: float
    stop_price: float
    target_price: float
    detected_at: str      # T_detect
    state: ExecState
    history: tuple[StateChange, ...]
    intended_quantity: int | None = None
    broker_ref: str | None = None
    fills: tuple[Fill, ...] = field(default_factory=tuple)
    terminal_reason: str | None = None

    # ---------------------------------------------------------------- invariants
    def __post_init__(self) -> None:
        if self.execution_key != execution_key_for(self.symbol, date.fromisoformat(self.session)):
            raise InconsistentExecutionState("execution_key does not match (symbol, session)")
        for n in ("signal_price", "stop_price", "target_price"):
            _price(n, getattr(self, n))
        parse_utc(self.detected_at)
        if not self.history or self.history[0].state is not INITIAL_STATE:
            raise InconsistentExecutionState("history must start at SIGNAL_DETECTED")
        for a, b in zip(self.history, self.history[1:]):
            try:
                check_transition(a.state, b.state)
            except Exception as e:
                raise InconsistentExecutionState(f"history contains a non-canonical transition: {e}") from None
        if self.history[-1].state is not self.state:
            raise InconsistentExecutionState("state does not match the last history entry")
        if self.intended_quantity is not None:
            whole_shares(self.intended_quantity)
        if self.filled_quantity and self.intended_quantity is None:
            raise InconsistentExecutionState("fills without an intended quantity")
        if self.intended_quantity is not None and self.filled_quantity > self.intended_quantity:
            raise InconsistentExecutionState("filled quantity exceeds the intended quantity")
        if self.state is ExecState.FILLED and self.filled_quantity != self.intended_quantity:
            raise InconsistentExecutionState("FILLED requires filled quantity == intended quantity")
        if self.state is ExecState.PARTIALLY_FILLED and not 0 < self.filled_quantity < (self.intended_quantity or 0):
            raise InconsistentExecutionState("PARTIALLY_FILLED requires 0 < filled < intended")

    @property
    def filled_quantity(self) -> int:
        return sum(f.quantity for f in self.fills)

    # ---------------------------------------------------------------- pure updates
    def advance(self, to: ExecState, at: datetime, note: str | None = None, **changes: Any) -> "ExecutionRecord":
        """New record in state `to`; raises InvalidTransition for any non-canonical move."""
        check_transition(self.state, to)
        hist = self.history + (StateChange(to, iso_utc(at), note),)
        return replace(self, state=to, history=hist, **changes)

    def with_fill(self, fill: Fill) -> "ExecutionRecord":
        """Record one more reported fill without a state change (only while PARTIALLY_FILLED)."""
        if self.state is not ExecState.PARTIALLY_FILLED:
            raise InconsistentExecutionState(f"cannot add a fill in state {self.state.value} without a transition")
        return replace(self, fills=self.fills + (fill,))

    # ---------------------------------------------------------------- serialisation
    def to_dict(self) -> dict:
        return {
            "schema": SCHEMA,
            "execution_key": {"contract_id": self.execution_key.contract_id, "spec_id": self.execution_key.spec_id,
                              "signal_id": self.execution_key.signal_id},
            "symbol": self.symbol, "session": self.session, "target_session": self.target_session,
            "signal_price": self.signal_price, "stop_price": self.stop_price, "target_price": self.target_price,
            "detected_at": self.detected_at, "state": self.state.value,
            "history": [{"state": h.state.value, "at": h.at, "note": h.note} for h in self.history],
            "intended_quantity": self.intended_quantity, "broker_ref": self.broker_ref,
            "fills": [{"quantity": f.quantity, "price": f.price, "at": f.at} for f in self.fills],
            "terminal_reason": self.terminal_reason,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "ExecutionRecord":
        expected = {"schema", "execution_key", "symbol", "session", "target_session", "signal_price", "stop_price",
                    "target_price", "detected_at", "state", "history", "intended_quantity", "broker_ref", "fills",
                    "terminal_reason"}
        if not isinstance(d, dict) or set(d) != expected or d["schema"] != SCHEMA:
            raise InconsistentExecutionState("execution record has an unexpected shape or schema")
        try:
            k = d["execution_key"]
            return cls(
                execution_key=ExecutionKey(k["contract_id"], k["spec_id"], k["signal_id"]),
                symbol=d["symbol"], session=d["session"], target_session=d["target_session"],
                signal_price=d["signal_price"], stop_price=d["stop_price"], target_price=d["target_price"],
                detected_at=d["detected_at"], state=ExecState(d["state"]),
                history=tuple(StateChange(ExecState(h["state"]), h["at"], h["note"]) for h in d["history"]),
                intended_quantity=d["intended_quantity"], broker_ref=d["broker_ref"],
                fills=tuple(Fill(f["quantity"], f["price"], f["at"]) for f in d["fills"]),
                terminal_reason=d["terminal_reason"],
            )
        except InconsistentExecutionState:
            raise
        except Exception as e:  # any malformed field: fail closed
            raise InconsistentExecutionState(f"malformed execution record: {type(e).__name__}: {e}") from None
