"""tests/test_execution_core_v1.py: broker-independent execution core (identity, store, state machine, commit points
A/B/C, fake broker). Offline: sockets are blocked; no broker, no market data, no strategy run.
Dates are 2025 sessions on the real XNYS calendar; symbols are synthetic.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
import itertools
import json
from pathlib import Path
import socket

import pytest

from execution import calendar as xcal
from execution.broker import EntryOrderRequest, OrderUpdate, UpdateKind
from execution.core import (DetectedSignal, ExecutionCore, NotReady, ResubmissionForbidden, SignalOutcome)
from execution.fake_broker import FakeBroker, Scenario
from execution.identity import (CONTRACT_ID, SPEC_ID, ExecutionKey, breakout_retest_signal_id, execution_key_for)
from execution.record import ExecutionRecord, InconsistentExecutionState, StateChange
from execution.states import TERMINAL, TRANSITIONS, ExecState, InvalidTransition, check_transition
from execution.store import STORE_FILE, DuplicateExecutionKey, ExecutionStore, ExecutionStoreLocked
from signals.payload import compute_signal_id

S = ExecState
UTC = timezone.utc
D = date(2025, 7, 2)                                   # Wednesday; D+1 = 2025-07-03 (early close day)
T_DETECT = datetime(2025, 7, 2, 21, 0, tzinfo=UTC)     # after T1 = 20:00 UTC (16:00 EDT)
T_SUBMIT = datetime(2025, 7, 3, 1, 0, tzinfo=UTC)      # evening of D, before the D+1 open (13:30 UTC)
SYM = "XYZ"
KEY = execution_key_for(SYM, D)


def _blocked(*_a, **_k):
    raise RuntimeError("network blocked in test")


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    for name in ("connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, name, _blocked)
    monkeypatch.setattr(socket, "create_connection", _blocked)


class Guard:
    def __init__(self, allow: bool = True) -> None:
        self.allow, self.calls = allow, 0

    def allows_submission(self, record, now) -> bool:
        self.calls += 1
        return self.allow


class _Crash(BaseException):
    """Simulated process death (not an Exception, so the core cannot turn it into a state)."""


def _sig(symbol=SYM, session=D, price=50.0, detected_at=T_DETECT) -> DetectedSignal:
    return DetectedSignal(symbol, session, price, 45.0, 60.0, detected_at)


def _core(store, broker=None, guard=None, now=T_SUBMIT) -> ExecutionCore:
    return ExecutionCore(store, broker=broker or FakeBroker(Scenario.ACCEPT), guard=guard or Guard(),
                         clock=lambda: now)


def _reload(root) -> ExecutionRecord | None:
    with ExecutionStore(root) as st:
        return st.get(KEY)


# ================================================================== identity

def test_signal_id_reuses_existing_formula():
    assert breakout_retest_signal_id(SYM, D) == compute_signal_id(
        symbol=SYM, setup_type="breakout_retest", entry_ts="2025-07-02", mode="SWING")


def test_execution_key_deterministic_and_distinct():
    assert execution_key_for(SYM, D) == execution_key_for(SYM, D)
    assert execution_key_for(SYM, D).as_str() == execution_key_for(SYM, D).as_str()
    assert KEY.contract_id == CONTRACT_ID == "breakout-retest-live-execution-boundary-v1"
    assert KEY.spec_id == SPEC_ID == "breakout-retest-strategy-v1"
    assert execution_key_for("ABC", D) != KEY
    assert execution_key_for(SYM, date(2025, 7, 1)) != KEY
    assert ExecutionKey.parse(KEY.as_str()) == KEY


@pytest.mark.parametrize("bad", ["", " XYZ", "A|B", None])
def test_invalid_symbol_refused(bad):
    with pytest.raises((ValueError, TypeError)):
        execution_key_for(bad, D)


def test_d_plus_1_uses_xnys_calendar():
    assert xcal.next_session(date(2025, 7, 3)) == date(2025, 7, 7)       # July 4 holiday + weekend skipped
    assert xcal.next_session(D) == date(2025, 7, 3)
    with pytest.raises(xcal.NotASession):
        xcal.next_session(date(2025, 7, 4))


# ================================================================== state machine

VALID = [(a, b) for a, bs in TRANSITIONS.items() for b in sorted(bs)]
INVALID = [(a, b) for a, b in itertools.product(S, S) if (a, b) not in VALID]


@pytest.mark.parametrize("src,dst", VALID, ids=lambda s: s.value)
def test_every_canonical_transition_allowed(src, dst):
    check_transition(src, dst)


@pytest.mark.parametrize("src,dst", INVALID, ids=lambda s: s.value)
def test_every_other_transition_refused(src, dst):
    with pytest.raises(InvalidTransition):
        check_transition(src, dst)


def test_terminal_states_have_no_exits():
    assert TERMINAL == {S.SIGNAL_NOT_ADMITTED, S.SIGNAL_EXPIRED, S.FILLED, S.REJECTED, S.CANCELLED, S.EXPIRED}
    for t in TERMINAL:
        assert t not in TRANSITIONS
        for dst in S:
            with pytest.raises(InvalidTransition):
                check_transition(t, dst)


def test_invalid_transition_writes_nothing(tmp_path):
    with ExecutionStore(tmp_path) as st:
        core = _core(st)
        core.record_signal(_sig())
        before = (tmp_path / STORE_FILE).read_bytes()
        rec = st.get(KEY)
        with pytest.raises(InvalidTransition):
            rec.advance(S.FILLED, T_SUBMIT)
        with pytest.raises(InvalidTransition):
            core._advance(KEY, S.ORDER_ACKNOWLEDGED, None)
        assert (tmp_path / STORE_FILE).read_bytes() == before
        assert st.get(KEY).state is S.SIGNAL_DETECTED


# ================================================================== store

def test_store_create_persist_reload(tmp_path):
    with ExecutionStore(tmp_path) as st:
        out, rec = _core(st).record_signal(_sig())
    assert out is SignalOutcome.NEW
    again = _reload(tmp_path)
    assert again == rec and again.state is S.SIGNAL_DETECTED
    assert again.target_session == "2025-07-03" and again.detected_at == T_DETECT.isoformat()


def test_store_rejects_duplicate_key(tmp_path):
    with ExecutionStore(tmp_path) as st:
        _, rec = _core(st).record_signal(_sig())
        with pytest.raises(DuplicateExecutionKey):
            st.insert(rec)


def test_store_has_no_expiry_or_delete(tmp_path):
    assert not any(hasattr(ExecutionStore, n) for n in ("cleanup", "delete", "remove", "expire", "purge", "is_new"))
    with ExecutionStore(tmp_path) as st:
        _core(st).record_signal(_sig())
    far_future = datetime(2099, 1, 1, tzinfo=UTC)
    with ExecutionStore(tmp_path) as st:
        out, _ = _core(st, now=far_future).record_signal(_sig())
        assert out is SignalOutcome.DUPLICATE_SIGNAL and st.get(KEY) is not None


def test_store_lock_is_exclusive_and_not_reclaimed(tmp_path):
    with ExecutionStore(tmp_path):
        with pytest.raises(ExecutionStoreLocked):
            ExecutionStore(tmp_path).__enter__()
    (tmp_path / "executions.lock").write_text("stale")
    with pytest.raises(ExecutionStoreLocked):
        ExecutionStore(tmp_path).__enter__()


def test_store_requires_lock(tmp_path):
    with pytest.raises(RuntimeError):
        ExecutionStore(tmp_path).get(KEY)


def _seed(tmp_path) -> dict:
    with ExecutionStore(tmp_path) as st:
        _core(st).record_signal(_sig())
    return json.loads((tmp_path / STORE_FILE).read_text(encoding="utf-8"))


@pytest.mark.parametrize("damage", ["garbage", "truncated", "price_edit", "schema", "bad_history", "wrong_key"])
def test_corrupted_store_fails_closed(tmp_path, damage):
    import hashlib
    from execution.store import _canonical
    doc = _seed(tmp_path)
    p = tmp_path / STORE_FILE
    rec = doc["records"][KEY.as_str()]
    if damage == "garbage":
        p.write_bytes(b"\x00not json")
    elif damage == "truncated":
        p.write_bytes(p.read_bytes()[:40])
    else:
        rehash = True
        if damage == "price_edit":           # tampered without recomputing the content hash
            rec["signal_price"] = 51.0
            rehash = False
        elif damage == "schema":
            doc["schema"] = "other/1"
        elif damage == "bad_history":        # internally consistent hash, but a non-canonical transition
            rec["history"].append({"state": "FILLED", "at": T_SUBMIT.isoformat(), "note": None})
            rec["state"] = "FILLED"
        elif damage == "wrong_key":
            doc["records"] = {KEY.as_str().replace(KEY.signal_id, "0" * 16): rec}
        if rehash:
            doc["records_sha256"] = hashlib.sha256(_canonical(doc["records"])).hexdigest()
        p.write_bytes(_canonical(doc))
    with pytest.raises(InconsistentExecutionState):
        ExecutionStore(tmp_path).__enter__()
    assert not (tmp_path / "executions.lock").exists()     # lock released when loading fails


def test_store_update_cannot_rewrite_identity_or_history(tmp_path):
    with ExecutionStore(tmp_path) as st:
        _, rec = _core(st).record_signal(_sig())
        from dataclasses import replace
        with pytest.raises(InconsistentExecutionState):
            st.update(replace(rec, signal_price=99.0))
        skipped = rec.advance(S.ORDER_SUBMISSION_PENDING, T_SUBMIT, intended_quantity=2) \
                     .advance(S.ORDER_SUBMITTED, T_SUBMIT)
        with pytest.raises(InconsistentExecutionState):
            st.update(skipped)                 # two transitions in one write
        assert st.get(KEY) == rec


# ================================================================== commit point A

def test_signal_before_t1_not_ready_nothing_written(tmp_path):
    with ExecutionStore(tmp_path) as st:
        with pytest.raises(NotReady):
            _core(st).record_signal(_sig(detected_at=datetime(2025, 7, 2, 19, 59, tzinfo=UTC)))
        assert st.all() == []
    assert not (tmp_path / STORE_FILE).exists()


def test_signal_on_holiday_refused(tmp_path):
    with ExecutionStore(tmp_path) as st:
        with pytest.raises(xcal.NotASession):
            _core(st).record_signal(_sig(session=date(2025, 7, 4)))


def test_redetection_is_noop_and_divergence_halts(tmp_path):
    with ExecutionStore(tmp_path) as st:
        core = _core(st)
        _, first = core.record_signal(_sig())
        out, again = core.record_signal(_sig())
        assert out is SignalOutcome.DUPLICATE_SIGNAL and again == first
        with pytest.raises(InconsistentExecutionState):
            core.record_signal(_sig(price=50.5))


def test_not_admitted_requires_frozen_reason(tmp_path):
    with ExecutionStore(tmp_path) as st:
        core = _core(st)
        core.record_signal(_sig())
        with pytest.raises(ValueError):
            core.mark_not_admitted(KEY, "made_up_reason")
        rec = core.mark_not_admitted(KEY, "max_concurrent")
        assert rec.state is S.SIGNAL_NOT_ADMITTED and rec.terminal_reason == "max_concurrent"
        with pytest.raises(ResubmissionForbidden):
            core.submit_entry(KEY, 1)


# ================================================================== commit points B / C, guards, quantities

def test_happy_path_writes_a_b_submitted_c_in_order(tmp_path):
    broker = FakeBroker(Scenario.ACCEPT)
    with ExecutionStore(tmp_path) as st:
        core = _core(st, broker)
        core.record_signal(_sig())
        rec = core.submit_entry(KEY, 3)
    assert [h.state for h in rec.history] == [S.SIGNAL_DETECTED, S.ORDER_SUBMISSION_PENDING, S.ORDER_SUBMITTED,
                                              S.ORDER_ACKNOWLEDGED]
    assert rec.intended_quantity == 3 and rec.broker_ref == "FAKE-1"
    req = broker.submissions[0]
    assert (req.side, req.order_type, req.time_in_force, req.extended_hours, req.target_session) == \
           ("BUY", "MARKET", "AT_THE_OPENING", False, "2025-07-03")
    assert _reload(tmp_path) == rec


@pytest.mark.parametrize("qty", [1.5, 2.0, 0, -1, True, "1"])
def test_quantity_must_be_whole_shares_never_rounded(tmp_path, qty):
    broker = FakeBroker(Scenario.ACCEPT)
    with ExecutionStore(tmp_path) as st:
        core = _core(st, broker)
        core.record_signal(_sig())
        with pytest.raises(ValueError):
            core.submit_entry(KEY, qty)
        assert st.get(KEY).state is S.SIGNAL_DETECTED and broker.submissions == []


def test_guard_refusal_expires_without_broker_call(tmp_path):
    broker, guard = FakeBroker(Scenario.ACCEPT), Guard(allow=False)
    with ExecutionStore(tmp_path) as st:
        core = _core(st, broker, guard)
        core.record_signal(_sig())
        rec = core.submit_entry(KEY, 1)
    assert rec.state is S.SIGNAL_EXPIRED and guard.calls == 1 and broker.submissions == []


def test_after_d1_open_expires_without_guard_or_broker(tmp_path):
    broker, guard = FakeBroker(Scenario.ACCEPT), Guard()
    with ExecutionStore(tmp_path) as st:
        core = _core(st, broker, guard, now=datetime(2025, 7, 3, 13, 30, tzinfo=UTC))
        core.record_signal(_sig())
        rec = core.submit_entry(KEY, 1)
    assert rec.state is S.SIGNAL_EXPIRED and guard.calls == 0 and broker.submissions == []
    with ExecutionStore(tmp_path) as st:
        with pytest.raises(ResubmissionForbidden):     # never re-targeted to D+2
            _core(st, broker).submit_entry(KEY, 1)


def test_entry_request_cannot_express_a_fallback_order():
    for kw in ({"order_type": "LIMIT"}, {"time_in_force": "DAY"}, {"time_in_force": "GTC"},
               {"extended_hours": True}, {"side": "SELL"}):
        with pytest.raises(ValueError):
            EntryOrderRequest(KEY, SYM, 1, "2025-07-03", **kw)


# ================================================================== restart / crash around commit points

def _crash_on_state(store: ExecutionStore, state: ExecState, monkeypatch):
    real = store.update

    def update(rec):
        if rec.state is state:
            raise _Crash()
        real(rec)
    monkeypatch.setattr(store, "update", update)


@pytest.mark.parametrize("crash_at,expected", [
    (S.ORDER_SUBMISSION_PENDING, S.SIGNAL_DETECTED),   # crash while writing B: B not durable
    (S.ORDER_SUBMITTED, S.ORDER_SUBMISSION_PENDING),   # crash after B, before the call is issued
    (S.ORDER_ACKNOWLEDGED, S.ORDER_SUBMITTED),         # call made, crash before C is durable
])
def test_restart_after_crash(tmp_path, monkeypatch, crash_at, expected):
    broker = FakeBroker(Scenario.ACCEPT)
    st = ExecutionStore(tmp_path).__enter__()
    core = _core(st, broker)
    core.record_signal(_sig())
    _crash_on_state(st, crash_at, monkeypatch)
    with pytest.raises(_Crash):
        core.submit_entry(KEY, 2)
    st._release()                                        # process died; operator cleared its lock

    calls_before = len(broker.submissions)
    with ExecutionStore(tmp_path) as st2:
        core2 = _core(st2, broker)
        rec = st2.get(KEY)
        assert rec.state is expected
        assert core2.record_signal(_sig())[0] is SignalOutcome.DUPLICATE_SIGNAL
        if expected is S.SIGNAL_DETECTED:                # nothing reached the broker: normal path resumes
            assert calls_before == 0
            assert core2.submit_entry(KEY, 2).state is S.ORDER_ACKNOWLEDGED
            assert len(broker.submissions) == 1
        else:                                            # reconcile first; never resubmit blindly
            assert [r.execution_key for r in core2.needs_reconciliation()] == [KEY]
            with pytest.raises(ResubmissionForbidden):
                core2.submit_entry(KEY, 2)
            assert len(broker.submissions) == calls_before <= 1
    if expected is S.ORDER_SUBMISSION_PENDING:
        assert broker.submissions == [] and _reload(tmp_path).intended_quantity == 2


def test_crash_during_broker_call_leaves_submitted(tmp_path):
    class DyingBroker(FakeBroker):
        def submit_entry(self, request):
            self.submissions.append(request)
            raise _Crash()
    broker = DyingBroker(Scenario.ACCEPT)
    st = ExecutionStore(tmp_path).__enter__()
    _core(st, broker).record_signal(_sig())
    with pytest.raises(_Crash):
        _core(st, broker).submit_entry(KEY, 1)
    st._release()
    with ExecutionStore(tmp_path) as st2:
        assert st2.get(KEY).state is S.ORDER_SUBMITTED
        with pytest.raises(ResubmissionForbidden):
            _core(st2, broker).submit_entry(KEY, 1)
    assert len(broker.submissions) == 1


def test_restart_after_ack_requires_status_reconciliation(tmp_path):
    with ExecutionStore(tmp_path) as st:
        c = _core(st)
        c.record_signal(_sig())
        c.submit_entry(KEY, 1)
    with ExecutionStore(tmp_path) as st:
        c = _core(st)
        assert [r.state for r in c.needs_reconciliation()] == [S.ORDER_ACKNOWLEDGED]
        with pytest.raises(ResubmissionForbidden):
            c.submit_entry(KEY, 1)


# ================================================================== fake broker scenarios through the core

def _run(tmp_path, scenario, qty=3, **kw):
    broker = FakeBroker(scenario, **kw)
    st = ExecutionStore(tmp_path).__enter__()
    core = _core(st, broker)
    core.record_signal(_sig())
    rec = core.submit_entry(KEY, qty)
    if rec.broker_ref:
        for u in broker.updates_for(rec.broker_ref):
            rec = core.apply_update(KEY, u)
    return st, core, broker, rec


def test_scenario_accept(tmp_path):
    st, _, b, rec = _run(tmp_path, Scenario.ACCEPT)
    assert rec.state is S.ORDER_ACKNOWLEDGED and rec.fills == () and len(b.submissions) == 1
    st._release()


def test_scenario_reject(tmp_path):
    st, core, b, rec = _run(tmp_path, Scenario.REJECT)
    assert rec.state is S.REJECTED and rec.terminal_reason == "fake reject" and rec.broker_ref is None
    with pytest.raises(ResubmissionForbidden):
        core.submit_entry(KEY, 3)
    assert len(b.submissions) == 1
    st._release()


def test_scenario_timeout(tmp_path):
    st, core, b, rec = _run(tmp_path, Scenario.TIMEOUT)
    assert rec.state is S.ORDER_SUBMISSION_UNKNOWN and rec.history[-1].note == "BrokerTimeout"
    with pytest.raises(ResubmissionForbidden):
        core.submit_entry(KEY, 3)
    assert len(b.submissions) == 1
    assert [r.execution_key for r in core.needs_reconciliation()] == [KEY]
    for bad in (S.FILLED, S.SIGNAL_EXPIRED, S.ORDER_SUBMISSION_PENDING, S.CANCELLED):  # LX-07 branch not invented
        with pytest.raises(InvalidTransition):
            rec.advance(bad, T_SUBMIT)
    st._release()


def test_scenario_partial_fill(tmp_path):
    st, core, _, rec = _run(tmp_path, Scenario.PARTIAL_FILL, qty=3, partial_quantity=1, fill_price=50.25)
    assert rec.state is S.PARTIALLY_FILLED and rec.filled_quantity == 1 and rec.fills[0].price == 50.25
    rec = core.apply_update(KEY, OrderUpdate(rec.broker_ref, UpdateKind.FILL, T_SUBMIT, quantity=1, price=50.5))
    assert rec.state is S.PARTIALLY_FILLED and rec.filled_quantity == 2
    with pytest.raises(InconsistentExecutionState):      # over-fill fails closed
        core.apply_update(KEY, OrderUpdate(rec.broker_ref, UpdateKind.FILL, T_SUBMIT, quantity=2, price=50.5))
    rec = core.apply_update(KEY, OrderUpdate(rec.broker_ref, UpdateKind.FILL, T_SUBMIT, quantity=1, price=50.5))
    assert rec.state is S.FILLED and rec.filled_quantity == 3
    assert _reload_open(st) == rec
    st._release()


def _reload_open(st):
    return st.get(KEY)


def test_scenario_partial_then_cancel(tmp_path):
    st, core, _, rec = _run(tmp_path, Scenario.PARTIAL_FILL, qty=3, partial_quantity=2)
    rec = core.apply_update(KEY, OrderUpdate(rec.broker_ref, UpdateKind.CANCELLED, T_SUBMIT, reason="x"))
    assert rec.state is S.CANCELLED and rec.filled_quantity == 2
    st._release()


def test_scenario_full_fill(tmp_path):
    st, core, _, rec = _run(tmp_path, Scenario.FULL_FILL, qty=3)
    assert rec.state is S.FILLED and rec.filled_quantity == 3 and len(rec.fills) == 1
    with pytest.raises(InvalidTransition):              # terminal: nothing moves it again
        core.apply_update(KEY, OrderUpdate(rec.broker_ref, UpdateKind.CANCELLED, T_SUBMIT))
    st._release()
    assert _reload(tmp_path).state is S.FILLED


def test_scenario_cancel(tmp_path):
    st, _, _, rec = _run(tmp_path, Scenario.CANCEL)
    assert rec.state is S.CANCELLED and rec.terminal_reason == "fake cancel" and rec.fills == ()
    st._release()


def test_update_for_other_broker_ref_fails_closed(tmp_path):
    st, core, _, rec = _run(tmp_path, Scenario.ACCEPT)
    with pytest.raises(InconsistentExecutionState):
        core.apply_update(KEY, OrderUpdate("FAKE-999", UpdateKind.FILL, T_SUBMIT, quantity=1, price=1.0))
    st._release()


def test_fake_broker_is_deterministic(tmp_path):
    outs = []
    for i in range(2):
        st, _, b, rec = _run(tmp_path / str(i), Scenario.FULL_FILL)
        outs.append((rec.to_dict(), [r for r in b.submissions]))
        st._release()
    assert outs[0] == outs[1]


# ================================================================== no broker / network code in the package

def test_execution_package_has_no_broker_sdk_or_network():
    src = "\n".join(p.read_text(encoding="utf-8") for p in (Path(__file__).resolve().parent.parent / "execution").glob("*.py"))
    for banned in ("ib_insync", "ibapi", "ib_async", "import socket", "requests", "urllib", "http.client", "httpx",
                   "alpaca", "conId", "import uuid", "import random"):
        assert banned not in src, banned
