"""thesis/splits.py: split normalization "as of market_time" for technical evidence (approved Option B + C guard).

Source data stay RAW. Split records come from the repository's existing corporate-action pipeline
(acquisition/v2: CorporateActionsClient -> identity.resolve -> events.normalise). Ratio convention is the existing
one: q = new_rate / old_rate (events.normalise; forward q > 1, reverse q < 1), and holders' shares are multiplied by q
at the ex-date open (backtest/v2/engine.py Book.apply_events; tr_index uses C(k)*Q). Hence, to express a bar in the
price scale in force at market_time:

    factor(bar) = product of q over APPLIED splits with bar.session < ex_date
    open/high/low/close_adj = raw / factor          volume_adj = raw_volume * factor

A split is APPLIED iff its ex_date session opened at or before market_time (ex_date <= market_time). Later splits are
never applied: earlier history is not rewritten with information from after market_time. Dividends are not applied.

Consistency guard (structured, never repairs): for each applied split, r = close(last bar before ex_date) /
open(first bar on/after ex_date) must satisfy |ln r - ln q| <= SPLIT_MATCH_TOLERANCE; for every other consecutive pair,
|ln r| >= UNEXPLAINED_JUMP_THRESHOLD is an unexplained scale discontinuity. Any finding -> status FAIL.

Limitation (recorded in every SplitNormalization): splits effective by market_time, records retrieved at
research_time; provider point-in-time knowledge is NOT claimed.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from datetime import date, datetime
import math
from typing import Any, Iterable

from thesis.calendar import xnys_schedule
from thesis.canonical import sha256_hex
from thesis.market_input import PriceSeries, SnapshotBar, build_price_series
from thesis.model import SPLIT_ADJUSTED_AS_OF_MARKET_TIME, Bar

SPLIT_SCHEMA_VERSION = "split-normalization/1.0"
METHOD = "thesis.splits.normalize_split_scale+check_split_consistency"
SPLIT_MATCH_TOLERANCE = 0.25              # |ln(observed) - ln(q)|: the overnight move around the ex-date may be ~ +-28%
UNEXPLAINED_JUMP_THRESHOLD = math.log(1.5)  # |ln(close->open)| >= 0.405: >= +50% or <= -33% overnight scale change
LIMITATION = ("splits effective by market_time, records retrieved at research_time; provider point-in-time knowledge "
              "of the corporate-action records is NOT claimed")
GUARD_PASS, GUARD_FAIL = "PASS", "FAIL"


class SplitInputError(ValueError):
    """Split records are missing, mixed, invalid or ambiguous; nothing is guessed."""


@dataclass(frozen=True)
class SplitEvent:
    symbol: str
    ex_date: date
    q: float                       # new_rate / old_rate (repository convention)
    kind: str                      # forward | reverse
    record_id: str
    process_date: date | None


@dataclass(frozen=True)
class SplitInputs:
    """All split events of the queried symbols plus where/when they were retrieved."""
    events: tuple[SplitEvent, ...]
    symbols: tuple[str, ...]
    source: str
    retrieved_at: datetime
    # provenance when committed identity reviews were needed (thesis/ca_review.py); None otherwise
    ca_snapshot: Any = None              # CorporateActionSnapshot
    identity_review: Any = None          # IdentityReviewRecord

    def events_for(self, symbol: str) -> tuple[SplitEvent, ...]:
        if symbol not in self.symbols:
            raise SplitInputError(f"{symbol} was not part of the corporate-action query; absence of splits unknown")
        return tuple(sorted((e for e in self.events if e.symbol == symbol), key=lambda e: (e.ex_date, e.record_id)))


@dataclass(frozen=True)
class GuardItem:
    ex_date: date
    q: float
    observed_ratio: float | None   # close(before) / open(on/after ex_date)
    residual: float | None         # |ln observed - ln q|
    status: str                    # MATCHED | NO_JUMP | NOT_OBSERVABLE | BEFORE_COVERAGE


@dataclass(frozen=True)
class UnexplainedJump:
    session: date                  # session whose open jumped
    observed_ratio: float


@dataclass(frozen=True)
class SplitGuardResult:
    status: str
    splits: tuple[GuardItem, ...]
    unexplained_jumps: tuple[UnexplainedJump, ...]
    match_tolerance: float
    jump_threshold: float


@dataclass(frozen=True)
class SplitNormalization:
    """Provenance of one symbol's normalization; enough to reproduce it exactly from `raw`."""
    schema_version: str
    symbol: str
    market_time: datetime
    research_time: datetime
    raw: PriceSeries                         # raw bars observable at market_time (adjustment "raw")
    events_considered: tuple[SplitEvent, ...]
    applied: tuple[SplitEvent, ...]          # ex_date <= market_time
    excluded_after_market_time: tuple[SplitEvent, ...]
    guard: SplitGuardResult
    corporate_action_source: str
    corporate_actions_retrieved_at: datetime
    normalized_sha256: str                   # SHA-256 of the normalized PriceSeries used by the snapshot
    method: str
    method_sha256: str
    limitation: str


# ------------------------------------------------------------------ ingestion from the existing normaliser

def split_inputs_from_normalised(normalised: dict[str, Any], identity: dict[str, Any], symbols: Iterable[str], *,
                                 source: str, retrieved_at: datetime,
                                 cleared_identity_items: frozenset[str] = frozenset()) -> SplitInputs:
    """Input: acquisition.v2.identity.resolve(...) and acquisition.v2.events.normalise(...) outputs. Only split
    events are taken (dividends are ignored). Blocking findings or identity conflicts touching the symbols reject
    the whole input."""
    syms = tuple(sorted(set(symbols)))
    if not isinstance(retrieved_at, datetime) or retrieved_at.tzinfo is None:
        raise SplitInputError("retrieved_at must be timezone-aware")
    problems = [b for b in normalised.get("blocking", []) if b.get("entity") in syms or "entity" not in b]
    if problems:
        raise SplitInputError(f"blocking corporate-action findings: {problems}")
    if identity.get("conflicts"):
        raise SplitInputError(f"corporate-action identity conflicts: {identity['conflicts']}")
    unverified = identity.get("identity_unverified_records") or []
    if unverified:
        # Fail closed. An item is cleared only by a key produced from an accepted committed review record
        # (thesis/ca_review.py over acquisition/v2/review_records.load); every other unverified record still blocks.
        from thesis.ca_review import item_key
        if any(item_key(u["entity"], u["event_date"], str(u["id"])) not in cleared_identity_items for u in unverified):
            raise SplitInputError("identity-unverified corporate-action records (split ownership cannot be established)")
    out = []
    for e in normalised["events"]:
        if e.get("entity") not in syms or e.get("event") not in ("forward_split", "reverse_split"):
            continue
        q = float(e["q"])
        kind = e["event"].split("_")[0]
        if not math.isfinite(q) or q <= 0 or (kind == "forward" and not q > 1) or (kind == "reverse" and not q < 1):
            raise SplitInputError(f"invalid split ratio in {e.get('id')}")
        out.append(SplitEvent(e["entity"], date.fromisoformat(str(e["ex_date"])[:10]), q, kind, str(e["id"]),
                              date.fromisoformat(str(e["process_date"])[:10]) if e.get("process_date") else None))
    keys = [(e.symbol, e.ex_date) for e in out]
    if len(keys) != len(set(keys)):
        raise SplitInputError("more than one split record for the same symbol and ex_date")
    return SplitInputs(tuple(sorted(out, key=lambda e: (e.symbol, e.ex_date, e.record_id))), syms, source,
                       retrieved_at)


# ------------------------------------------------------------------ pure functions

def is_applicable(ev: SplitEvent, market_time: datetime) -> bool:
    """ex_date <= market_time: the ex_date session must have opened by market_time."""
    sess = xnys_schedule(ev.ex_date, ev.ex_date)
    if not sess or sess[0].session != ev.ex_date:
        raise SplitInputError(f"split {ev.record_id} ex_date {ev.ex_date} is not an XNYS session")
    return sess[0].open_utc <= market_time


def _factor(session: date, applied: tuple[SplitEvent, ...]) -> float:
    f = 1.0
    for e in applied:
        if session < e.ex_date:
            f *= e.q
    return f


def normalize_split_scale(raw: PriceSeries, applied: tuple[SplitEvent, ...]) -> PriceSeries:
    """New PriceSeries in the price scale after all `applied` splits. `raw` is not modified."""
    if raw.adjustment != "raw":
        raise SplitInputError(f"input series must be raw, got {raw.adjustment!r}")
    bars = []
    for sb in raw.bars:
        f = _factor(sb.bar.session, applied)
        b = sb.bar
        bars.append(SnapshotBar(Bar(b.session, b.open / f, b.high / f, b.low / f, b.close / f, b.volume * f),
                                sb.close_utc))
    expected = tuple(sorted({sb.bar.session for sb in raw.bars} | set(raw.missing_sessions)))
    out = build_price_series(symbol=raw.symbol, source=raw.source, adjustment=SPLIT_ADJUSTED_AS_OF_MARKET_TIME,
                             fetched_at=raw.fetched_at, bars=tuple(bars), expected_sessions=expected)
    if (out.coverage_start, out.coverage_end) != (raw.coverage_start, raw.coverage_end):
        raise SplitInputError("normalization changed the coverage window")
    return out


def check_split_consistency(raw: PriceSeries, applied: tuple[SplitEvent, ...]) -> SplitGuardResult:
    bars = [sb.bar for sb in raw.bars]
    used_pairs: set[int] = set()
    items = []
    for e in applied:
        i = next((k for k, b in enumerate(bars) if b.session >= e.ex_date), None)
        if i is None:
            items.append(GuardItem(e.ex_date, e.q, None, None, "NOT_OBSERVABLE"))
            continue
        if i == 0:
            items.append(GuardItem(e.ex_date, e.q, None, None, "BEFORE_COVERAGE"))
            continue
        r = bars[i - 1].close / bars[i].open
        res = abs(math.log(r) - math.log(e.q))
        used_pairs.add(i)
        items.append(GuardItem(e.ex_date, e.q, r, res, "MATCHED" if res <= SPLIT_MATCH_TOLERANCE else "NO_JUMP"))
    jumps = []
    for k in range(1, len(bars)):
        if k in used_pairs:
            continue
        r = bars[k - 1].close / bars[k].open
        if abs(math.log(r)) >= UNEXPLAINED_JUMP_THRESHOLD:
            jumps.append(UnexplainedJump(bars[k].session, r))
    ok = all(it.status in ("MATCHED", "BEFORE_COVERAGE") for it in items) and not jumps
    return SplitGuardResult(GUARD_PASS if ok else GUARD_FAIL, tuple(items), tuple(jumps), SPLIT_MATCH_TOLERANCE,
                            UNEXPLAINED_JUMP_THRESHOLD)


def _method_sha() -> str:
    from thesis.market_input import _files_sha
    return _files_sha("thesis/splits.py")


def build_split_normalization(raw: PriceSeries, inputs: SplitInputs, *, market_time: datetime,
                              research_time: datetime) -> tuple[SplitNormalization, PriceSeries]:
    """Returns (provenance record, normalized series). The guard result is recorded, not enforced, here: callers
    decide (the replay refuses a FAIL)."""
    _check_times(raw, market_time, research_time, inputs.retrieved_at)
    events = inputs.events_for(raw.symbol)
    applied = tuple(e for e in events if is_applicable(e, market_time))
    excluded = tuple(e for e in events if e not in applied)
    guard = check_split_consistency(raw, applied)
    norm = normalize_split_scale(raw, applied)
    rec = SplitNormalization(SPLIT_SCHEMA_VERSION, raw.symbol, market_time, research_time, raw, events, applied,
                             excluded, guard, inputs.source, inputs.retrieved_at, sha256_hex(norm), METHOD,
                             _method_sha(), LIMITATION)
    return rec, norm


def _check_times(raw: PriceSeries, market_time, research_time, retrieved_at) -> None:
    for name, t in (("market_time", market_time), ("research_time", research_time), ("retrieved_at", retrieved_at)):
        if not isinstance(t, datetime) or t.tzinfo is None or t.utcoffset() is None:
            raise SplitInputError(f"{name} must be timezone-aware")
    if research_time < market_time:
        raise SplitInputError("research_time must not be before market_time")
    if retrieved_at > research_time:
        raise SplitInputError("corporate actions retrieved after research_time")
    if any(sb.close_utc > market_time for sb in raw.bars):
        raise SplitInputError("raw series contains bars closing after market_time")


def validate_split_normalization(rec: SplitNormalization) -> PriceSeries:
    """Re-derive everything from the record; returns the normalized series. Raises SplitInputError."""
    if rec.schema_version != SPLIT_SCHEMA_VERSION or rec.method != METHOD or rec.limitation != LIMITATION:
        raise SplitInputError("unknown split-normalization schema/method/limitation")
    _check_times(rec.raw, rec.market_time, rec.research_time, rec.corporate_actions_retrieved_at)
    if rec.symbol != rec.raw.symbol or any(e.symbol != rec.symbol for e in rec.events_considered):
        raise SplitInputError("symbol mismatch in split normalization")
    if tuple(sorted(rec.applied + rec.excluded_after_market_time, key=lambda e: (e.ex_date, e.record_id))) != \
            rec.events_considered:
        raise SplitInputError("applied + excluded must equal the considered events")
    if any(not is_applicable(e, rec.market_time) for e in rec.applied) or \
            any(is_applicable(e, rec.market_time) for e in rec.excluded_after_market_time):
        raise SplitInputError("applied/excluded split partition violates ex_date <= market_time")
    if check_split_consistency(rec.raw, rec.applied) != rec.guard:
        raise SplitInputError("recorded consistency guard is not reproducible")
    norm = normalize_split_scale(rec.raw, rec.applied)
    if sha256_hex(norm) != rec.normalized_sha256:
        raise SplitInputError("normalized series is not reproducible from the raw bars and applied splits")
    return norm


# ------------------------------------------------------------------ strict decoding (artifact round trip)

def split_normalization_from_obj(o: Any) -> SplitNormalization:
    from thesis.market_input_serde import price_series_from_obj
    from thesis.serde import _date, _dt, _list, _num, _opt_date, _str

    def obj(x, cls, where):
        want = {f.name for f in fields(cls)}
        if not isinstance(x, dict) or set(x) != want:
            raise ValueError(f"{where}: fields missing or unexpected")
        return x

    def ev(x, where):
        x = obj(x, SplitEvent, where)
        return SplitEvent(_str(x["symbol"], where), _date(x["ex_date"], where), _num(x["q"], where),
                          _str(x["kind"], where), _str(x["record_id"], where), _opt_date(x["process_date"], where))

    o = obj(o, SplitNormalization, "split_normalization")
    g = obj(o["guard"], SplitGuardResult, "guard")
    items = []
    for i, it in enumerate(_list(g["splits"], "guard.splits")):
        it = obj(it, GuardItem, f"guard.splits[{i}]")
        items.append(GuardItem(_date(it["ex_date"], "x"), _num(it["q"], "q"),
                               None if it["observed_ratio"] is None else _num(it["observed_ratio"], "r"),
                               None if it["residual"] is None else _num(it["residual"], "res"),
                               _str(it["status"], "status")))
    jumps = []
    for i, j in enumerate(_list(g["unexplained_jumps"], "guard.unexplained_jumps")):
        j = obj(j, UnexplainedJump, f"guard.unexplained_jumps[{i}]")
        jumps.append(UnexplainedJump(_date(j["session"], "s"), _num(j["observed_ratio"], "r")))
    guard = SplitGuardResult(_str(g["status"], "status"), tuple(items), tuple(jumps),
                             _num(g["match_tolerance"], "tol"), _num(g["jump_threshold"], "thr"))
    evs = lambda k: tuple(ev(x, f"{k}[{i}]") for i, x in enumerate(_list(o[k], k)))
    return SplitNormalization(
        schema_version=_str(o["schema_version"], "schema"), symbol=_str(o["symbol"], "symbol"),
        market_time=_dt(o["market_time"], "market_time"), research_time=_dt(o["research_time"], "research_time"),
        raw=price_series_from_obj(o["raw"], "raw"), events_considered=evs("events_considered"),
        applied=evs("applied"), excluded_after_market_time=evs("excluded_after_market_time"), guard=guard,
        corporate_action_source=_str(o["corporate_action_source"], "src"),
        corporate_actions_retrieved_at=_dt(o["corporate_actions_retrieved_at"], "retrieved_at"),
        normalized_sha256=_str(o["normalized_sha256"], "sha"), method=_str(o["method"], "method"),
        method_sha256=_str(o["method_sha256"], "method_sha256"), limitation=_str(o["limitation"], "limitation"))


# ------------------------------------------------------------------ Case F: splits inside the outcome window

OUTCOME_BASIS_SCHEMA_VERSION = "outcome-basis/1.0"
OUTCOME_BASIS = "thesis_market_time"
OUTCOME_METHOD = "thesis.splits.to_market_time_basis"
# Thesis Evidence declaring, AT CREATION, how the outcome will be evaluated (no future data): verification requires an
# outcome-basis record exactly when this item is present (older bundles do not carry it and keep their old checks).
OUTCOME_POLICY_KIND = "outcome_basis_policy"
OUTCOME_POLICY_NAME = "split_outcome_window"
OUTCOME_POLICY_VALUE = "thesis_market_time_basis/1.0"
OUTCOME_POLICY_TEXT = ("splits with ex_date in (market_time, expiry] are applied to post-ex-date outcome bars "
                       "(price x q, volume / q, cumulative) so the resolver compares bars and thesis levels on the "
                       "thesis market-time basis; thesis levels are never modified")


@dataclass(frozen=True)
class OutcomeBasisRecord:
    """How the resolver's bars were put on the thesis market-time basis; enough to re-derive the outcome."""
    schema_version: str
    symbol: str
    market_time: datetime
    expires_at: datetime
    thesis_sha256: str
    outcome_sha256: str
    raw_window: PriceSeries                  # RAW bars: session before the first outcome session .. expiry
    window_events: tuple[SplitEvent, ...]    # ex_date session open in (market_time, expires_at], chronological
    factors: tuple[tuple[date, float], ...]  # per raw_window bar: cumulative q of window events with ex_date <= bar
    guard: SplitGuardResult                  # existing guard over raw_window with window_events
    basis: str                               # OUTCOME_BASIS
    method: str
    method_sha256: str


def outcome_window_events(events: Iterable[SplitEvent], market_time: datetime,
                          expires_at: datetime) -> tuple[SplitEvent, ...]:
    """Splits effective after market_time and on/before expiry: (market_time, expires_at] on the ex_date open."""
    out = []
    for e in events:
        if is_applicable(e, market_time):
            continue                                       # already in the market-time normalization
        sess = xnys_schedule(e.ex_date, e.ex_date)[0]
        if sess.open_utc <= expires_at:
            out.append(e)
    return tuple(sorted(out, key=lambda e: (e.ex_date, e.record_id)))


def to_market_time_basis(bars: Iterable[Bar], window_events: tuple[SplitEvent, ...]
                         ) -> tuple[tuple[Bar, ...], tuple[tuple[date, float], ...]]:
    """Inverse expression of normalize_split_scale on the same q convention: a bar on/after an outcome-window ex_date
    is multiplied back into the pre-split (thesis market-time) scale. factor = product of q over window events with
    ex_date <= bar.session (all window q) / _factor(bar) (q of events still ahead of the bar)."""
    total = 1.0
    for e in window_events:
        total *= e.q
    out, factors = [], []
    for b in bars:
        f = total / _factor(b.session, window_events)
        out.append(Bar(b.session, b.open * f, b.high * f, b.low * f, b.close * f, b.volume / f))
        factors.append((b.session, f))
    return tuple(out), tuple(factors)


def build_outcome_basis(*, raw_window: PriceSeries, window_events: tuple[SplitEvent, ...], market_time: datetime,
                        expires_at: datetime, thesis_sha256: str, outcome_sha256: str,
                        guard: SplitGuardResult) -> OutcomeBasisRecord:
    _, factors = to_market_time_basis((sb.bar for sb in raw_window.bars), window_events)
    return OutcomeBasisRecord(OUTCOME_BASIS_SCHEMA_VERSION, raw_window.symbol, market_time, expires_at, thesis_sha256,
                              outcome_sha256, raw_window, window_events, factors, guard, OUTCOME_BASIS, OUTCOME_METHOD,
                              _method_sha())


def validate_outcome_basis(rec: OutcomeBasisRecord) -> tuple[Bar, ...]:
    """Re-derive factors and guard from the raw window; returns the market-time-basis bars."""
    if (rec.schema_version, rec.basis, rec.method) != (OUTCOME_BASIS_SCHEMA_VERSION, OUTCOME_BASIS, OUTCOME_METHOD):
        raise SplitInputError("unknown outcome-basis schema/basis/method")
    if rec.raw_window.adjustment != "raw" or rec.raw_window.symbol != rec.symbol:
        raise SplitInputError("outcome-basis raw window must be the raw series of the thesis symbol")
    if any(e.symbol != rec.symbol for e in rec.window_events) or \
            outcome_window_events(rec.window_events, rec.market_time, rec.expires_at) != rec.window_events:
        raise SplitInputError("outcome-basis events are not exactly the (market_time, expiry] splits")
    adjusted, factors = to_market_time_basis((sb.bar for sb in rec.raw_window.bars), rec.window_events)
    if factors != rec.factors:
        raise SplitInputError("outcome-basis factors are not reproducible")
    if check_split_consistency(rec.raw_window, rec.window_events) != rec.guard or rec.guard.status != GUARD_PASS:
        raise SplitInputError("outcome-window split guard is not reproducible or not PASS")
    return adjusted


def _decode_event(x: Any, where: str) -> SplitEvent:
    from thesis.serde import _date, _num, _opt_date, _str
    if not isinstance(x, dict) or set(x) != {f.name for f in fields(SplitEvent)}:
        raise ValueError(f"{where}: fields missing or unexpected")
    return SplitEvent(_str(x["symbol"], where), _date(x["ex_date"], where), _num(x["q"], where),
                      _str(x["kind"], where), _str(x["record_id"], where), _opt_date(x["process_date"], where))


def _decode_guard(g: Any) -> SplitGuardResult:
    from thesis.serde import _date, _list, _num, _str
    if not isinstance(g, dict) or set(g) != {f.name for f in fields(SplitGuardResult)}:
        raise ValueError("guard: fields missing or unexpected")
    items = []
    for it in _list(g["splits"], "guard.splits"):
        if not isinstance(it, dict) or set(it) != {f.name for f in fields(GuardItem)}:
            raise ValueError("guard.splits: fields missing or unexpected")
        items.append(GuardItem(_date(it["ex_date"], "ex_date"), _num(it["q"], "q"),
                               None if it["observed_ratio"] is None else _num(it["observed_ratio"], "r"),
                               None if it["residual"] is None else _num(it["residual"], "res"),
                               _str(it["status"], "status")))
    jumps = []
    for j in _list(g["unexplained_jumps"], "guard.unexplained_jumps"):
        if not isinstance(j, dict) or set(j) != {f.name for f in fields(UnexplainedJump)}:
            raise ValueError("guard.unexplained_jumps: fields missing or unexpected")
        jumps.append(UnexplainedJump(_date(j["session"], "session"), _num(j["observed_ratio"], "r")))
    return SplitGuardResult(_str(g["status"], "status"), tuple(items), tuple(jumps),
                            _num(g["match_tolerance"], "tol"), _num(g["jump_threshold"], "thr"))


def outcome_basis_from_obj(o: Any) -> OutcomeBasisRecord:
    from thesis.market_input_serde import price_series_from_obj
    from thesis.serde import _date, _dt, _list, _num, _str
    if not isinstance(o, dict) or set(o) != {f.name for f in fields(OutcomeBasisRecord)}:
        raise ValueError("outcome_basis: fields missing or unexpected")
    factors = []
    for i, pair in enumerate(_list(o["factors"], "factors")):
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError(f"factors[{i}] must be a [session, factor] pair")
        factors.append((_date(pair[0], "factors.session"), _num(pair[1], "factors.factor")))
    return OutcomeBasisRecord(
        schema_version=_str(o["schema_version"], "schema"), symbol=_str(o["symbol"], "symbol"),
        market_time=_dt(o["market_time"], "market_time"), expires_at=_dt(o["expires_at"], "expires_at"),
        thesis_sha256=_str(o["thesis_sha256"], "thesis_sha256"), outcome_sha256=_str(o["outcome_sha256"], "o_sha"),
        raw_window=price_series_from_obj(o["raw_window"], "raw_window"),
        window_events=tuple(_decode_event(x, f"window_events[{i}]") for i, x in
                            enumerate(_list(o["window_events"], "window_events"))),
        factors=tuple(factors), guard=_decode_guard(o["guard"]), basis=_str(o["basis"], "basis"),
        method=_str(o["method"], "method"), method_sha256=_str(o["method_sha256"], "method_sha256"))
