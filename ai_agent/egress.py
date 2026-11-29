"""ai_agent/egress.py: R5 external data boundary for AI Agent v1.1.

Specification: docs/specs/ai-agent-v1.1-external-data-contract.md (contract id `ai-agent-v1.1-external-data`).

Pipeline (each stage only accepts the previous stage's sealed output):

    ExecutionRecord + TradeSetup
        -> project()                       ExternalAdvisoryPayload   (explicit, field by field)
        -> validate_allowlist()            AllowlistChecked          (exact key set, types, constants, enums, patterns)
        -> validate_non_reversibility()    ValidatedPayload          (Q1-Q7 rules, set level, session, identity)
        -> serialize()                     CanonicalPayload          (execution/store.py canonical JSON + SHA-256)
        -> ai_agent.adapter.ExternalProviderAdapter.send()

Any failure raises ExternalPayloadRejected with a code from the closed RejectionCode set. Error messages carry
the code and, when it is an allowlisted name, the field; never a value.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import Enum
import hashlib
import json
from numbers import Number
import re
from types import MappingProxyType
from typing import Any, Mapping

from execution.record import ExecutionRecord
from execution.store import _canonical
from signals.payload import compute_signal_id
from smc.types import TradeSetup

# --------------------------------------------------------------------------- contract constants (pinned; drift is
# caught by tests/test_ai_agent_v11_egress.py against the repository sources they come from)
CONTRACT_ID = "ai-agent-v1.1-external-data"
CONTRACT_SHA256_LF = "4f162f330501dee999bbfc647c07167abde2e522b7e0fb0b8c529fc4f79316a6"  # OWNER APPROVED 2026-11-28
CONTRACT_VERSION = f"{CONTRACT_ID}:{CONTRACT_SHA256_LF}"
SCHEMA_VERSION = "ai-agent-external-payload/1"
VALIDATION_POLICY_VERSION = "ai-agent-egress-policy/1"

EXECUTION_CONTRACT_ID = "breakout-retest-live-execution-boundary-v1"
STRATEGY_SPEC_ID = "breakout-retest-strategy-v1"
STRATEGY_SPEC_SHA256 = "81095171fdffdd488cc4c32f50a9efb766edf22fded3a6758dde5158654f3774"
STRATEGY_STATUS = "CONDITIONALLY_ACCEPTED_FOR_CONTINUED_VALIDATION"
SETUP_TYPE = "breakout_retest"
SIGNAL_MODE = "SWING"

SYMBOLS = frozenset({
    "AAPL", "ADBE", "AMAT", "AMD", "AMZN", "AVGO", "COST", "CRM", "CSCO", "GOOGL", "INTC", "JNJ", "JPM", "KO",
    "META", "MSFT", "MU", "NFLX", "NVDA", "ORCL", "PEP", "QCOM", "TSLA", "WMT", "XOM",
})
TARGET_SOURCES = frozenset({"resistance", "fallback"})
EXECUTION_STATES = frozenset({
    "SIGNAL_DETECTED", "SIGNAL_NOT_ADMITTED", "SIGNAL_EXPIRED", "ORDER_SUBMISSION_PENDING", "ORDER_SUBMITTED",
    "ORDER_SUBMISSION_UNKNOWN", "ORDER_ACKNOWLEDGED", "PARTIALLY_FILLED", "FILLED", "REJECTED", "CANCELLED", "EXPIRED",
})

# The approved field set (contract §5). Order is documentation only; serialization sorts keys.
APPROVED_FIELDS: tuple[str, ...] = (
    "contract_id", "schema_version", "symbol", "session", "execution_contract_id", "strategy_spec_id",
    "signal_id", "strategy_spec_sha256", "setup_type", "target_source", "execution_state", "strategy_status",
)
APPROVED_FIELD_SET = frozenset(APPROVED_FIELDS)

_ENUMS: dict[str, frozenset[str]] = {
    "symbol": SYMBOLS,
    "setup_type": frozenset({SETUP_TYPE}),
    "target_source": TARGET_SOURCES,
    "execution_state": EXECUTION_STATES,
    "strategy_status": frozenset({STRATEGY_STATUS}),
}
_VERSION_CONSTANTS = {"contract_id": CONTRACT_ID, "schema_version": SCHEMA_VERSION}
_IDENTITY_CONSTANTS = {"execution_contract_id": EXECUTION_CONTRACT_ID, "strategy_spec_id": STRATEGY_SPEC_ID}
# Fields in which digits are permitted (contract §8): the date, the hex values and the exact constants.
DIGIT_PERMITTED = frozenset({"session", "signal_id", "strategy_spec_sha256", *_VERSION_CONSTANTS, *_IDENTITY_CONSTANTS})
# `session` has no separate cap: _check_date() classifies longer values (E_TIMESTAMP / E_INVALID_DATE).
_MAX_LEN = {"signal_id": 16, "strategy_spec_sha256": 64}
_DEFAULT_MAX_LEN = 64

_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_SIGNAL_ID_RE = re.compile(r"[0-9a-f]{16}")
_SHA256_RE = re.compile(r"[0-9a-f]{64}")
_ENUM_CHARS_RE = re.compile(r"[A-Za-z_]+")
_EPOCH_RE = re.compile(r"\d{9,}(\.\d+)?")
_TIME_MARKERS_RE = re.compile(r"[Tt:Zz+]")
_DIGIT_RE = re.compile(r"[0-9]")

# Deny lists for keys outside the approved set (contract §7, §11, §12). Applied to normalised key tokens.
_SHARIA_KEY_RE = re.compile(
    r"(sharia|shariah|shari_a|halal|haram|compliance|compliant|akinda|akind|screening|methodology|aaoifi|"
    r"eligibility|eligible|purification)")
_MARKET_KEY_RE = re.compile(
    r"(^|_)(open|high|low|close|volume|vol|vwap|bid|ask|spread|price|prices|fill|fills|stop|target|zone|zones|bar|bars|"
    r"candle|candles|ohlc|ohlcv|tick|ticks|trade|trades|quote|quotes|score|scores|reason|reasons|count|counts|"
    r"quantity|qty|shares|ratio|ratios|rr|pct|percent|percentage|return|returns|ret|volatility|atr|ema|sma|rsi|"
    r"avg|average|mean|median|std|win|winrate|expectancy|rolling|history|notional|pnl|cash|equity|amount|value|"
    r"band|benchmark|note|notes|description|analysis|text|comment|detected|entry|exit|ts|timestamp|time|datetime|"
    r"assembled|previous|prev|window|daily|broker|account|position|order|session|sessions|aggregate|stat|stats|"
    r"evidence)(_|$)")


class RejectionCode(str, Enum):
    """Closed rejection-code set (contract §12)."""

    E_SOURCE_INVALID = "E_SOURCE_INVALID"
    E_UNKNOWN_FIELD = "E_UNKNOWN_FIELD"
    E_MISSING_FIELD = "E_MISSING_FIELD"
    E_INVALID_ENUM = "E_INVALID_ENUM"
    E_NUMERIC_VALUE = "E_NUMERIC_VALUE"
    E_NUMERIC_STRING = "E_NUMERIC_STRING"
    E_FORBIDDEN_STRING = "E_FORBIDDEN_STRING"
    E_TIMESTAMP = "E_TIMESTAMP"
    E_INVALID_DATE = "E_INVALID_DATE"
    E_NESTED_OBJECT = "E_NESTED_OBJECT"
    E_UNEXPECTED_ARRAY = "E_UNEXPECTED_ARRAY"
    E_NULL_VALUE = "E_NULL_VALUE"
    E_FORBIDDEN_MARKET_FIELD = "E_FORBIDDEN_MARKET_FIELD"
    E_FORBIDDEN_SHARIA_FIELD = "E_FORBIDDEN_SHARIA_FIELD"
    E_CORRELATED_COMBINATION = "E_CORRELATED_COMBINATION"
    E_VERSION_MISMATCH = "E_VERSION_MISMATCH"
    E_SERIALIZATION = "E_SERIALIZATION"


UNLISTED = "<unlisted>"
C = RejectionCode


class ExternalPayloadRejected(Exception):
    """The payload may not leave the private system. Carries a code and a safe field label, never a value."""

    def __init__(self, code: RejectionCode, field: Any = None) -> None:
        self.code = RejectionCode(code)
        if field is None:
            self.field: str | None = None
        else:
            self.field = field if isinstance(field, str) and field in APPROVED_FIELD_SET else UNLISTED
        super().__init__(self.reason)

    @property
    def reason(self) -> str:
        return self.code.value if self.field is None else f"{self.code.value}:{self.field}"


# Module-private seal: the sealed types below can only be constructed by this module's stages.
_SEAL = object()


# --------------------------------------------------------------------------- stage 2: explicit projection
@dataclass(frozen=True)
class ExternalAdvisoryPayload:
    """The v1.1 external payload: exactly the 12 approved string fields (contract §5)."""

    contract_id: str
    schema_version: str
    symbol: str
    session: str
    execution_contract_id: str
    strategy_spec_id: str
    signal_id: str
    strategy_spec_sha256: str
    setup_type: str
    target_source: str
    execution_state: str
    strategy_status: str

    def to_wire(self) -> dict[str, Any]:
        """Explicit field-by-field mapping (no generic object serialization)."""
        return {
            "contract_id": self.contract_id,
            "schema_version": self.schema_version,
            "symbol": self.symbol,
            "session": self.session,
            "execution_contract_id": self.execution_contract_id,
            "strategy_spec_id": self.strategy_spec_id,
            "signal_id": self.signal_id,
            "strategy_spec_sha256": self.strategy_spec_sha256,
            "setup_type": self.setup_type,
            "target_source": self.target_source,
            "execution_state": self.execution_state,
            "strategy_status": self.strategy_status,
        }


def project(record: Any, setup: Any) -> ExternalAdvisoryPayload:
    """Build the safe projection from named source attributes only (contract §4).

    Reads: record.symbol, record.session, record.execution_key.{contract_id, spec_id, signal_id}, record.state,
    setup.entry_ts (private consistency check only, never projected), setup.target_source.
    """
    if type(record) is not ExecutionRecord or type(setup) is not TradeSetup:
        raise ExternalPayloadRejected(C.E_SOURCE_INVALID)
    try:
        session_day = date.fromisoformat(record.session)
        setup_day = setup.entry_ts.date()
    except Exception:
        raise ExternalPayloadRejected(C.E_SOURCE_INVALID) from None
    if setup_day != session_day:  # the setup must belong to this record's session D
        raise ExternalPayloadRejected(C.E_SOURCE_INVALID)
    if not isinstance(setup.target_source, str):  # None (legacy pipeline) or anything else: fail closed
        raise ExternalPayloadRejected(C.E_SOURCE_INVALID, "target_source")
    key = record.execution_key
    return ExternalAdvisoryPayload(
        contract_id=CONTRACT_ID,
        schema_version=SCHEMA_VERSION,
        symbol=record.symbol,
        session=record.session,
        execution_contract_id=key.contract_id,
        strategy_spec_id=key.spec_id,
        signal_id=key.signal_id,
        strategy_spec_sha256=STRATEGY_SPEC_SHA256,
        setup_type=SETUP_TYPE,
        target_source=setup.target_source,
        execution_state=record.state.value,
        strategy_status=STRATEGY_STATUS,
    )


# --------------------------------------------------------------------------- helpers
def _normalise_key(key: str) -> str:
    k = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", key)
    return re.sub(r"[^a-z0-9]+", "_", k.lower()).strip("_")


def _classify_extra_key(key: Any) -> RejectionCode:
    if not isinstance(key, str):
        return C.E_UNKNOWN_FIELD
    k = _normalise_key(key)
    if _SHARIA_KEY_RE.search(k):
        return C.E_FORBIDDEN_SHARIA_FIELD
    if _MARKET_KEY_RE.search(k):
        return C.E_FORBIDDEN_MARKET_FIELD
    return C.E_UNKNOWN_FIELD


def _check_value_type(field: str, v: Any) -> str:
    if v is None:
        raise ExternalPayloadRejected(C.E_NULL_VALUE, field)
    if isinstance(v, (bool, Number)):
        raise ExternalPayloadRejected(C.E_NUMERIC_VALUE, field)
    if isinstance(v, Mapping):
        raise ExternalPayloadRejected(C.E_NESTED_OBJECT, field)
    if isinstance(v, (list, tuple, set, frozenset)):
        raise ExternalPayloadRejected(C.E_UNEXPECTED_ARRAY, field)
    if type(v) is not str:  # bytes, str subclasses, arbitrary objects
        raise ExternalPayloadRejected(C.E_FORBIDDEN_STRING, field)
    if not v or not v.isascii() or len(v) > _MAX_LEN.get(field, _DEFAULT_MAX_LEN):
        raise ExternalPayloadRejected(C.E_FORBIDDEN_STRING, field)
    return v


def _check_date(field: str, v: str) -> None:
    if _TIME_MARKERS_RE.search(v) or _EPOCH_RE.fullmatch(v) or (len(v) > 10 and _DATE_RE.match(v)):
        raise ExternalPayloadRejected(C.E_TIMESTAMP, field)
    if not _DATE_RE.fullmatch(v):
        raise ExternalPayloadRejected(C.E_INVALID_DATE, field)
    try:
        date.fromisoformat(v)
    except ValueError:
        raise ExternalPayloadRejected(C.E_INVALID_DATE, field) from None


def _check_field(field: str, v: str) -> None:
    if field in _VERSION_CONSTANTS:
        if v != _VERSION_CONSTANTS[field]:
            raise ExternalPayloadRejected(C.E_VERSION_MISMATCH, field)
    elif field in _IDENTITY_CONSTANTS:
        if v != _IDENTITY_CONSTANTS[field]:
            raise ExternalPayloadRejected(C.E_INVALID_ENUM, field)
    elif field == "session":
        _check_date(field, v)
    elif field == "signal_id":
        if not _SIGNAL_ID_RE.fullmatch(v):
            raise ExternalPayloadRejected(C.E_FORBIDDEN_STRING, field)
    elif field == "strategy_spec_sha256":
        if not _SHA256_RE.fullmatch(v):
            raise ExternalPayloadRejected(C.E_FORBIDDEN_STRING, field)
        if v != STRATEGY_SPEC_SHA256:
            raise ExternalPayloadRejected(C.E_INVALID_ENUM, field)
    elif field in _ENUMS:
        if _DIGIT_RE.search(v):
            raise ExternalPayloadRejected(C.E_NUMERIC_STRING, field)
        if v not in _ENUMS[field]:
            raise ExternalPayloadRejected(C.E_INVALID_ENUM, field)
    else:  # unreachable while APPROVED_FIELDS and the branches above agree; fail closed if they ever drift
        raise ExternalPayloadRejected(C.E_UNKNOWN_FIELD, field)


# --------------------------------------------------------------------------- stage 3: allowlist validator
@dataclass(frozen=True)
class AllowlistChecked:
    fields: Mapping[str, str]
    _seal: object

    def __post_init__(self) -> None:
        if self._seal is not _SEAL:
            raise TypeError("AllowlistChecked is produced only by validate_allowlist()")


def validate_allowlist(candidate: Any) -> AllowlistChecked:
    """Field-level check: exact key set (approved == actual), JSON types, constants, enums, patterns."""
    if type(candidate) is not dict:
        raise ExternalPayloadRejected(C.E_SOURCE_INVALID)
    keys = set(candidate)
    extra = keys - APPROVED_FIELD_SET
    if extra:
        codes = [_classify_extra_key(k) for k in extra]
        for code in (C.E_FORBIDDEN_SHARIA_FIELD, C.E_FORBIDDEN_MARKET_FIELD):
            if code in codes:
                raise ExternalPayloadRejected(code, UNLISTED)
        raise ExternalPayloadRejected(C.E_UNKNOWN_FIELD, UNLISTED)
    missing = APPROVED_FIELD_SET - keys
    if missing:
        raise ExternalPayloadRejected(C.E_MISSING_FIELD, min(missing))
    out: dict[str, str] = {}
    for field in APPROVED_FIELDS:
        v = _check_value_type(field, candidate[field])
        _check_field(field, v)
        out[field] = v
    return AllowlistChecked(MappingProxyType(out), _SEAL)


# --------------------------------------------------------------------------- stage 4: non-reversibility / set level
@dataclass(frozen=True)
class ValidatedPayload:
    fields: Mapping[str, str]
    _seal: object

    def __post_init__(self) -> None:
        if self._seal is not _SEAL:
            raise TypeError("ValidatedPayload is produced only by validate_non_reversibility()")


def _apply_non_reversibility_rules(fields: Mapping[str, Any], expected_session: Any) -> None:
    """Q1-Q7 and set-level rules (contract §8-§11, §13), re-checked independently of stage 3."""
    # Q4 set level: the whole key set must be exactly the reviewed set; any extension is a new combination.
    if set(fields) != APPROVED_FIELD_SET:
        raise ExternalPayloadRejected(C.E_CORRELATED_COMBINATION)
    for field in APPROVED_FIELDS:
        v = _check_value_type(field, fields[field])           # Q1: no numbers / booleans / containers
        if field not in DIGIT_PERMITTED:
            if _DIGIT_RE.search(v):                           # Q1/Q3/Q6: no digits in enum strings (R-NS)
                raise ExternalPayloadRejected(C.E_NUMERIC_STRING, field)
            if not _ENUM_CHARS_RE.fullmatch(v):               # free text, %, ., spaces
                raise ExternalPayloadRejected(C.E_FORBIDDEN_STRING, field)
    _check_date("session", fields["session"])                 # Q5: date only
    if type(expected_session) is not str or fields["session"] != expected_session:   # Q2: exactly session D
        raise ExternalPayloadRejected(C.E_INVALID_DATE, "session")
    # set-level identity consistency: signal_id must be the hash of exactly (symbol, setup type, session, mode)
    expected_id = compute_signal_id(symbol=fields["symbol"], setup_type=SETUP_TYPE, entry_ts=fields["session"],
                                    mode=SIGNAL_MODE)
    if fields["signal_id"] != expected_id:
        raise ExternalPayloadRejected(C.E_FORBIDDEN_STRING, "signal_id")
    if fields["strategy_spec_sha256"] != STRATEGY_SPEC_SHA256:
        raise ExternalPayloadRejected(C.E_INVALID_ENUM, "strategy_spec_sha256")


def validate_non_reversibility(checked: Any, *, expected_session: Any) -> ValidatedPayload:
    if type(checked) is not AllowlistChecked:
        raise ExternalPayloadRejected(C.E_SOURCE_INVALID)
    _apply_non_reversibility_rules(checked.fields, expected_session)
    return ValidatedPayload(MappingProxyType(dict(checked.fields)), _SEAL)


# --------------------------------------------------------------------------- stage 5: canonical serialization
@dataclass(frozen=True)
class CanonicalPayload:
    """The only object an ExternalProviderAdapter accepts: validated canonical bytes and their SHA-256."""

    body: bytes
    sha256: str
    _seal: object

    def __post_init__(self) -> None:
        if self._seal is not _SEAL:
            raise TypeError("CanonicalPayload is produced only by serialize()")

    def __repr__(self) -> str:  # never print the body
        return f"CanonicalPayload(sha256={self.sha256})"


def serialize(validated: Any) -> CanonicalPayload:
    if type(validated) is not ValidatedPayload:
        raise ExternalPayloadRejected(C.E_SOURCE_INVALID)
    plain = dict(validated.fields)
    try:
        body = _canonical(plain)
        roundtrip = json.loads(body.decode("utf-8"))
    except Exception:
        raise ExternalPayloadRejected(C.E_SERIALIZATION) from None
    if roundtrip != plain:
        raise ExternalPayloadRejected(C.E_SERIALIZATION)
    return CanonicalPayload(body, hashlib.sha256(body).hexdigest(), _SEAL)


def verify_canonical(payload: Any) -> None:
    """Defence in depth for the adapter: the object is sealed, its hash matches, and its bytes still validate."""
    if type(payload) is not CanonicalPayload or payload._seal is not _SEAL:
        raise ExternalPayloadRejected(C.E_SOURCE_INVALID)
    if type(payload.body) is not bytes or hashlib.sha256(payload.body).hexdigest() != payload.sha256:
        raise ExternalPayloadRejected(C.E_SERIALIZATION)
    try:
        parsed = json.loads(payload.body.decode("utf-8"))
    except Exception:
        raise ExternalPayloadRejected(C.E_SERIALIZATION) from None
    checked = validate_allowlist(parsed)
    _apply_non_reversibility_rules(checked.fields, checked.fields["session"])
    if _canonical(dict(checked.fields)) != payload.body:
        raise ExternalPayloadRejected(C.E_SERIALIZATION)


def build_canonical_payload(record: Any, setup: Any) -> CanonicalPayload:
    """Stages 2-5 in their only valid order."""
    payload = project(record, setup)
    checked = validate_allowlist(payload.to_wire())
    validated = validate_non_reversibility(checked, expected_session=record.session)
    return serialize(validated)
