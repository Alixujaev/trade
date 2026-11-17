"""thesis/market_input.py: point-in-time Market Input Contract (v1) — the exact evidence available to a future AI
analyst when a thesis is created. It stores evidence only; interpretation belongs to the thesis (Prediction).

Layers, kept separate:
1. raw market data      PriceSeries (closed 1D bars + source, adjustment basis, coverage, fetched_at)
2. derived technical    TechnicalValue / LevelBlock, recomputed from the supplied bars with EXISTING repository
                        functions only (indicators.*, strategy.trend.compute_trend_regime,
                        levels.support_resistance.detect_sr_zones + active_sr_zones_at); never typed in by hand
3. external fundamental FundamentalBlock: SEC EDGAR 8-K Item 2.02 filing events (acceptance time = availability)
4. Sharia screening     ShariaEvidence from screening.eligibility (UNKNOWN stays UNKNOWN)
5. interpretation       not here (Thesis.prediction)

Supported vs unavailable in this repository (FACT, 2026-11-17):
- market context: only benchmark price series of config.day_universe.MARKET_BENCHMARK_SYMBOLS (SPY, QQQ) and their
  trend regime; no VIX, breadth, macro or news source exists.
- sector context: no sector classification source exists -> always UNAVAILABLE in v1.
- fundamentals: no financial statements, EPS, estimates or ratios exist -> listed in unavailable_fields. The
  earnings calendar (config/earnings_calendar.csv) has no publication timestamps, so its point-in-time availability
  cannot be established and it is not part of the contract.
- Sharia: config/sharia_eligibility.csv (fail-closed registry, Akinda methodology); the registry is currently empty, so
  real snapshots resolve to UNKNOWN.

Point-in-time rules (validate_market_input):
- data_as_of = close instant of the last price bar; data_as_of <= created_at; data_as_of <= price.fetched_at <=
  created_at (a bar fetched before its close may be unfinished).
- every bar is a closed XNYS session: close_utc equals the calendar close (early closes included), sessions strictly
  increase, and bars + missing_sessions equal the calendar sessions of the coverage window exactly.
- every technical value / level carries the session and close instant it was computed at (<= data_as_of) and must
  equal a recomputation from the supplied bars; values that need more history are UNAVAILABLE with value None (never
  0, False or NEUTRAL).
- fundamental events: available_at (SEC acceptance) <= retrieved_at <= created_at. A dataset retrieved after the
  thesis cannot prove it was available, so it is rejected rather than back-filled.
- Sharia: the decision day and the record's reviewed_on must not be after created_at; UNKNOWN carries no verdict
  provenance.

Integrity: canonical serialization and SHA-256 from thesis/canonical.py. This is tamper evidence, not authenticity.
A thesis references a snapshot through one Evidence item (kind "market_input"), so the Thesis contract is unchanged.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum
import hashlib
import math
from pathlib import Path
import uuid
from zoneinfo import ZoneInfo

from config.day_universe import MARKET_BENCHMARK_SYMBOLS
from screening.eligibility import ACCEPTED_METHODOLOGIES, Eligibility, EligibilityDecision
from thesis.canonical import sha256_hex
from thesis.model import ADJUSTMENTS, ASSET_TYPE_US_EQUITY, TIMEFRAME_1D, Bar, Evidence, Thesis
from thesis.validation import TICKER_RE, bar_errors

MARKET_INPUT_SCHEMA_VERSION = "market-input/1.0"
NEW_YORK = ZoneInfo("America/New_York")
ROOT = Path(__file__).resolve().parent.parent
FUNDAMENTAL_KIND_8K_202 = "SEC_8K_ITEM_2_02"
FUNDAMENTALS_UNAVAILABLE_V1 = ("eps_actual", "eps_estimate", "financial_statements", "financial_ratios",
                               "revenue")
SECTOR_UNAVAILABLE_REASON = "no sector classification source exists in the repository (v1)"
MARKET_INPUT_EVIDENCE_KIND = "market_input"
MARKET_INPUT_EVIDENCE_NAME = "market_input_snapshot_sha256"


class DataQuality(str, Enum):
    COMPLETE = "COMPLETE"          # all inputs present for the declared coverage
    PARTIAL = "PARTIAL"            # present, but with gaps, missing history or structurally limited content
    UNAVAILABLE = "UNAVAILABLE"    # not available; recorded explicitly with a reason, never filled in
    INVALID = "INVALID"            # failed validation (reported by assess_market_input; never sealed)


class InputMode(str, Enum):
    """LIVE_POINT_IN_TIME: retrieval must precede creation (fetched_at / retrieved_at <= created_at) - the default.
    HISTORICAL_REPLAY: created_at is a hypothetical past market time; the data were retrieved later, at research
    time, so retrieval is bounded by research_time instead. Every data-time rule (bars, indicators, levels,
    fundamental availability, Sharia decisions <= created_at / data_as_of) is identical in both modes."""
    LIVE_POINT_IN_TIME = "LIVE_POINT_IN_TIME"
    HISTORICAL_REPLAY = "HISTORICAL_REPLAY"


def _retrieval_bound(mode: "InputMode", created: datetime | None, research_time: datetime | None,
                     e: list[str]) -> tuple[datetime | None, str]:
    if mode is InputMode.LIVE_POINT_IN_TIME:
        if research_time is not None:
            e.append("research_time is only meaningful in HISTORICAL_REPLAY mode")
        return created, "created_at"
    if mode is not InputMode.HISTORICAL_REPLAY:
        e.append(f"unknown input mode {mode!r}")
        return created, "created_at"
    if not isinstance(research_time, datetime) or research_time.tzinfo is None or research_time.utcoffset() is None:
        e.append("HISTORICAL_REPLAY requires a timezone-aware research_time")
        return None, "research_time"
    if created is not None and research_time < created:
        e.append("research_time must not be before created_at (market time)")
    return research_time, "research_time"


class MarketInputError(ValueError):
    def __init__(self, errors: list[str]):
        self.errors = tuple(errors)
        super().__init__("invalid market input: " + "; ".join(errors))


# ------------------------------------------------------------------ objects

@dataclass(frozen=True)
class SnapshotBar:
    bar: Bar                       # session-keyed closed daily bar (thesis.model.Bar)
    close_utc: datetime            # the session's actual close instant: when this bar became available


@dataclass(frozen=True)
class PriceSeries:
    symbol: str
    timeframe: str
    source: str                    # provider identifier, e.g. "alpaca_sip"
    adjustment: str                # one of thesis.model.ADJUSTMENTS (recorded, never converted)
    fetched_at: datetime
    coverage_start: date
    coverage_end: date
    bars: tuple[SnapshotBar, ...]
    missing_sessions: tuple[date, ...]
    quality: DataQuality


@dataclass(frozen=True)
class TechnicalValue:
    subject: str                   # ticker or benchmark symbol
    name: str                      # ATR | EMA | RSI | VOLUME_RATIO | TREND_REGIME
    params: tuple[tuple[str, float], ...]
    timeframe: str
    as_of_session: date            # bar the value is computed at
    available_at: datetime         # close instant of that bar
    value: float | str | None      # None only with quality UNAVAILABLE
    quality: DataQuality
    method: str                    # existing repository function
    method_sha256: str             # SHA-256 of the LF-normalised source files the value depends on


@dataclass(frozen=True)
class LevelValue:
    level_type: str                # SR_SUPPORT | SR_RESISTANCE (levels.types.SRZoneKind)
    bottom: float
    top: float
    touch_count: int
    strength: float
    confirmed_session: date        # zone exists only from this bar on (lookahead gating)
    available_at: datetime


@dataclass(frozen=True)
class LevelBlock:
    subject: str
    quality: DataQuality
    as_of_session: date
    available_at: datetime
    levels: tuple[LevelValue, ...]  # active zones at as_of_session (an empty tuple is a valid result)
    params: tuple[tuple[str, float], ...]
    method: str
    method_sha256: str


@dataclass(frozen=True)
class ContextBlock:
    quality: DataQuality
    series: tuple[PriceSeries, ...]
    reason: str


@dataclass(frozen=True)
class FundamentalEvent:
    kind: str                      # SEC_8K_ITEM_2_02
    accession: str
    form: str
    filing_date: date
    available_at: datetime         # SEC acceptance datetime (UTC)
    retrieved_at: datetime         # when the record was obtained
    source: str
    source_ref: str


@dataclass(frozen=True)
class FundamentalBlock:
    quality: DataQuality           # UNAVAILABLE (not consulted) or PARTIAL (EDGAR events only); never COMPLETE in v1
    events: tuple[FundamentalEvent, ...]
    unavailable_fields: tuple[str, ...]
    reason: str


@dataclass(frozen=True)
class ShariaEvidence:
    status: str                    # screening.eligibility.Eligibility value
    reason: str                    # EligibilityDecision.reason, or why the registry was not consulted
    decided_for: date
    methodology: str | None
    source: str | None
    source_ref: str | None
    source_date: date | None
    valid_from: date | None
    valid_until: date | None
    reviewed_on: date | None
    registry_source: str | None
    registry_sha256: str | None

    @property
    def quality(self) -> DataQuality:
        return DataQuality.UNAVAILABLE if self.status == Eligibility.UNKNOWN.value else DataQuality.COMPLETE


@dataclass(frozen=True)
class MarketInputSnapshot:
    snapshot_id: str
    schema_version: str
    ticker: str
    asset_type: str
    created_at: datetime
    data_as_of: datetime
    price: PriceSeries
    technical: tuple[TechnicalValue, ...]
    levels: LevelBlock
    market_context: ContextBlock
    sector_context: ContextBlock
    fundamentals: FundamentalBlock
    sharia: ShariaEvidence


@dataclass(frozen=True)
class MarketInputRecord:
    snapshot: MarketInputSnapshot
    sha256: str


@dataclass(frozen=True)
class QualityReport:
    overall: DataQuality
    components: tuple[tuple[str, DataQuality], ...]
    errors: tuple[str, ...]


# ------------------------------------------------------------------ method versions (existing code only)

def _files_sha(*rel: str) -> str:
    h = hashlib.sha256()
    for r in sorted(rel):
        h.update(r.encode() + b"\0" + (ROOT / r).read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()


def _settings():
    from config import settings as s
    return s


def _methods() -> dict:
    s = _settings()
    return {
        "ATR": ("indicators.atr.compute_atr", ("indicators/atr.py",), (("period", s.ATR_PERIOD),)),
        "EMA": ("indicators.ema.compute_ema", ("indicators/ema.py",), None),
        "RSI": ("indicators.rsi.compute_rsi", ("indicators/rsi.py",), (("period", 14),)),
        "VOLUME_RATIO": ("indicators.volume.volume_ratio", ("indicators/volume.py",),
                         (("period", s.VOLUME_MA_PERIOD),)),
        "TREND_REGIME": ("strategy.trend.compute_trend_regime",
                         ("strategy/trend.py", "indicators/ema.py", "strategy/types.py"),
                         (("fast", s.EMA_FAST_PERIOD), ("mid", s.EMA_MID_PERIOD), ("slow", s.EMA_SLOW_PERIOD))),
        "SR_ZONES": ("levels.support_resistance.detect_sr_zones+active_sr_zones_at",
                     ("levels/support_resistance.py", "levels/types.py", "smc/structure.py", "smc/types.py",
                      "smc/zones.py", "indicators/atr.py"),
                     (("atr_period", s.ATR_PERIOD), ("lookback", s.SWING_LOOKBACK), ("min_touches", s.SR_MIN_TOUCHES),
                      ("tolerance_atr_mult", s.SR_CLUSTER_ATR_MULT), ("tolerance_pct", s.SR_CLUSTER_PCT),
                      ("touch_saturation", s.SR_TOUCH_SATURATION))),
    }


def _frame(series: PriceSeries):
    import pandas as pd
    idx = pd.DatetimeIndex([b.close_utc for b in series.bars], name="datetime").tz_convert("UTC")
    return pd.DataFrame({k: [float(getattr(b.bar, k)) for b in series.bars]
                         for k in ("open", "high", "low", "close", "volume")}, index=idx)


def _finite(x) -> float | None:
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


# ------------------------------------------------------------------ builders (deterministic)

def build_price_series(*, symbol: str, source: str, adjustment: str, fetched_at: datetime,
                       bars: tuple[SnapshotBar, ...], expected_sessions: tuple[date, ...]) -> PriceSeries:
    """expected_sessions: the XNYS sessions of the requested coverage window, in order."""
    have = {b.bar.session for b in bars}
    missing = tuple(d for d in expected_sessions if d not in have)
    quality = (DataQuality.UNAVAILABLE if not bars else DataQuality.COMPLETE if not missing else DataQuality.PARTIAL)
    return PriceSeries(symbol, TIMEFRAME_1D, source, adjustment, fetched_at, expected_sessions[0],
                       expected_sessions[-1], tuple(bars), missing, quality)


def compute_technical(series: PriceSeries, *, benchmark: bool = False) -> tuple[TechnicalValue, ...]:
    from indicators.atr import compute_atr
    from indicators.ema import compute_ema
    from indicators.rsi import compute_rsi
    from indicators.volume import volume_ratio
    from strategy.trend import compute_trend_regime
    if not series.bars:
        return ()
    m = _methods()
    df = _frame(series)
    last = series.bars[-1]
    base_q = DataQuality.COMPLETE if series.quality is DataQuality.COMPLETE else DataQuality.PARTIAL
    out = []

    def add(name, params, value, files_key=None):
        method, files, _ = m[files_key or name]
        q = DataQuality.UNAVAILABLE if value is None else base_q
        out.append(TechnicalValue(series.symbol, name, tuple(sorted((k, float(v)) for k, v in params)), TIMEFRAME_1D,
                                  last.bar.session, last.close_utc, value, q, method, _files_sha(*files)))

    s = _settings()
    ema = {p: _finite(compute_ema(df, p).iloc[-1]) for p in (s.EMA_FAST_PERIOD, s.EMA_MID_PERIOD, s.EMA_SLOW_PERIOD)}
    trend = None
    if all(v is not None for v in ema.values()):
        trend = compute_trend_regime(df, fast=s.EMA_FAST_PERIOD, mid=s.EMA_MID_PERIOD,
                                     slow=s.EMA_SLOW_PERIOD).iloc[-1].name
    add("TREND_REGIME", m["TREND_REGIME"][2], trend)
    if not benchmark:
        add("ATR", m["ATR"][2], _finite(compute_atr(df, s.ATR_PERIOD).iloc[-1]))
        for p, v in ema.items():
            add("EMA", (("period", p),), v)
        add("RSI", m["RSI"][2], _finite(compute_rsi(df, 14).iloc[-1]))
        add("VOLUME_RATIO", m["VOLUME_RATIO"][2], _finite(volume_ratio(df, period=s.VOLUME_MA_PERIOD).iloc[-1]))
    return tuple(out)


def compute_levels(series: PriceSeries) -> LevelBlock:
    from levels.support_resistance import active_sr_zones_at, detect_sr_zones
    method, files, params = _methods()["SR_ZONES"]
    s = _settings()
    df = _frame(series)
    last = series.bars[-1]
    zones = active_sr_zones_at(detect_sr_zones(df, lookback=s.SWING_LOOKBACK, min_touches=s.SR_MIN_TOUCHES,
                                               tolerance_atr_mult=s.SR_CLUSTER_ATR_MULT,
                                               tolerance_pct=s.SR_CLUSTER_PCT, atr_period=s.ATR_PERIOD,
                                               touch_saturation=s.SR_TOUCH_SATURATION), len(df) - 1)
    levels = tuple(sorted((LevelValue("SR_" + z.kind.name, float(z.bottom), float(z.top), int(z.touch_count),
                                      float(z.strength), series.bars[z.confirmed_index_pos].bar.session,
                                      series.bars[z.confirmed_index_pos].close_utc) for z in zones),
                          key=lambda v: (v.confirmed_session, v.level_type, v.bottom, v.top)))
    q = DataQuality.COMPLETE if series.quality is DataQuality.COMPLETE else DataQuality.PARTIAL
    return LevelBlock(series.symbol, q, last.bar.session, last.close_utc, levels,
                      tuple(sorted((k, float(v)) for k, v in params)), method, _files_sha(*files))


def context_block(series: tuple[PriceSeries, ...], reason: str = "") -> ContextBlock:
    if not series:
        return ContextBlock(DataQuality.UNAVAILABLE, (), reason or "no benchmark series supplied")
    q = DataQuality.COMPLETE if all(x.quality is DataQuality.COMPLETE for x in series) else DataQuality.PARTIAL
    return ContextBlock(q, tuple(sorted(series, key=lambda x: x.symbol)), reason)


def sector_block() -> ContextBlock:
    return ContextBlock(DataQuality.UNAVAILABLE, (), SECTOR_UNAVAILABLE_REASON)


def unavailable_block(reason: str) -> FundamentalBlock:
    return FundamentalBlock(DataQuality.UNAVAILABLE, (), FUNDAMENTALS_UNAVAILABLE_V1, reason)


def fundamentals_from_edgar_rows(rows, *, ticker: str, retrieved_at: datetime, created_at: datetime,
                                 source_ref: str, source: str = "SEC EDGAR submissions",
                                 mode: InputMode = InputMode.LIVE_POINT_IN_TIME, research_time: datetime | None = None) -> FundamentalBlock:
    """Rows shaped like artifacts/pead_events/item202_count/events.csv. Only events of `ticker` accepted at or before
    created_at are kept. LIVE: a retrieval after created_at cannot establish availability and is refused.
    HISTORICAL_REPLAY: retrieval is bounded by research_time; availability is still bounded by created_at."""
    errs: list[str] = []
    bound, bound_name = _retrieval_bound(mode, created_at, research_time, errs)
    if errs:
        raise MarketInputError(errs)
    if retrieved_at > bound:
        raise MarketInputError([f"fundamentals retrieved_at {retrieved_at.isoformat()} is after {bound_name}; "
                                f"point-in-time availability cannot be established"])
    evs = []
    for r in rows:
        if r["ticker"] != ticker:
            continue
        acc = datetime.fromisoformat(r["acceptance_datetime"].replace("Z", "+00:00"))
        if acc > created_at:
            continue
        evs.append(FundamentalEvent(FUNDAMENTAL_KIND_8K_202, r["accession"], r["form"],
                                    date.fromisoformat(r["filing_date"]), acc, retrieved_at, source, source_ref))
    evs.sort(key=lambda e: (e.available_at, e.accession))
    return FundamentalBlock(DataQuality.PARTIAL, tuple(evs), FUNDAMENTALS_UNAVAILABLE_V1,
                            "EDGAR 8-K Item 2.02 filing events only; no structured financial data source")


def sharia_from_decision(decision: EligibilityDecision, *, registry_source: str, registry_sha256: str) -> ShariaEvidence:
    r = decision.record
    return ShariaEvidence(
        status=decision.status.value, reason=decision.reason, decided_for=decision.day,
        methodology=r.methodology if r else None, source=r.source if r else None,
        source_ref=r.source_ref if r else None, source_date=r.source_date if r else None,
        valid_from=r.valid_from if r else None, valid_until=r.valid_until if r else None,
        reviewed_on=r.reviewed_on if r else None, registry_source=registry_source, registry_sha256=registry_sha256)


def sharia_not_consulted(day: date, reason: str) -> ShariaEvidence:
    return ShariaEvidence(Eligibility.UNKNOWN.value, reason, day, None, None, None, None, None, None, None, None, None)


def build_market_input(*, snapshot_id: str, ticker: str, created_at: datetime, price: PriceSeries,
                       benchmarks: tuple[PriceSeries, ...] = (), fundamentals: FundamentalBlock,
                       sharia: ShariaEvidence, mode: InputMode = InputMode.LIVE_POINT_IN_TIME, research_time: datetime | None = None) -> MarketInputSnapshot:
    if not isinstance(price, PriceSeries) or not price.bars:
        raise MarketInputError(["price.bars must not be empty: a thesis needs market data"])
    tech = compute_technical(price) + tuple(t for b in sorted(benchmarks, key=lambda x: x.symbol)
                                            for t in compute_technical(b, benchmark=True))
    snap = MarketInputSnapshot(
        snapshot_id=snapshot_id, schema_version=MARKET_INPUT_SCHEMA_VERSION, ticker=ticker,
        asset_type=ASSET_TYPE_US_EQUITY, created_at=created_at,
        data_as_of=price.bars[-1].close_utc if price.bars else created_at, price=price,
        technical=_sorted_technical(tech), levels=compute_levels(price),
        market_context=context_block(tuple(benchmarks)), sector_context=sector_block(), fundamentals=fundamentals,
        sharia=sharia)
    validate_market_input(snap, mode=mode, research_time=research_time)
    return snap


def _sorted_technical(tech) -> tuple[TechnicalValue, ...]:
    return tuple(sorted(tech, key=lambda t: (t.subject, t.name, t.params)))


# ------------------------------------------------------------------ validation

def _aware(name: str, x, e: list[str]) -> bool:
    if not isinstance(x, datetime):
        e.append(f"{name} must be a datetime")
        return False
    if x.tzinfo is None or x.utcoffset() is None:
        e.append(f"{name} must be timezone-aware")
        return False
    return True


def _series_errors(p: str, s: PriceSeries, data_as_of: datetime | None, retrieval_bound: datetime | None,
                   bound_name: str = "created_at") -> list[str]:
    from thesis.calendar import xnys_schedule
    e: list[str] = []
    if not isinstance(s, PriceSeries):
        return [f"{p} must be a PriceSeries"]
    if s.timeframe != TIMEFRAME_1D:
        e.append(f"{p}.timeframe must be {TIMEFRAME_1D}")
    if not isinstance(s.source, str) or not s.source.strip():
        e.append(f"{p}.source is required")
    if s.adjustment not in ADJUSTMENTS:
        e.append(f"{p}.adjustment must be one of {ADJUSTMENTS}")
    if not s.bars:
        e.append(f"{p}.bars must not be empty")
        return e
    e.extend(bar_errors(f"{p}.bars", [b.bar if isinstance(b, SnapshotBar) else b for b in s.bars]))
    if e:
        return e
    if not (isinstance(s.coverage_start, date) and isinstance(s.coverage_end, date)) or s.coverage_start > s.coverage_end:
        return e + [f"{p}.coverage window is invalid"]
    sched = {x.session: x for x in xnys_schedule(s.coverage_start, s.coverage_end)}
    prev_close = None
    for i, b in enumerate(s.bars):
        if not _aware(f"{p}.bars[{i}].close_utc", b.close_utc, e):
            continue
        x = sched.get(b.bar.session)
        if x is None:
            e.append(f"{p}.bars[{i}] session {b.bar.session} is not an XNYS session inside the coverage window")
        elif b.close_utc != x.close_utc:
            e.append(f"{p}.bars[{i}].close_utc does not match the XNYS close of {b.bar.session} (ambiguous timestamp)")
        if prev_close is not None and b.close_utc <= prev_close:
            e.append(f"{p}.bars[{i}].close_utc is not strictly increasing")
        prev_close = b.close_utc
        if data_as_of is not None and b.close_utc > data_as_of:
            e.append(f"{p}.bars[{i}] closes after data_as_of (future bar)")
    have = [b.bar.session for b in s.bars]
    if sorted(set(have) | set(s.missing_sessions)) != sorted(sched) or set(have) & set(s.missing_sessions):
        e.append(f"{p}: bars + missing_sessions do not equal the XNYS sessions of the coverage window")
    want_q = DataQuality.COMPLETE if not s.missing_sessions else DataQuality.PARTIAL
    if s.quality is not want_q:
        e.append(f"{p}.quality is {getattr(s.quality, 'value', s.quality)} but the data are {want_q.value}")
    if _aware(f"{p}.fetched_at", s.fetched_at, e):
        if prev_close is not None and s.fetched_at < s.bars[-1].close_utc:
            e.append(f"{p}.fetched_at is before the last bar closed (unfinished bar)")
        if retrieval_bound is not None and s.fetched_at > retrieval_bound:
            e.append(f"{p}.fetched_at is after {bound_name}")
    return e


def validate_market_input(s: MarketInputSnapshot, *, mode: InputMode = InputMode.LIVE_POINT_IN_TIME,
                          research_time: datetime | None = None) -> None:
    e: list[str] = []
    if not isinstance(s, MarketInputSnapshot):
        raise MarketInputError(["object is not a MarketInputSnapshot"])
    try:
        if str(uuid.UUID(s.snapshot_id)) != s.snapshot_id:
            e.append("snapshot_id must be a canonical lowercase UUID string")
    except (ValueError, TypeError, AttributeError):
        e.append("snapshot_id must be a UUID string")
    if s.schema_version != MARKET_INPUT_SCHEMA_VERSION:
        e.append(f"schema_version must be {MARKET_INPUT_SCHEMA_VERSION}")
    if not isinstance(s.ticker, str) or not TICKER_RE.match(s.ticker):
        e.append("ticker must be an upper-case US equity symbol")
    if s.asset_type != ASSET_TYPE_US_EQUITY:
        e.append(f"asset_type must be {ASSET_TYPE_US_EQUITY}")
    created_ok = _aware("created_at", s.created_at, e)
    asof_ok = _aware("data_as_of", s.data_as_of, e)
    created = s.created_at if created_ok else None
    asof = s.data_as_of if asof_ok else None
    if created and asof and asof > created:
        e.append("data_as_of must not be after created_at")
    bound, bound_name = _retrieval_bound(mode, created, research_time, e)
    # raw price
    if isinstance(s.price, PriceSeries) and s.price.symbol != s.ticker:
        e.append("price.symbol must equal ticker")
    pe = _series_errors("price", s.price, asof, bound, bound_name)
    e.extend(pe)
    if not pe and asof and s.price.bars[-1].close_utc != asof:
        e.append("data_as_of must equal the close instant of the last price bar")
    # market / sector context
    mc = s.market_context
    for i, b in enumerate(mc.series):
        if b.symbol not in MARKET_BENCHMARK_SYMBOLS:
            e.append(f"market_context.series[{i}].symbol {b.symbol!r} is not a repository benchmark")
        e.extend(_series_errors(f"market_context.series[{i}]", b, asof, bound, bound_name))
    if mc != context_block(tuple(mc.series), mc.reason) or (mc.quality is DataQuality.UNAVAILABLE and not mc.reason):
        e.append("market_context.quality/order is inconsistent with its series")
    if s.sector_context != sector_block():
        e.append("sector_context must be UNAVAILABLE (no sector classification source in v1)")
    # derived evidence: timestamps, then reproducibility from the supplied bars
    for i, t in enumerate(s.technical):
        if _aware(f"technical[{i}].available_at", t.available_at, e) and asof and t.available_at > asof:
            e.append(f"technical[{i}].available_at is after data_as_of (future indicator)")
        if (t.value is None) != (t.quality is DataQuality.UNAVAILABLE):
            e.append(f"technical[{i}]: value None must coincide with quality UNAVAILABLE")
    keys = [(t.subject, t.name, t.params) for t in s.technical]
    if len(keys) != len(set(keys)):
        e.append("technical contains duplicate (subject, name, params)")
    lb = s.levels
    if isinstance(lb, LevelBlock):
        for i, lv in enumerate(lb.levels):
            if _aware(f"levels[{i}].available_at", lv.available_at, e) and asof and lv.available_at > asof:
                e.append(f"levels[{i}].available_at is after data_as_of (future level)")
    if not pe and not any("market_context.series" in x for x in e):
        expected = _sorted_technical(compute_technical(s.price) + tuple(
            t for b in mc.series for t in compute_technical(b, benchmark=True)))
        if tuple(s.technical) != expected:
            e.append("technical values are not reproducible from the supplied bars with the recorded methods")
        if lb != compute_levels(s.price):
            e.append("levels are not reproducible from the supplied bars with the recorded method")
    # fundamentals
    f = s.fundamentals
    if f.quality not in (DataQuality.UNAVAILABLE, DataQuality.PARTIAL):
        e.append("fundamentals.quality must be UNAVAILABLE or PARTIAL in v1 (no structured fundamentals source)")
    if f.quality is DataQuality.UNAVAILABLE and f.events:
        e.append("fundamentals marked UNAVAILABLE must not carry events")
    if not f.reason or tuple(f.unavailable_fields) != FUNDAMENTALS_UNAVAILABLE_V1:
        e.append("fundamentals must state a reason and the v1 unavailable_fields")
    accs = [ev.accession for ev in f.events]
    if len(accs) != len(set(accs)):
        e.append("fundamentals contains duplicate accession numbers")
    if list(f.events) != sorted(f.events, key=lambda ev: (ev.available_at, ev.accession)):
        e.append("fundamentals.events must be ordered by (available_at, accession)")
    for i, ev in enumerate(f.events):
        p = f"fundamentals.events[{i}]"
        if ev.kind != FUNDAMENTAL_KIND_8K_202 or not ev.accession or not ev.source:
            e.append(f"{p}: kind/accession/source invalid")
        ok_a = _aware(f"{p}.available_at", ev.available_at, e)
        ok_r = _aware(f"{p}.retrieved_at", ev.retrieved_at, e)
        if ok_a and created and ev.available_at > created:
            e.append(f"{p}.available_at is after created_at (future fundamental)")
        if ok_r and bound and ev.retrieved_at > bound:
            e.append(f"{p}.retrieved_at is after {bound_name} (availability cannot be established)")
        if ok_a and ok_r and ev.available_at > ev.retrieved_at:
            e.append(f"{p}.available_at is after retrieved_at")
    # sharia
    e.extend(_sharia_errors(s.sharia, created))
    if e:
        raise MarketInputError(e)


def _sharia_errors(sh: ShariaEvidence, created: datetime | None) -> list[str]:
    e: list[str] = []
    if not isinstance(sh, ShariaEvidence):
        return ["sharia must be ShariaEvidence"]
    if sh.status not in {x.value for x in Eligibility}:
        return [f"sharia.status {sh.status!r} is not a screening.eligibility status"]
    if not sh.reason:
        e.append("sharia.reason is required")
    cday = created.astimezone(NEW_YORK).date() if created else None
    if not isinstance(sh.decided_for, date) or (cday and sh.decided_for > cday):
        e.append("sharia.decided_for must be a date not after created_at")
    prov = (sh.methodology, sh.source, sh.source_ref, sh.source_date, sh.valid_from, sh.valid_until, sh.reviewed_on)
    if sh.status == Eligibility.UNKNOWN.value:
        if any(v is not None for v in prov):
            e.append("sharia: UNKNOWN must not carry verdict provenance (no record applies)")
    else:
        if sh.methodology not in ACCEPTED_METHODOLOGIES or not sh.source or not sh.source_ref:
            e.append("sharia: a decided status needs an accepted methodology, source and source_ref")
        if not (isinstance(sh.valid_from, date) and isinstance(sh.valid_until, date)
                and sh.valid_from <= sh.decided_for <= sh.valid_until):
            e.append("sharia: decided_for must lie inside the record's validity window")
        if not isinstance(sh.reviewed_on, date) or (cday and sh.reviewed_on > cday):
            e.append("sharia.reviewed_on must be a date not after created_at")
        if not sh.registry_source or not isinstance(sh.registry_sha256, str) or len(sh.registry_sha256) != 64:
            e.append("sharia: registry_source and registry_sha256 are required for a decided status")
    if sh.registry_source is not None and (not isinstance(sh.registry_sha256, str) or len(sh.registry_sha256) != 64):
        e.append("sharia.registry_sha256 is required when a registry was consulted")
    return e


# ------------------------------------------------------------------ quality, sealing, thesis link

def assess_market_input(s: MarketInputSnapshot, *, mode: InputMode = InputMode.LIVE_POINT_IN_TIME, research_time: datetime | None = None) -> QualityReport:
    try:
        validate_market_input(s, mode=mode, research_time=research_time)
    except MarketInputError as exc:
        return QualityReport(DataQuality.INVALID, (), exc.errors)
    tq = (DataQuality.UNAVAILABLE if not s.technical else
          DataQuality.COMPLETE if all(t.quality is DataQuality.COMPLETE for t in s.technical) else DataQuality.PARTIAL)
    comps = (("price", s.price.quality), ("technical", tq), ("levels", s.levels.quality),
             ("market_context", s.market_context.quality), ("sector_context", s.sector_context.quality),
             ("fundamentals", s.fundamentals.quality), ("sharia", s.sharia.quality))
    core = (s.price.quality, tq, s.levels.quality)
    overall = DataQuality.COMPLETE if all(q is DataQuality.COMPLETE for q in core) else DataQuality.PARTIAL
    return QualityReport(overall, comps, ())


def market_input_sha256(s: MarketInputSnapshot) -> str:
    return sha256_hex(s)


def seal_market_input(s: MarketInputSnapshot, *, mode: InputMode = InputMode.LIVE_POINT_IN_TIME, research_time: datetime | None = None) -> MarketInputRecord:
    validate_market_input(s, mode=mode, research_time=research_time)
    return MarketInputRecord(s, market_input_sha256(s))


def market_input_reference(record: MarketInputRecord) -> Evidence:
    """The Evidence item a thesis carries to reference the exact snapshot (backward compatible: no Thesis change)."""
    return Evidence(kind=MARKET_INPUT_EVIDENCE_KIND, name=MARKET_INPUT_EVIDENCE_NAME, value=record.sha256,
                    source=MARKET_INPUT_SCHEMA_VERSION, as_of=record.snapshot.data_as_of,
                    note=record.snapshot.snapshot_id)


def verify_thesis_market_input(thesis: Thesis, record: MarketInputRecord) -> None:
    e: list[str] = []
    if market_input_sha256(record.snapshot) != record.sha256:
        raise MarketInputError(["market input record sha256 does not match its snapshot (modified after sealing)"])
    refs = [x for x in thesis.evidence if x.kind == MARKET_INPUT_EVIDENCE_KIND and x.name == MARKET_INPUT_EVIDENCE_NAME]
    if not refs:
        raise MarketInputError(["thesis has no market input reference"])
    if len(refs) > 1:
        e.append("thesis has more than one market input reference")
    elif refs[0].value != record.sha256:
        e.append("thesis market input reference sha256 differs from the snapshot")
    s = record.snapshot
    if thesis.ticker != s.ticker:
        e.append("thesis ticker differs from the snapshot ticker")
    if s.created_at > thesis.created_at:
        e.append("snapshot created_at is after the thesis created_at")
    if thesis.snapshot.data_as_of != s.data_as_of:
        e.append("thesis snapshot data_as_of differs from the market input data_as_of")
    if e:
        raise MarketInputError(e)
