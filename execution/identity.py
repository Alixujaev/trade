"""execution/identity.py: signal_id and execution_key (OIM-01 `identity_and_idempotency`, DEFINED).

- signal_id = signals.payload.compute_signal_id(symbol, setup_type='breakout_retest', entry_ts=D.isoformat(),
  mode='SWING') -- the existing formula, reused unchanged; entry price is deliberately not part of it.
- execution_key = (contract_id, strategy spec_id 'breakout-retest-strategy-v1', signal_id).

`contract_id` is the execution contract's own identity from the canonical JSON
(`contract_identity.contract_id` = 'breakout-retest-live-execution-boundary-v1'). It is NOT a broker instrument or
contract identifier, and the broker-side order-id mapping stays LX-07 (OPEN). No random component.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from signals.payload import compute_signal_id

CONTRACT_ID = "breakout-retest-live-execution-boundary-v1"
SPEC_ID = "breakout-retest-strategy-v1"
SETUP_TYPE = "breakout_retest"
SIGNAL_MODE = "SWING"
_SEP = "|"


def breakout_retest_signal_id(symbol: str, session: date) -> str:
    if not isinstance(symbol, str) or not symbol or symbol != symbol.strip() or _SEP in symbol:
        raise ValueError(f"invalid symbol {symbol!r}")
    if not isinstance(session, date):
        raise TypeError("session must be a datetime.date (XNYS session D)")
    return compute_signal_id(symbol=symbol, setup_type=SETUP_TYPE, entry_ts=session.isoformat(), mode=SIGNAL_MODE)


@dataclass(frozen=True)
class ExecutionKey:
    contract_id: str
    spec_id: str
    signal_id: str

    def __post_init__(self) -> None:
        for name in ("contract_id", "spec_id", "signal_id"):
            v = getattr(self, name)
            if not isinstance(v, str) or not v or _SEP in v:
                raise ValueError(f"invalid execution_key component {name}={v!r}")

    def as_str(self) -> str:
        return _SEP.join((self.contract_id, self.spec_id, self.signal_id))

    @classmethod
    def parse(cls, s: str) -> "ExecutionKey":
        parts = s.split(_SEP)
        if len(parts) != 3:
            raise ValueError(f"malformed execution_key {s!r}")
        return cls(*parts)


def execution_key_for(symbol: str, session: date) -> ExecutionKey:
    return ExecutionKey(CONTRACT_ID, SPEC_ID, breakout_retest_signal_id(symbol, session))
