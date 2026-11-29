"""tests/test_ai_agent_v11_egress.py: AI Agent v1.1 R5 external data boundary and R6 audit metadata.

Contract: docs/specs/ai-agent-v1.1-external-data-contract.md. Offline: sockets are blocked; the provider adapter is a
local fake that records what it would have transmitted. No model, provider, market data or strategy run.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
import hashlib
import inspect
import json
from pathlib import Path
import socket

import pandas as pd
import pytest

from ai_agent import adapter as ad
from ai_agent import audit as au
from ai_agent import egress as eg
from ai_agent.egress import APPROVED_FIELDS, RejectionCode as C
from backtest.v2.forward import lf_sha256
from config.day_universe import FROZEN_DAY_UNIVERSE
from execution import identity as xid
from execution.record import ExecutionRecord, StateChange, iso_utc
from execution.states import ExecState
from execution.store import _canonical
from signals.payload import compute_signal_id
from smc.types import StructureState, TradeSetup

ROOT = Path(__file__).resolve().parents[1]
UTC = timezone.utc
D = date(2025, 7, 2)
SESSION = D.isoformat()
SYM = "AAPL"
T_DETECT = datetime(2025, 7, 2, 21, 0, tzinfo=UTC)
NOW = datetime(2025, 7, 2, 22, 15, 30, tzinfo=UTC)
# Distinctive private values: none of them may ever appear in a payload, an audit record or an error message.
SIGNAL_PRICE, STOP_PRICE, TARGET_PRICE = 187.43, 181.07, 199.95
PRIVATE_STRINGS = ("187.43", "181.07", "199.95", "185.1", "186.9", "73.5", "2.37", "signal_price", "stop_price",
                   "target_price", "BREAKOUT_RETEST@", "score_reasons", "21:00")


def _blocked(*_a, **_k):
    raise RuntimeError("network blocked in test")


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    for name in ("connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, name, _blocked)
    monkeypatch.setattr(socket, "create_connection", _blocked)


def make_record(symbol: str = SYM, day: date = D, state: ExecState = ExecState.SIGNAL_DETECTED) -> ExecutionRecord:
    return ExecutionRecord(
        execution_key=xid.execution_key_for(symbol, day), symbol=symbol, session=day.isoformat(),
        target_session="2025-07-03", signal_price=SIGNAL_PRICE, stop_price=STOP_PRICE, target_price=TARGET_PRICE,
        detected_at=iso_utc(T_DETECT), state=state,
        history=(StateChange(ExecState.SIGNAL_DETECTED, iso_utc(T_DETECT), "detected at 187.43"),))


def make_setup(day: date = D, target_source: str | None = "fallback") -> TradeSetup:
    return TradeSetup(
        entry_ts=pd.Timestamp(day), entry_price=SIGNAL_PRICE, stop_price=STOP_PRICE, target_price=TARGET_PRICE,
        direction=StructureState.BULLISH, entry_index_pos=120, reason="BREAKOUT_RETEST@185.10-186.90", score=73.5,
        score_reasons=("breakout hajm nisbati (2.37x)", "rejalashtirilgan R:R = 2.00"), breakout_index_pos=110,
        retest_index_pos=118, target_source=target_source)


def valid_wire(symbol: str = SYM, session: str = SESSION) -> dict:
    return {
        "contract_id": "ai-agent-v1.1-external-data",
        "schema_version": "ai-agent-external-payload/1",
        "symbol": symbol,
        "session": session,
        "execution_contract_id": "breakout-retest-live-execution-boundary-v1",
        "strategy_spec_id": "breakout-retest-strategy-v1",
        "signal_id": compute_signal_id(symbol=symbol, setup_type="breakout_retest", entry_ts=session, mode="SWING"),
        "strategy_spec_sha256": "81095171fdffdd488cc4c32f50a9efb766edf22fded3a6758dde5158654f3774",
        "setup_type": "breakout_retest",
        "target_source": "fallback",
        "execution_state": "SIGNAL_DETECTED",
        "strategy_status": "CONDITIONALLY_ACCEPTED_FOR_CONTINUED_VALIDATION",
    }


def run_validators(wire, expected_session: str = SESSION) -> eg.ValidatedPayload:
    return eg.validate_non_reversibility(eg.validate_allowlist(wire), expected_session=expected_session)


class FakeAdapter(ad.ExternalProviderAdapter):
    provider_id = "test-provider"

    def __init__(self, request_id: str = "req_test_001", fail: bool = False) -> None:
        self.transmitted: list[bytes] = []
        self.request_id, self.fail = request_id, fail

    def _transmit(self, body: bytes) -> str:
        self.transmitted.append(body)
        if self.fail:
            raise ConnectionError("provider unavailable")
        return self.request_id


class ListSink:
    def __init__(self) -> None:
        self.records: list[au.AuditRecord] = []

    def append(self, record: au.AuditRecord) -> None:
        assert type(record) is au.AuditRecord
        self.records.append(record)


def audit_text(sink: ListSink) -> str:
    return json.dumps([r.to_dict() for r in sink.records])


def assert_no_private_data(text: str) -> None:
    for s in PRIVATE_STRINGS:
        assert s not in text, s
    assert SYM not in text  # the audit identifies the attempt by the opaque execution_key, not the symbol


# =========================================================================== drift: pinned constants vs sources
def test_contract_file_is_pinned():
    assert lf_sha256(ROOT / "docs/specs/ai-agent-v1.1-external-data-contract.md") == eg.CONTRACT_SHA256_LF


def test_constants_match_repository_sources():
    assert eg.SYMBOLS == frozenset(FROZEN_DAY_UNIVERSE)
    assert eg.EXECUTION_STATES == frozenset(s.value for s in ExecState)
    assert (eg.EXECUTION_CONTRACT_ID, eg.STRATEGY_SPEC_ID) == (xid.CONTRACT_ID, xid.SPEC_ID)
    assert (eg.SETUP_TYPE, eg.SIGNAL_MODE) == (xid.SETUP_TYPE, xid.SIGNAL_MODE)
    spec = json.loads((ROOT / "docs/specs/breakout-retest-strategy-v1.json").read_text(encoding="utf-8"))
    assert spec["spec_identity"]["spec_id"] == eg.STRATEGY_SPEC_ID
    assert spec["status"]["strategy_status"] == eg.STRATEGY_STATUS
    assert lf_sha256(ROOT / "docs/specs/breakout-retest-strategy-v1.json") == eg.STRATEGY_SPEC_SHA256
    v1 = json.loads((ROOT / "docs/specs/ai-agent-v1-contract.json").read_text(encoding="utf-8"))
    assert v1["binds_to"]["strategy_spec"]["sha256_lf"] == eg.STRATEGY_SPEC_SHA256


def test_payload_schema_is_exactly_twelve_string_fields():
    fields = [f.name for f in eg.ExternalAdvisoryPayload.__dataclass_fields__.values()]
    assert tuple(fields) == APPROVED_FIELDS and len(fields) == 12
    assert all(f.type == "str" for f in eg.ExternalAdvisoryPayload.__dataclass_fields__.values())
    assert "target_session" not in fields
    assert set(eg.RejectionCode.__members__) == {c.value for c in eg.RejectionCode} and len(eg.RejectionCode) == 17


def test_projection_is_explicit_not_generic():
    src = inspect.getsource(eg.project) + inspect.getsource(eg.ExternalAdvisoryPayload.to_wire)
    for generic in ("to_dict", "asdict", "vars(", "__dict__", "json.dumps", "_canonical", "**"):
        assert generic not in src, generic


# =========================================================================== positive
def test_projection_produces_exact_payload():
    p = eg.project(make_record(), make_setup())
    assert p.to_wire() == valid_wire()


def test_valid_payload_passes_both_validators():
    v = run_validators(valid_wire())
    assert dict(v.fields) == valid_wire()


@pytest.mark.parametrize("symbol", sorted(FROZEN_DAY_UNIVERSE))
def test_every_approved_symbol_is_accepted(symbol):
    run_validators(valid_wire(symbol=symbol))


@pytest.mark.parametrize("state", [s.value for s in ExecState])
def test_every_execution_state_is_accepted(state):
    w = valid_wire()
    w["execution_state"] = state
    run_validators(w)


@pytest.mark.parametrize("source", ["resistance", "fallback"])
def test_every_target_source_is_accepted(source):
    w = valid_wire()
    w["target_source"] = source
    run_validators(w)


def test_canonical_serialization_is_the_repository_encoding():
    c = eg.serialize(run_validators(valid_wire()))
    assert c.body == _canonical(valid_wire())
    assert c.body == json.dumps(valid_wire(), sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                                allow_nan=False).encode("utf-8")
    assert c.sha256 == hashlib.sha256(c.body).hexdigest()
    parsed = json.loads(c.body)
    assert set(parsed) == set(APPROVED_FIELDS) and all(type(v) is str for v in parsed.values())
    assert "187.43" not in repr(c)


def test_successful_adapter_handoff_and_audit():
    adapter, sink = FakeAdapter(), ListSink()
    out = ad.submit_external_advisory(make_record(), make_setup(), adapter=adapter, audit_sink=sink, now=NOW)
    assert out.result is au.ValidationResult.PASSED and out.request_id == "req_test_001"
    assert adapter.transmitted == [_canonical(valid_wire())]
    [rec] = sink.records
    assert rec.to_dict() == {
        "contract_version": eg.CONTRACT_VERSION,
        "schema_version": "ai-agent-external-payload/1",
        "payload_sha256": hashlib.sha256(adapter.transmitted[0]).hexdigest(),
        "validation_result": "PASSED",
        "delivery_result": "SENT",
        "validation_policy_version": "ai-agent-egress-policy/1",
        "timestamp": "2025-07-02T22:15:30+00:00",
        "provider_id": "test-provider",
        "request_id": "req_test_001",
        "rejection_reason": None,
        "execution_key": xid.execution_key_for(SYM, D).as_str(),
    }
    assert_no_private_data(audit_text(sink))
    body = adapter.transmitted[0].decode()
    for s in PRIVATE_STRINGS[:8] + ("BREAKOUT_RETEST@", "2025-07-03", "21:00"):
        assert s not in body


# =========================================================================== negative: allowlist / non-reversibility
def mutated(**changes):
    w = valid_wire()
    for k, v in changes.items():
        if v is _DELETE:
            del w[k]
        else:
            w[k] = v
    return w


_DELETE = object()

NEGATIVE = [
    # structure
    ("missing field", mutated(symbol=_DELETE), C.E_MISSING_FIELD, "symbol"),
    ("extra innocuous field", mutated(trend_state="UP"), C.E_UNKNOWN_FIELD, "<unlisted>"),
    ("null", mutated(symbol=None), C.E_NULL_VALUE, "symbol"),
    ("number", mutated(execution_state=5), C.E_NUMERIC_VALUE, "execution_state"),
    ("float", mutated(target_source=2.0), C.E_NUMERIC_VALUE, "target_source"),
    ("nan", mutated(target_source=float("nan")), C.E_NUMERIC_VALUE, "target_source"),
    ("decimal", mutated(target_source=Decimal("2.0")), C.E_NUMERIC_VALUE, "target_source"),
    ("boolean", mutated(target_source=True), C.E_NUMERIC_VALUE, "target_source"),
    ("object", mutated(target_source={"kind": "fallback"}), C.E_NESTED_OBJECT, "target_source"),
    ("array", mutated(session=[SESSION]), C.E_UNEXPECTED_ARRAY, "session"),
    ("bytes", mutated(symbol=b"AAPL"), C.E_FORBIDDEN_STRING, "symbol"),
    ("non-ascii", mutated(symbol="ААPL"), C.E_FORBIDDEN_STRING, "symbol"),
    ("over-long", mutated(target_source="f" * 65), C.E_FORBIDDEN_STRING, "target_source"),
    # forbidden market fields (Q1, Q3, Q6, raw data)
    ("price", mutated(signal_price=SIGNAL_PRICE), C.E_FORBIDDEN_MARKET_FIELD, "<unlisted>"),
    ("open", mutated(open=185.0), C.E_FORBIDDEN_MARKET_FIELD, "<unlisted>"),
    ("high", mutated(high=188.0), C.E_FORBIDDEN_MARKET_FIELD, "<unlisted>"),
    ("low", mutated(low=184.0), C.E_FORBIDDEN_MARKET_FIELD, "<unlisted>"),
    ("close", mutated(close="187.43"), C.E_FORBIDDEN_MARKET_FIELD, "<unlisted>"),
    ("camelCase close", mutated(closePrice="187.43"), C.E_FORBIDDEN_MARKET_FIELD, "<unlisted>"),
    ("volume", mutated(volume=1_000_000), C.E_FORBIDDEN_MARKET_FIELD, "<unlisted>"),
    ("bid", mutated(bid=187.4), C.E_FORBIDDEN_MARKET_FIELD, "<unlisted>"),
    ("ask", mutated(ask=187.5), C.E_FORBIDDEN_MARKET_FIELD, "<unlisted>"),
    ("fill price", mutated(fill_price=187.6), C.E_FORBIDDEN_MARKET_FIELD, "<unlisted>"),
    ("stop", mutated(stop_price=STOP_PRICE), C.E_FORBIDDEN_MARKET_FIELD, "<unlisted>"),
    ("target", mutated(target_price=TARGET_PRICE), C.E_FORBIDDEN_MARKET_FIELD, "<unlisted>"),
    ("entry", mutated(entry_price=SIGNAL_PRICE), C.E_FORBIDDEN_MARKET_FIELD, "<unlisted>"),
    ("zone", mutated(zone_bottom=185.1), C.E_FORBIDDEN_MARKET_FIELD, "<unlisted>"),
    ("quantity", mutated(intended_quantity=10), C.E_FORBIDDEN_MARKET_FIELD, "<unlisted>"),
    ("score", mutated(score=73), C.E_FORBIDDEN_MARKET_FIELD, "<unlisted>"),
    ("score as string", mutated(score="HIGH"), C.E_FORBIDDEN_MARKET_FIELD, "<unlisted>"),
    ("event count", mutated(retest_count=2), C.E_FORBIDDEN_MARKET_FIELD, "<unlisted>"),
    ("ratio", mutated(volume_ratio=2.37), C.E_FORBIDDEN_MARKET_FIELD, "<unlisted>"),
    ("percentage", mutated(risk_pct="3.4%"), C.E_FORBIDDEN_MARKET_FIELD, "<unlisted>"),
    ("R:R", mutated(rr=2.0), C.E_FORBIDDEN_MARKET_FIELD, "<unlisted>"),
    ("return", mutated(return_5d=0.012), C.E_FORBIDDEN_MARKET_FIELD, "<unlisted>"),
    ("ema separation", mutated(ema_separation="LOW"), C.E_FORBIDDEN_MARKET_FIELD, "<unlisted>"),
    ("historical aggregate", mutated(win_rate=0.55), C.E_FORBIDDEN_MARKET_FIELD, "<unlisted>"),
    ("average volume", mutated(avg_volume_20=1.2e6), C.E_FORBIDDEN_MARKET_FIELD, "<unlisted>"),
    ("rolling metric", mutated(rolling_return="UP"), C.E_FORBIDDEN_MARKET_FIELD, "<unlisted>"),
    ("volatility", mutated(volatility="HIGH"), C.E_FORBIDDEN_MARKET_FIELD, "<unlisted>"),
    ("candles", mutated(daily_bars=[]), C.E_FORBIDDEN_MARKET_FIELD, "<unlisted>"),
    ("history", mutated(history=[]), C.E_FORBIDDEN_MARKET_FIELD, "<unlisted>"),
    ("free-text reason", mutated(reason="BREAKOUT_RETEST@185.10-186.90"), C.E_FORBIDDEN_MARKET_FIELD, "<unlisted>"),
    ("notes", mutated(notes="looks strong"), C.E_FORBIDDEN_MARKET_FIELD, "<unlisted>"),
    ("timestamp field", mutated(detected_at="2025-07-02T21:00:00+00:00"), C.E_FORBIDDEN_MARKET_FIELD, "<unlisted>"),
    ("second session", mutated(target_session="2025-07-03"), C.E_FORBIDDEN_MARKET_FIELD, "<unlisted>"),
    # Sharia / Akinda (Q7)
    ("sharia_decision", mutated(sharia_decision="COMPLIANT"), C.E_FORBIDDEN_SHARIA_FIELD, "<unlisted>"),
    ("halal flag", mutated(halal="YES"), C.E_FORBIDDEN_SHARIA_FIELD, "<unlisted>"),
    ("screening", mutated(screening_status="UNKNOWN"), C.E_FORBIDDEN_SHARIA_FIELD, "<unlisted>"),
    ("akinda", mutated(akindaVerdict="PASS"), C.E_FORBIDDEN_SHARIA_FIELD, "<unlisted>"),
    ("sharia score", mutated(shariaScore=90), C.E_FORBIDDEN_SHARIA_FIELD, "<unlisted>"),
    ("sharia wins over market", mutated(close=1.0, compliance="X"), C.E_FORBIDDEN_SHARIA_FIELD, "<unlisted>"),
    # numeric-looking / free-text strings in approved fields (Q1, Q3)
    ("ratio string", mutated(target_source="2.0x"), C.E_NUMERIC_STRING, "target_source"),
    ("R:R string", mutated(target_source="R:R 2.00"), C.E_NUMERIC_STRING, "target_source"),
    ("percentage string", mutated(target_source="50%"), C.E_NUMERIC_STRING, "target_source"),
    ("embedded price", mutated(setup_type="BREAKOUT_RETEST@185.10-186.90"), C.E_NUMERIC_STRING, "setup_type"),
    ("embedded number", mutated(execution_state="FILLED 10"), C.E_NUMERIC_STRING, "execution_state"),
    ("free text", mutated(target_source="fallback because zone was close"), C.E_INVALID_ENUM, "target_source"),
    ("spelled number", mutated(target_source="two point zero"), C.E_INVALID_ENUM, "target_source"),
    ("invalid enum", mutated(execution_state="filled"), C.E_INVALID_ENUM, "execution_state"),
    ("symbol not in universe", mutated(symbol="XYZ"), C.E_INVALID_ENUM, "symbol"),
    ("wrong setup type", mutated(setup_type="orb"), C.E_INVALID_ENUM, "setup_type"),
    ("wrong identity constant", mutated(strategy_spec_id="breakout-retest-strategy-v2"), C.E_INVALID_ENUM,
     "strategy_spec_id"),
    # dates and timestamps (Q5, Q2)
    ("iso datetime", mutated(session="2025-07-02T21:00:00"), C.E_TIMESTAMP, "session"),
    ("utc datetime", mutated(session="2025-07-02T21:00:00Z"), C.E_TIMESTAMP, "session"),
    ("offset datetime", mutated(session="2025-07-02T21:00:00+00:00"), C.E_TIMESTAMP, "session"),
    ("space datetime", mutated(session="2025-07-02 21:00"), C.E_TIMESTAMP, "session"),
    ("milliseconds", mutated(session="2025-07-02.123"), C.E_TIMESTAMP, "session"),
    ("epoch", mutated(session="1751490000"), C.E_TIMESTAMP, "session"),
    ("invalid date", mutated(session="2025-02-30"), C.E_INVALID_DATE, "session"),
    ("wrong format", mutated(session="2025/07/02"), C.E_INVALID_DATE, "session"),
    ("compact date", mutated(session="20250702"), C.E_INVALID_DATE, "session"),
    # identifiers, hashes, versions
    ("invalid identifier", mutated(signal_id="not-a-hex-id"), C.E_FORBIDDEN_STRING, "signal_id"),
    ("uppercase identifier", mutated(signal_id="ABCDEF0123456789"), C.E_FORBIDDEN_STRING, "signal_id"),
    ("foreign identifier", mutated(signal_id="0123456789abcdef"), C.E_FORBIDDEN_STRING, "signal_id"),
    ("invalid hash", mutated(strategy_spec_sha256="xyz"), C.E_FORBIDDEN_STRING, "strategy_spec_sha256"),
    ("other hash", mutated(strategy_spec_sha256="0" * 64), C.E_INVALID_ENUM, "strategy_spec_sha256"),
    ("old contract", mutated(contract_id="ai-agent-v1"), C.E_VERSION_MISMATCH, "contract_id"),
    ("new schema", mutated(schema_version="ai-agent-external-payload/2"), C.E_VERSION_MISMATCH, "schema_version"),
]


@pytest.mark.parametrize("name,wire,code,field", NEGATIVE, ids=[n[0] for n in NEGATIVE])
def test_rejections(name, wire, code, field):
    with pytest.raises(eg.ExternalPayloadRejected) as ei:
        run_validators(wire)
    assert ei.value.code is code
    assert ei.value.field == field
    msg = str(ei.value)
    for s in PRIVATE_STRINGS + ("2.0x", "50%", "COMPLIANT", "looks strong", "2025-07-02T"):
        assert s not in msg


def test_session_must_equal_record_session():
    with pytest.raises(eg.ExternalPayloadRejected) as ei:
        run_validators(valid_wire(session="2025-07-01"), expected_session=SESSION)
    assert ei.value.code is C.E_INVALID_DATE and ei.value.field == "session"


def test_str_subclass_is_rejected():
    class Sneaky(str):
        pass

    with pytest.raises(eg.ExternalPayloadRejected) as ei:
        run_validators(mutated(target_source=Sneaky("fallback")))
    assert ei.value.code is C.E_FORBIDDEN_STRING


def test_set_level_rejects_extension_even_when_each_field_is_innocuous():
    w = valid_wire()
    w["trend_state"] = "UP"           # individually a harmless categorical label
    with pytest.raises(eg.ExternalPayloadRejected) as ei:
        eg._apply_non_reversibility_rules(w, SESSION)
    assert ei.value.code is C.E_CORRELATED_COMBINATION
    w = valid_wire()
    del w["strategy_status"]
    with pytest.raises(eg.ExternalPayloadRejected) as ei:
        eg._apply_non_reversibility_rules(w, SESSION)
    assert ei.value.code is C.E_CORRELATED_COMBINATION


def test_non_reversibility_rules_recheck_digits_and_free_text_independently():
    for value, code in (("fallback2", C.E_NUMERIC_STRING), ("fall back", C.E_FORBIDDEN_STRING),
                        ("fallback%", C.E_FORBIDDEN_STRING)):
        w = valid_wire()
        w["target_source"] = value
        with pytest.raises(eg.ExternalPayloadRejected) as ei:
            eg._apply_non_reversibility_rules(w, SESSION)
        assert ei.value.code is code


def test_stage_order_is_enforced():
    with pytest.raises(eg.ExternalPayloadRejected):
        eg.validate_non_reversibility(valid_wire(), expected_session=SESSION)   # skipped stage 3
    with pytest.raises(eg.ExternalPayloadRejected):
        eg.serialize(eg.validate_allowlist(valid_wire()))                       # skipped stage 4
    with pytest.raises(eg.ExternalPayloadRejected):
        eg.serialize(valid_wire())
    for cls, args in ((eg.AllowlistChecked, ({},)), (eg.ValidatedPayload, ({},)),
                      (eg.CanonicalPayload, (b"{}", "0" * 64))):
        with pytest.raises(TypeError):
            cls(*args, object())


# =========================================================================== projection source failures
@pytest.mark.parametrize("record,setup", [
    ("raw dict", "setup"),
    ("record", "raw dict"),
    ("record", "no target source"),
    ("record", "other session"),
])
def test_projection_source_failures(record, setup):
    r = make_record() if record == "record" else make_record().to_dict()
    s = {"setup": make_setup(), "raw dict": {"target_source": "fallback"},
         "no target source": make_setup(target_source=None),
         "other session": make_setup(day=date(2025, 7, 1))}[setup]
    with pytest.raises(eg.ExternalPayloadRejected) as ei:
        eg.project(r, s)
    assert ei.value.code is C.E_SOURCE_INVALID


# =========================================================================== adapter boundary
class Bars:
    """Stand-in market-data object."""

    def __init__(self) -> None:
        self.frame = pd.DataFrame({"open": [185.0], "high": [188.0], "low": [184.0], "close": [SIGNAL_PRICE],
                                   "volume": [1_000_000]})


@pytest.mark.parametrize("bad", [
    pytest.param(lambda: make_record(), id="raw ExecutionRecord"),
    pytest.param(lambda: make_record().to_dict(), id="ExecutionRecord dict"),
    pytest.param(lambda: make_setup(), id="TradeSetup"),
    pytest.param(lambda: Bars(), id="raw market-data object"),
    pytest.param(lambda: Bars().frame, id="DataFrame of bars"),
    pytest.param(lambda: valid_wire(), id="unrestricted dictionary"),
    pytest.param(lambda: json.dumps(valid_wire()), id="arbitrary JSON text"),
    pytest.param(lambda: _canonical(valid_wire()), id="canonical bytes without validation"),
    pytest.param(lambda: eg.validate_allowlist(valid_wire()), id="half-validated payload"),
    pytest.param(lambda: run_validators(valid_wire()), id="validated but unserialized payload"),
])
def test_adapter_rejects_everything_but_canonical_payload(bad):
    adapter = FakeAdapter()
    with pytest.raises(ad.AdapterBoundaryError):
        adapter.send(bad())
    assert adapter.transmitted == []


def test_adapter_rejects_forged_canonical_payload():
    adapter = FakeAdapter()
    forged = object.__new__(eg.CanonicalPayload)
    body = _canonical({**valid_wire(), "close": SIGNAL_PRICE})
    object.__setattr__(forged, "body", body)
    object.__setattr__(forged, "sha256", hashlib.sha256(body).hexdigest())
    object.__setattr__(forged, "_seal", object())
    with pytest.raises(ad.AdapterBoundaryError):
        adapter.send(forged)
    assert adapter.transmitted == []


def test_adapter_rejects_tampered_canonical_payload():
    adapter = FakeAdapter()
    good = eg.serialize(run_validators(valid_wire()))
    body = _canonical({**valid_wire(), "close": SIGNAL_PRICE})
    object.__setattr__(good, "body", body)
    object.__setattr__(good, "sha256", hashlib.sha256(body).hexdigest())
    with pytest.raises(ad.AdapterBoundaryError):
        adapter.send(good)
    assert adapter.transmitted == []


def test_adapter_accepts_validated_canonical_payload():
    adapter = FakeAdapter()
    c = eg.serialize(run_validators(valid_wire()))
    assert adapter.send(c).request_id == "req_test_001"
    assert adapter.transmitted == [c.body]


def test_adapter_send_cannot_be_overridden():
    with pytest.raises(TypeError):
        class Bypass(ad.ExternalProviderAdapter):  # noqa: F841
            provider_id = "bypass"

            def send(self, payload):
                return self._transmit(json.dumps(payload).encode())

            def _transmit(self, body):
                return "x"


# =========================================================================== send blocking + audit safety
LEAKS = [
    pytest.param({"close": SIGNAL_PRICE}, C.E_FORBIDDEN_MARKET_FIELD, "<unlisted>", id="price field"),
    pytest.param({"score": 73.5}, C.E_FORBIDDEN_MARKET_FIELD, "<unlisted>", id="score"),
    pytest.param({"sharia_decision": "COMPLIANT"}, C.E_FORBIDDEN_SHARIA_FIELD, "<unlisted>", id="sharia"),
    pytest.param({"target_source": "fallback R:R = 2.00"}, C.E_NUMERIC_STRING, "target_source", id="numeric string"),
    pytest.param({"session": "2025-07-02T21:00:00+00:00"}, C.E_TIMESTAMP, "session", id="timestamp"),
    pytest.param({"symbol": None}, C.E_NULL_VALUE, "symbol", id="null"),
]


@pytest.mark.parametrize("change,code,field", LEAKS)
def test_validation_failure_blocks_send_and_audits_safely(monkeypatch, change, code, field):
    original = eg.ExternalAdvisoryPayload.to_wire

    def leaky(self):
        return {**original(self), **change}

    monkeypatch.setattr(eg.ExternalAdvisoryPayload, "to_wire", leaky)
    adapter, sink = FakeAdapter(), ListSink()
    out = ad.submit_external_advisory(make_record(), make_setup(), adapter=adapter, audit_sink=sink, now=NOW)

    assert adapter.transmitted == []                         # no external request, not even partial
    assert out.result is au.ValidationResult.REJECTED and out.request_id is None
    [rec] = sink.records                                     # exactly one rejection record, no retry
    d = rec.to_dict()
    assert d["validation_result"] == "REJECTED"
    assert d["rejection_reason"] == f"{code.value}:{field}"
    assert d["payload_sha256"] is None and d["request_id"] is None
    assert d["execution_key"] == xid.execution_key_for(SYM, D).as_str()
    text = audit_text(sink)
    assert_no_private_data(text)
    for v in change.values():
        if v is not None:
            assert str(v) not in text                        # offending value never stored
    assert "COMPLIANT" not in text and "{" not in d["rejection_reason"]


def test_source_failure_blocks_send_and_audits_without_key():
    adapter, sink = FakeAdapter(), ListSink()
    out = ad.submit_external_advisory(make_record().to_dict(), make_setup(), adapter=adapter, audit_sink=sink,
                                      now=NOW)
    assert adapter.transmitted == [] and out.result is au.ValidationResult.REJECTED
    [rec] = sink.records
    assert rec.rejection_reason == "E_SOURCE_INVALID" and rec.execution_key is None
    assert_no_private_data(audit_text(sink))


def test_transport_failure_is_audited_and_surfaced():
    adapter, sink = FakeAdapter(fail=True), ListSink()
    with pytest.raises(ConnectionError):
        ad.submit_external_advisory(make_record(), make_setup(), adapter=adapter, audit_sink=sink, now=NOW)
    [rec] = sink.records
    assert rec.validation_result is au.ValidationResult.PASSED and rec.request_id is None
    assert rec.delivery_result is au.DeliveryResult.SEND_FAILED
    assert rec.payload_sha256 == hashlib.sha256(_canonical(valid_wire())).hexdigest()
    assert len(adapter.transmitted) == 1                     # one attempt, no automatic retry


def test_malformed_provider_request_id_is_refused():
    adapter, sink = FakeAdapter(request_id="req 187.43 <close>"), ListSink()
    with pytest.raises(ad.ProviderResponseError):
        ad.submit_external_advisory(make_record(), make_setup(), adapter=adapter, audit_sink=sink, now=NOW)
    [rec] = sink.records
    assert rec.request_id is None and rec.delivery_result is au.DeliveryResult.SEND_FAILED
    assert_no_private_data(audit_text(sink))
    assert "<close>" not in audit_text(sink)


# =========================================================================== validation vs delivery state
class LeakyProviderError(RuntimeError):
    pass


class LeakyFailAdapter(FakeAdapter):
    """Provider failure whose message carries sensitive-looking content."""

    def _transmit(self, body: bytes) -> str:
        self.transmitted.append(body)
        raise LeakyProviderError("upstream 503: echo close=187.43 api_key=sk-secret-XYZ body=" + body.decode())


def _three_outcomes(monkeypatch):
    out = {}
    sink = ListSink()
    ad.submit_external_advisory(make_record(), make_setup(), adapter=FakeAdapter(), audit_sink=sink, now=NOW)
    out["sent"] = sink.records[-1]
    with pytest.raises(LeakyProviderError):
        ad.submit_external_advisory(make_record(), make_setup(), adapter=LeakyFailAdapter(), audit_sink=sink, now=NOW)
    out["send_failed"] = sink.records[-1]
    original = eg.ExternalAdvisoryPayload.to_wire
    monkeypatch.setattr(eg.ExternalAdvisoryPayload, "to_wire", lambda self: {**original(self), "close": 187.43})
    ad.submit_external_advisory(make_record(), make_setup(), adapter=FakeAdapter(), audit_sink=sink, now=NOW)
    out["rejected"] = sink.records[-1]
    assert len(sink.records) == 3
    return out, sink


def test_validation_and_delivery_states_are_distinguishable(monkeypatch):
    out, _ = _three_outcomes(monkeypatch)
    state = {k: (r.validation_result.value, r.delivery_result.value, r.request_id is not None,
                 r.rejection_reason is not None, r.payload_sha256 is not None) for k, r in out.items()}
    assert state == {
        "rejected": ("REJECTED", "NOT_ATTEMPTED", False, True, False),
        "sent": ("PASSED", "SENT", True, False, True),
        "send_failed": ("PASSED", "SEND_FAILED", False, False, True),
    }
    assert len({(v[0], v[1]) for v in state.values()}) == 3


def test_provider_error_details_are_not_persisted(monkeypatch):
    _, sink = _three_outcomes(monkeypatch)
    text = audit_text(sink)
    for s in ("upstream", "upstream 503", "sk-secret", "api_key", "LeakyProviderError", "body=", "close"):
        assert s not in text, s
    assert_no_private_data(text)
    failed = sink.records[1].to_dict()
    assert set(failed) == set(sink.records[0].to_dict())    # no extra error field on failure


@pytest.mark.parametrize("validation,delivery,request_id,reason,sha", [
    pytest.param("REJECTED", "SENT", None, "E_NULL_VALUE:symbol", None, id="rejected but sent"),
    pytest.param("REJECTED", "SEND_FAILED", None, "E_NULL_VALUE:symbol", None, id="rejected but send failed"),
    pytest.param("REJECTED", "NOT_ATTEMPTED", None, "E_NULL_VALUE:symbol", "a" * 64, id="rejected with hash"),
    pytest.param("PASSED", "NOT_ATTEMPTED", None, None, "a" * 64, id="passed but not attempted"),
    pytest.param("PASSED", "SENT", None, None, "a" * 64, id="sent without request id"),
    pytest.param("PASSED", "SEND_FAILED", "req_1", None, "a" * 64, id="failed with request id"),
])
def test_impossible_validation_delivery_combinations_are_refused(validation, delivery, request_id, reason, sha):
    with pytest.raises(au.AuditBoundaryError):
        _rec(validation_result=au.ValidationResult(validation), delivery_result=au.DeliveryResult(delivery),
             request_id=request_id, rejection_reason=reason, payload_sha256=sha)


# =========================================================================== R6 record boundary
def _rec(**over):
    base = dict(contract_version=eg.CONTRACT_VERSION, schema_version=eg.SCHEMA_VERSION, payload_sha256=None,
                validation_result=au.ValidationResult.REJECTED, delivery_result=au.DeliveryResult.NOT_ATTEMPTED,
                validation_policy_version=eg.VALIDATION_POLICY_VERSION, timestamp=iso_utc(NOW),
                provider_id="test-provider", request_id=None, rejection_reason="E_NUMERIC_VALUE:target_source",
                execution_key=xid.execution_key_for(SYM, D).as_str())
    base.update(over)
    return au.AuditRecord(**base)


def test_audit_record_has_exactly_the_approved_fields():
    assert set(_rec().to_dict()) == {"contract_version", "schema_version", "payload_sha256", "validation_result",
                                     "validation_policy_version", "timestamp", "provider_id", "request_id",
                                     "rejection_reason", "delivery_result", "execution_key"}


@pytest.mark.parametrize("over", [
    pytest.param({"rejection_reason": "E_NUMERIC_VALUE:close=187.43"}, id="value in reason"),
    pytest.param({"rejection_reason": "E_NUMERIC_VALUE:close"}, id="unlisted field name in reason"),
    pytest.param({"rejection_reason": "something went wrong"}, id="free-text reason"),
    pytest.param({"rejection_reason": None}, id="rejected without reason"),
    pytest.param({"payload_sha256": json.dumps(valid_wire())}, id="payload instead of hash"),
    pytest.param({"request_id": "req 187.43"}, id="value in request id"),
    pytest.param({"provider_id": "Provider With Spaces"}, id="bad provider id"),
    pytest.param({"timestamp": "yesterday"}, id="bad timestamp"),
    pytest.param({"execution_key": "AAPL|187.43|10"}, id="non-opaque execution key"),
    pytest.param({"execution_key": json.dumps(make_record().to_dict())}, id="raw record as key"),
    pytest.param({"contract_version": "ai-agent-v1"}, id="wrong contract version"),
    pytest.param({"validation_result": "REJECTED"}, id="untyped result"),
    pytest.param({"validation_result": au.ValidationResult.PASSED}, id="passed with reason and no hash"),
])
def test_audit_record_refuses_unsafe_content(over):
    with pytest.raises(au.AuditBoundaryError):
        _rec(**over)


def test_execution_key_is_audit_only_and_never_transmitted():
    adapter, sink = FakeAdapter(), ListSink()
    ad.submit_external_advisory(make_record(), make_setup(), adapter=adapter, audit_sink=sink, now=NOW)
    key = xid.execution_key_for(SYM, D).as_str()
    [body] = adapter.transmitted
    assert "execution_key" not in json.loads(body)
    assert key.encode() not in body and b"|" not in body         # the composite key is never sent
    assert sink.records[0].execution_key == key                  # it exists only in the audit record
    assert "execution_key" not in eg.ExternalAdvisoryPayload.__dataclass_fields__
    with pytest.raises(eg.ExternalPayloadRejected) as ei:        # and cannot be added to the payload
        run_validators({**valid_wire(), "execution_key": key})
    assert ei.value.code is C.E_UNKNOWN_FIELD


def test_execution_key_is_opaque_and_audit_only():
    key = xid.execution_key_for(SYM, D).as_str()
    contract_id, spec_id, signal_id = key.split("|")
    assert (contract_id, spec_id) == (xid.CONTRACT_ID, xid.SPEC_ID)
    assert len(signal_id) == 16 and all(ch in "0123456789abcdef" for ch in signal_id)
    assert SYM not in key and SESSION not in key and str(SIGNAL_PRICE) not in key
    assert "execution_key" not in APPROVED_FIELDS
