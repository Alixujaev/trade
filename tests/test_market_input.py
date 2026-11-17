"""tests/test_market_input.py: point-in-time Market Input Contract (thesis/market_input.py), synthetic data only.

Sessions come from the local XNYS calendar rules (thesis.calendar.xnys_schedule); prices are synthetic. No market data,
network or external API.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
import math

import pytest

from screening.eligibility import (AKINDA_COMPLIANCE_METHODOLOGY, Eligibility, EligibilityDecision, EligibilityRecord,
                                   RecordStatus, load_registry)
from tests.test_thesis_contract import make_thesis
from thesis import Bar, Evidence, ThesisValidationError, xnys_schedule
from thesis.canonical import canonical_bytes
from thesis.market_input import (MARKET_INPUT_SCHEMA_VERSION, DataQuality, MarketInputError, SnapshotBar,
                                 assess_market_input, build_market_input, build_price_series,
                                 fundamentals_from_edgar_rows, market_input_reference, market_input_sha256,
                                 seal_market_input, sharia_from_decision, sharia_not_consulted, unavailable_block,
                                 validate_market_input, verify_thesis_market_input)

UTC = timezone.utc
SID = "7d3c2b1a-0e9f-4a8b-9c7d-6e5f4a3b2c1d"
SCHED = xnys_schedule(date(2023, 1, 3), date(2024, 1, 5))          # 252 sessions, last close 2024-01-05 21:00Z
LAST_CLOSE = SCHED[-1].close_utc
CREATED = LAST_CLOSE + timedelta(minutes=20)
RETRIEVED = LAST_CLOSE + timedelta(minutes=10)


def series_bars(n=len(SCHED), base=100.0, skip=()):
    out = []
    for i, s in enumerate(SCHED[-n:]):
        if s.session in skip:
            continue
        c = base * (1 + 0.0015 * i) * (1 + 0.03 * math.sin(i / 7))
        o = c * (1 - 0.004 * math.cos(i / 3))
        out.append(SnapshotBar(Bar(s.session, round(o, 4), round(max(o, c) * 1.01, 4), round(min(o, c) * 0.99, 4),
                                   round(c, 4), 1_000_000 + 1000 * (i % 17)), s.close_utc))
    return tuple(out)


def price(symbol="AAPL", n=len(SCHED), skip=(), source="alpaca_sip", adjustment="raw", base=100.0):
    expected = tuple(s.session for s in SCHED[-n:])
    return build_price_series(symbol=symbol, source=source, adjustment=adjustment, fetched_at=RETRIEVED,
                              bars=series_bars(n, base, skip), expected_sessions=expected)


def compliant():
    rec = EligibilityRecord(symbol="AAPL", status=RecordStatus.COMPLIANT, valid_from=date(2023, 12, 1),
                            valid_until=date(2024, 2, 29), methodology=AKINDA_COMPLIANCE_METHODOLOGY,
                            source="akinda_b2b_api_v1", source_ref="sha256:abc", source_date=date(2023, 11, 30),
                            reviewer="owner", reviewed_on=date(2023, 12, 1), note="", line=2)
    return sharia_from_decision(EligibilityDecision("AAPL", date(2024, 1, 5), Eligibility.COMPLIANT,
                                                    "recorded_compliant", rec),
                                registry_source="config/sharia_eligibility.csv", registry_sha256="a" * 64)


EDGAR_ROWS = [
    {"ticker": "AAPL", "cik": "320193", "accession": "0000320193-23-000106", "form": "8-K",
     "filing_date": "2023-11-02", "acceptance_datetime": "2023-11-02T20:30:39.000Z"},
    {"ticker": "AAPL", "cik": "320193", "accession": "0000320193-24-000006", "form": "8-K",
     "filing_date": "2024-02-01", "acceptance_datetime": "2024-02-01T21:30:30.000Z"},   # after creation: excluded
    {"ticker": "MSFT", "cik": "789019", "accession": "0000950170-23-054944", "form": "8-K",
     "filing_date": "2023-10-24", "acceptance_datetime": "2023-10-24T20:05:20.000Z"},   # other ticker: excluded
]


def snapshot(**over):
    kw = dict(snapshot_id=SID, ticker="AAPL", created_at=CREATED, price=price(),
              benchmarks=(price("SPY", base=400.0),),
              fundamentals=fundamentals_from_edgar_rows(EDGAR_ROWS, ticker="AAPL", retrieved_at=RETRIEVED,
                                                        created_at=CREATED, source_ref="test"),
              sharia=compliant())
    kw.update(over)
    return build_market_input(**kw)


def errors(s) -> str:
    with pytest.raises(MarketInputError) as ei:
        validate_market_input(s)
    return " | ".join(ei.value.errors)


# ------------------------------------------------------------------ 1–4: quality states

def test_1_valid_complete_snapshot():
    s = snapshot()
    validate_market_input(s)
    rep = assess_market_input(s)
    assert rep.overall is DataQuality.COMPLETE and rep.errors == ()
    assert s.schema_version == MARKET_INPUT_SCHEMA_VERSION and s.data_as_of == LAST_CLOSE
    assert s.price.coverage_start == SCHED[0].session and s.price.coverage_end == SCHED[-1].session
    names = {(t.subject, t.name) for t in s.technical}
    assert {("AAPL", "ATR"), ("AAPL", "RSI"), ("AAPL", "TREND_REGIME"), ("SPY", "TREND_REGIME")} <= names
    assert all(t.available_at <= s.data_as_of and t.method_sha256 for t in s.technical)
    assert [e.accession for e in s.fundamentals.events] == ["0000320193-23-000106"]
    assert dict(rep.components)["sector_context"] is DataQuality.UNAVAILABLE


def test_2_partial_snapshot_missing_session():
    gap = SCHED[100].session
    s = snapshot(price=price(skip=(gap,)))
    assert s.price.quality is DataQuality.PARTIAL and s.price.missing_sessions == (gap,)
    validate_market_input(s)
    assert assess_market_input(s).overall is DataQuality.PARTIAL


def test_2_partial_snapshot_short_history_trend_unavailable_not_neutral():
    s = snapshot(price=price(n=120), benchmarks=())
    trend = next(t for t in s.technical if t.subject == "AAPL" and t.name == "TREND_REGIME")
    assert trend.quality is DataQuality.UNAVAILABLE and trend.value is None      # never "NEUTRAL" during warmup
    ema200 = next(t for t in s.technical if t.name == "EMA" and dict(t.params)["period"] == 200)
    assert ema200.value is None and ema200.quality is DataQuality.UNAVAILABLE    # never 0.0
    validate_market_input(s)
    assert assess_market_input(s).overall is DataQuality.PARTIAL


def test_3_unavailable_evidence_is_explicit():
    s = snapshot(benchmarks=(), fundamentals=unavailable_block("no fundamentals source consulted"),
                 sharia=sharia_not_consulted(date(2024, 1, 5), "registry not consulted"))
    validate_market_input(s)
    comps = dict(assess_market_input(s).components)
    assert comps["market_context"] is DataQuality.UNAVAILABLE and s.market_context.reason
    assert comps["sector_context"] is DataQuality.UNAVAILABLE and "sector" in s.sector_context.reason
    assert comps["fundamentals"] is DataQuality.UNAVAILABLE and s.fundamentals.events == ()
    assert comps["sharia"] is DataQuality.UNAVAILABLE and s.sharia.status == Eligibility.UNKNOWN.value


def test_4_invalid_snapshots():
    s = snapshot()
    mislabelled = replace(s, price=replace(price(skip=(SCHED[50].session,)), quality=DataQuality.COMPLETE))
    assert "quality" in errors(mislabelled)
    t0 = s.technical[0]
    forged = replace(s, technical=(replace(t0, value=(t0.value or 0) + 1.0),) + s.technical[1:])
    assert "not reproducible" in errors(forged)
    invented_sector = replace(s, sector_context=replace(s.sector_context, quality=DataQuality.COMPLETE))
    assert "sector_context" in errors(invented_sector)
    no_unknown_reason = replace(s, sharia=replace(sharia_not_consulted(date(2024, 1, 5), "x"), reason=""))
    assert "sharia" in errors(no_unknown_reason)
    rep = assess_market_input(forged)
    assert rep.overall is DataQuality.INVALID and rep.errors
    with pytest.raises(MarketInputError):
        seal_market_input(forged)


# ------------------------------------------------------------------ 5–7, 12–13: canonical form and hashing

def test_5_deterministic_serialization():
    assert canonical_bytes(snapshot()) == canonical_bytes(snapshot())


def test_6_deterministic_sha256():
    a, b = seal_market_input(snapshot()), seal_market_input(snapshot())
    assert a.sha256 == b.sha256 == market_input_sha256(snapshot()) and len(a.sha256) == 64


def test_7_meaningful_modification_changes_hash():
    s = snapshot()
    base = market_input_sha256(s)
    b0 = s.price.bars[-1]
    moved = replace(s.price, bars=s.price.bars[:-1] + (replace(b0, bar=replace(b0.bar, close=b0.bar.close + 0.01)),))
    assert market_input_sha256(replace(s, price=moved)) != base
    assert market_input_sha256(replace(s, sharia=replace(s.sharia, source_ref="sha256:def"))) != base
    assert market_input_sha256(replace(s, created_at=s.created_at + timedelta(seconds=1))) != base


def test_12_adjustment_basis_changes_identity():
    a = snapshot()
    b = snapshot(price=price(adjustment="split_adjusted"))
    validate_market_input(b)
    assert market_input_sha256(a) != market_input_sha256(b)


def test_13_source_metadata_changes_identity():
    a = snapshot()
    b = snapshot(price=price(source="yfinance"))
    assert market_input_sha256(a) != market_input_sha256(b)


# ------------------------------------------------------------------ 8–9: point-in-time boundaries

def test_8_future_bar_rejected():
    s = snapshot()
    late = SnapshotBar(Bar(date(2024, 1, 8), 190.0, 191.0, 189.0, 190.5, 1), datetime(2024, 1, 8, 21, 0, tzinfo=UTC))
    with pytest.raises(MarketInputError, match="after"):
        build_market_input(snapshot_id=SID, ticker="AAPL", created_at=CREATED,
                           price=replace(s.price, bars=s.price.bars + (late,), coverage_end=date(2024, 1, 8)),
                           benchmarks=(), fundamentals=s.fundamentals, sharia=s.sharia)
    early_created = replace(s, created_at=LAST_CLOSE - timedelta(hours=1))
    assert "data_as_of must not be after created_at" in errors(early_created)


def test_9_future_evidence_timestamps_rejected():
    s = snapshot()
    ev = s.fundamentals.events[0]
    future_ev = replace(s.fundamentals, events=(replace(ev, available_at=CREATED + timedelta(days=1)),))
    assert "available_at" in errors(replace(s, fundamentals=future_ev))
    late_retrieval = replace(s.fundamentals, events=(replace(ev, retrieved_at=CREATED + timedelta(days=30)),))
    assert "retrieved_at" in errors(replace(s, fundamentals=late_retrieval))
    late_review = replace(s, sharia=replace(s.sharia, reviewed_on=date(2024, 1, 9)))
    assert "reviewed_on" in errors(late_review)
    t0 = s.technical[0]
    future_tech = replace(s, technical=(replace(t0, available_at=CREATED + timedelta(days=1)),) + s.technical[1:])
    assert "available_at" in errors(future_tech)
    with pytest.raises(MarketInputError, match="retrieved_at"):
        fundamentals_from_edgar_rows(EDGAR_ROWS, ticker="AAPL", retrieved_at=CREATED + timedelta(days=1),
                                     created_at=CREATED, source_ref="test")


# ------------------------------------------------------------------ 10: Sharia UNKNOWN stays UNKNOWN

def test_10_missing_sharia_result_stays_unknown(tmp_path):
    p = tmp_path / "sharia.csv"
    p.write_text("symbol,status,valid_from,valid_until,methodology,source,source_ref,source_date,reviewer,"
                 "reviewed_on,note\n", encoding="utf-8")
    reg = load_registry(p)
    d = reg.decide("AAPL", date(2024, 1, 5))
    sh = sharia_from_decision(d, registry_source=str(p), registry_sha256=reg.source_sha256)
    assert sh.status == "UNKNOWN" and sh.reason == "no_record" and sh.quality is DataQuality.UNAVAILABLE
    assert sh.methodology is None and sh.source is None and sh.valid_from is None
    s = snapshot(sharia=sh)
    validate_market_input(s)
    assert s.sharia.status == "UNKNOWN"
    forged = replace(sh, methodology=AKINDA_COMPLIANCE_METHODOLOGY)        # UNKNOWN cannot carry a verdict source
    assert "sharia" in errors(replace(s, sharia=forged))
    assert "sharia" in errors(replace(s, sharia=replace(sh, status="")))


# ------------------------------------------------------------------ 11: thesis reference

def test_11_thesis_references_snapshot_by_hash():
    rec = seal_market_input(snapshot())
    base = make_thesis()
    t = replace(base, evidence=base.evidence + (market_input_reference(rec),))
    verify_thesis_market_input(t, rec)                                       # does not raise
    other = seal_market_input(snapshot(price=price(source="yfinance")))
    with pytest.raises(MarketInputError, match="sha256"):
        verify_thesis_market_input(t, other)
    with pytest.raises(MarketInputError, match="reference"):
        verify_thesis_market_input(base, rec)                                # no reference at all
    from thesis import validate_thesis
    validate_thesis(t)                                                       # Thesis contract unchanged
    with pytest.raises(MarketInputError, match="created_at"):
        verify_thesis_market_input(replace(t, created_at=CREATED - timedelta(minutes=5)), rec)


# ------------------------------------------------------------------ 14: duplicates / ambiguous timestamps

def test_14_duplicate_or_ambiguous_timestamps_rejected():
    s = snapshot()
    bars = s.price.bars
    dup_session = replace(s, price=replace(s.price, bars=bars[:-1] + (bars[-2],)))
    assert "strictly" in errors(dup_session)
    same_close = replace(bars[-1], close_utc=bars[-2].close_utc)
    assert "close_utc" in errors(replace(s, price=replace(s.price, bars=bars[:-1] + (same_close,))))
    wrong_day = replace(bars[-1], close_utc=bars[-1].close_utc + timedelta(days=1))
    assert "close_utc" in errors(replace(s, price=replace(s.price, bars=bars[:-1] + (wrong_day,))))
    dup_ev = replace(s.fundamentals, events=s.fundamentals.events * 2)
    assert "duplicate" in errors(replace(s, fundamentals=dup_ev))


def range_price():
    bars = []
    for i, s in enumerate(SCHED):
        c = 100 * (1 + 0.06 * math.sin(i / 4))
        o = c * (1 - 0.003 * math.cos(i / 3))
        bars.append(SnapshotBar(Bar(s.session, round(o, 4), round(max(o, c) * 1.008, 4), round(min(o, c) * 0.992, 4),
                                    round(c, 4), 1_000_000), s.close_utc))
    return build_price_series(symbol="AAPL", source="alpaca_sip", adjustment="raw", fetched_at=RETRIEVED,
                              bars=tuple(bars), expected_sessions=tuple(x.session for x in SCHED))


def test_levels_reuse_existing_sr_zones_and_are_reproducible():
    s = snapshot(price=range_price())
    lb = s.levels
    assert len(lb.levels) > 0 and lb.method.startswith("levels.support_resistance.detect_sr_zones")
    assert {lv.level_type for lv in lb.levels} == {"SR_SUPPORT", "SR_RESISTANCE"}
    assert all(lv.available_at <= s.data_as_of and lv.confirmed_session <= lb.as_of_session for lv in lb.levels)
    assert dict(lb.params)["min_touches"] == 3
    moved = replace(lb, levels=(replace(lb.levels[0], top=lb.levels[0].top + 0.5),) + lb.levels[1:])
    assert "levels are not reproducible" in errors(replace(s, levels=moved))
    future = replace(lb, levels=(replace(lb.levels[0], available_at=CREATED + timedelta(days=2)),) + lb.levels[1:])
    assert "future level" in errors(replace(s, levels=future))


def test_naive_timestamps_rejected():
    s = snapshot()
    assert "timezone-aware" in errors(replace(s, created_at=datetime(2024, 1, 5, 21, 20)))
