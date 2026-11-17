"""tests/test_split_normalization.py: split normalization "as of market_time" (thesis/splits.py) + replay integration.

Synthetic tests always run (no network). Real-data tests use the local pilot artifact (raw Alpaca SIP bars) and the
locally stored Stage R/H corporate-action records; they are skipped when those untracked files are absent.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
import json
import math
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from thesis import Bar, xnys_schedule
from thesis.artifacts import ArtifactStore, verify_replay_bundle
from thesis.canonical import canonical_bytes, sha256_hex
from thesis.journal import ThesisJournal
from thesis.market_input import SnapshotBar, build_price_series, compute_technical, sharia_not_consulted, unavailable_block
from thesis.model import SPLIT_ADJUSTED_AS_OF_MARKET_TIME
from thesis.replay import FIXTURE_RISK_ATR, ReplayError, ReplayIds, price_series_as_of, run_replay
from thesis.splits import (GUARD_FAIL, GUARD_PASS, LIMITATION, SplitEvent, SplitInputError, SplitInputs,
                           build_split_normalization, split_inputs_from_normalised, split_normalization_from_obj,
                           validate_split_normalization)

NY, UTC = ZoneInfo("America/New_York"), timezone.utc
ROOT = Path(__file__).resolve().parent.parent
FETCHED = datetime(2026, 11, 16, 22, 41, tzinfo=UTC)
RESEARCH = FETCHED + timedelta(minutes=5)
SCHED = xnys_schedule(date(2022, 1, 3), date(2024, 6, 28))
SRC = "alpaca:v2/stocks/bars;feed=sip;timeframe=1Day;adjustment=raw"
IDS = ReplayIds(replay_id="2b3c4d5e-0000-4000-8000-000000000001", snapshot_id="2b3c4d5e-0000-4000-8000-000000000002",
                thesis_id="2b3c4d5e-0000-4000-8000-000000000003",
                thesis_event_id="2b3c4d5e-0000-4000-8000-000000000004",
                outcome_event_id="2b3c4d5e-0000-4000-8000-000000000005")


class Clock:
    def __init__(self, start=RESEARCH):
        self.t = start - timedelta(seconds=1)

    def __call__(self):
        self.t += timedelta(seconds=1)
        return self.t


def raw_series(sym="SPLT", split_on=None, q=20.0, jump_on=None):
    bars = []
    for i, s in enumerate(SCHED):
        c = 100.0 * (1 + 0.02 * math.sin(i / 9))
        if split_on is not None and s.session < split_on:
            c *= q
        if jump_on is not None and s.session >= jump_on:
            c *= 0.4                                                      # unexplained -60% scale change
        bars.append(SnapshotBar(Bar(s.session, c, c * 1.01, c * 0.99, c, 1_000_000.0 + i), s.close_utc))
    return build_price_series(symbol=sym, source=SRC, adjustment="raw", fetched_at=FETCHED, bars=tuple(bars),
                              expected_sessions=tuple(s.session for s in SCHED))


def ev(sym, ex, q=20.0, rid="r1"):
    return SplitEvent(sym, ex, q, "forward" if q > 1 else "reverse", rid, ex)


def inputs(*events, symbols=("SPLT", "SPY")):
    return SplitInputs(tuple(events), tuple(sorted(symbols)), "test-ca", FETCHED)


def mt_at(i, hours=1):
    return SCHED[i].close_utc.astimezone(NY) + timedelta(hours=hours)


def atr(series):
    return next(t for t in compute_technical(series) if t.name == "ATR").value


def replay(tmp_path, price, mt, splits, store=None):
    clock = Clock()
    return run_replay(journal=ThesisJournal(tmp_path / "j.jsonl", clock=clock), ids=IDS, market_time=mt, price=price,
                      benchmarks=(raw_series("SPY"),), fundamentals=unavailable_block("t"),
                      sharia=sharia_not_consulted(mt.astimezone(NY).date(), "t"), horizon_sessions=10,
                      research_clock=clock, artifact_store=store, splits=splits)


K = 300                                                                    # index of the split session


# ------------------------------------------------------------------ Test 1 (synthetic): split inside the ATR window

def test_1_split_inside_atr_window_is_normalized(tmp_path):
    raw = raw_series(split_on=SCHED[K].session)
    mt = mt_at(K + 8)
    pit = price_series_as_of(raw, mt)
    before = canonical_bytes(pit)
    rec, norm = build_split_normalization(pit, inputs(ev("SPLT", SCHED[K].session)), market_time=mt,
                                          research_time=RESEARCH)
    assert canonical_bytes(pit) == before                                  # raw bars untouched
    assert rec.guard.status == GUARD_PASS and rec.guard.splits[0].status == "MATCHED"
    assert norm.adjustment == SPLIT_ADJUSTED_AS_OF_MARKET_TIME and norm.source == SRC
    closes = [b.bar.close for b in norm.bars]
    assert max(abs(math.log(a / b)) for a, b in zip(closes, closes[1:])) < 0.1     # one coherent scale
    assert atr(pit) > pit.bars[-1].bar.close and 0 < atr(norm) < 0.05 * norm.bars[-1].bar.close
    r = replay(tmp_path, raw, mt, inputs(ev("SPLT", SCHED[K].session)))
    assert r.thesis.prediction.invalidation > 0 and math.isfinite(r.thesis.prediction.invalidation)
    assert r.snapshot.price.adjustment == SPLIT_ADJUSTED_AS_OF_MARKET_TIME
    with pytest.raises(Exception, match="invalidation must be a finite positive number"):
        replay(tmp_path / "raw", raw, mt, None)                            # unchanged raw behaviour still fails


# ------------------------------------------------------------------ Test 2: future split exclusion

def test_2_future_split_is_not_applied():
    raw = raw_series()                                                     # no jump before market time
    mt = mt_at(K)
    future = ev("SPLT", SCHED[K + 20].session, q=10.0)
    rec, norm = build_split_normalization(price_series_as_of(raw, mt), inputs(future), market_time=mt,
                                          research_time=RESEARCH)
    assert rec.applied == () and rec.excluded_after_market_time == (future,) and rec.guard.status == GUARD_PASS
    assert [b.bar for b in norm.bars] == [b.bar for b in price_series_as_of(raw, mt).bars]   # prices unchanged
    same_day_morning = SCHED[K].open_utc - timedelta(hours=2)              # ex_date session not yet open
    ex_today = ev("SPLT", SCHED[K].session, q=10.0)
    rec2, _ = build_split_normalization(price_series_as_of(raw, same_day_morning), inputs(ex_today),
                                        market_time=same_day_morning, research_time=RESEARCH)
    assert rec2.applied == () and rec2.excluded_after_market_time == (ex_today,)


# ------------------------------------------------------------------ Test 3: old split

def test_3_old_split_applied_consistently():
    raw = raw_series(split_on=SCHED[100].session, q=4.0)
    mt = mt_at(K)
    pit = price_series_as_of(raw, mt)
    rec, norm = build_split_normalization(pit, inputs(ev("SPLT", SCHED[100].session, q=4.0)), market_time=mt,
                                          research_time=RESEARCH)
    assert len(rec.applied) == 1 and rec.guard.status == GUARD_PASS
    for a, b in zip(pit.bars, norm.bars):
        f = 4.0 if a.bar.session < SCHED[100].session else 1.0
        assert b.bar.close == pytest.approx(a.bar.close / f) and b.bar.volume == pytest.approx(a.bar.volume * f)
        assert b.close_utc == a.close_utc
    tech = {(t.name, dict(t.params).get("period")): t.value for t in compute_technical(norm)}
    close = norm.bars[-1].bar.close
    assert 0.8 < tech[("EMA", 200.0)] / close < 1.25                      # EMA200 on the same scale as price


# ------------------------------------------------------------------ Test 4: consistency guard

def test_4_guard_pass_missing_jump_and_unexplained_jump(tmp_path):
    mt = mt_at(K)
    ok, _ = build_split_normalization(price_series_as_of(raw_series(split_on=SCHED[200].session), mt),
                                      inputs(ev("SPLT", SCHED[200].session)), market_time=mt, research_time=RESEARCH)
    assert ok.guard.status == GUARD_PASS
    no_jump, _ = build_split_normalization(price_series_as_of(raw_series(), mt), inputs(ev("SPLT", SCHED[200].session)),
                                           market_time=mt, research_time=RESEARCH)
    assert no_jump.guard.status == GUARD_FAIL and no_jump.guard.splits[0].status == "NO_JUMP"
    unexplained, _ = build_split_normalization(price_series_as_of(raw_series(jump_on=SCHED[200].session), mt),
                                               inputs(), market_time=mt, research_time=RESEARCH)
    assert unexplained.guard.status == GUARD_FAIL
    assert [j.session for j in unexplained.guard.unexplained_jumps] == [SCHED[200].session]
    with pytest.raises(ReplayError, match="guard FAIL"):                    # replay refuses, nothing repaired
        replay(tmp_path, raw_series(jump_on=SCHED[200].session), mt, inputs())


# ------------------------------------------------------------------ Test 5: determinism, provenance, artifacts

def test_5_determinism_and_provenance(tmp_path):
    raw = raw_series(split_on=SCHED[K].session)
    mt = mt_at(K + 8)
    a, na = build_split_normalization(price_series_as_of(raw, mt), inputs(ev("SPLT", SCHED[K].session)),
                                      market_time=mt, research_time=RESEARCH)
    b, nb = build_split_normalization(price_series_as_of(raw, mt), inputs(ev("SPLT", SCHED[K].session)),
                                      market_time=mt, research_time=RESEARCH)
    assert canonical_bytes(a) == canonical_bytes(b) and sha256_hex(na) == sha256_hex(nb) == a.normalized_sha256
    assert a.limitation == LIMITATION and "NOT claimed" in a.limitation and a.research_time == RESEARCH
    assert a.raw.adjustment == "raw" and a.corporate_action_source == "test-ca" and len(a.method_sha256) == 64
    assert split_normalization_from_obj(json.loads(canonical_bytes(a))) == a
    assert validate_split_normalization(a) == na
    with pytest.raises(SplitInputError):
        validate_split_normalization(replace(a, applied=(), excluded_after_market_time=a.applied))
    store = ArtifactStore(tmp_path / "art")
    r = replay(tmp_path, raw, mt, inputs(ev("SPLT", SCHED[K].session)), store=store)
    bundle = verify_replay_bundle(store, ThesisJournal(tmp_path / "j.jsonl").replay(), IDS.thesis_id)
    assert [x.symbol for x in bundle.split_normalizations] == ["SPLT", "SPY"]
    assert any("NOT claimed" in x for x in bundle.context.limitations)
    assert not any(x.startswith("corporate actions are not applied") for x in bundle.context.limitations)


# ------------------------------------------------------------------ Test 6: dividends never adjust prices

def test_6_dividends_ignored_and_mixed_records_rejected():
    split = {"entity": "SPLT", "id": "s1", "ca_type": "forward_splits", "event_date": "2023-03-10",
             "event": "forward_split", "ex_date": "2023-03-10", "q": 20.0, "process_date": "2023-03-10"}
    div = {"entity": "SPLT", "id": "d1", "ca_type": "cash_dividends", "event_date": "2023-05-10",
           "event": "cash_dividend", "ex_date": "2023-05-10", "d": 0.5}
    ok = split_inputs_from_normalised({"events": [split, div], "blocking": []}, {"conflicts": []}, ["SPLT"],
                                      source="t", retrieved_at=FETCHED)
    assert [(e.symbol, e.q) for e in ok.events] == [("SPLT", 20.0)]
    mixed = {"kind": "same_ex_date_split_and_dividend", "entity": "SPLT", "ex_date": "2023-03-10"}
    with pytest.raises(SplitInputError, match="blocking"):
        split_inputs_from_normalised({"events": [split, div], "blocking": [mixed]}, {"conflicts": []}, ["SPLT"],
                                     source="t", retrieved_at=FETCHED)
    with pytest.raises(SplitInputError, match="not part of the corporate-action query"):
        ok.events_for("OTHER")


# ------------------------------------------------------------------ ingestion through the existing pipeline (mocked)

def test_ingestion_reuses_existing_corporate_action_pipeline():
    from acquisition.v2.http import HttpClient
    from data.alpaca_corporate_actions import fetch_split_inputs
    from tests.test_alpaca_history import Resp
    body = {"corporate_actions": {
        "forward_splits": [{"id": "fs1", "symbol": "SPLT", "cusip": "000000001", "new_rate": 20, "old_rate": 1,
                            "ex_date": "2023-03-10", "process_date": "2023-03-10", "record_date": "2023-03-01",
                            "payable_date": "2023-03-09"}],
        "cash_dividends": [{"id": "cd1", "symbol": "SPLT", "cusip": "000000001", "rate": 0.5, "ex_date": "2023-05-10",
                            "process_date": "2023-05-10", "special": False, "foreign": False}]},
        "next_page_token": None}
    calls = []

    def get(url, params=None, headers=None, timeout=None):
        calls.append((url, dict(params)))
        return Resp(200, body)

    http = HttpClient("k", "s", get=get, sleep=lambda s: None)
    si, meta = fetch_split_inputs(http, ["SPLT"], first=date(2022, 1, 3), last=date(2024, 6, 28),
                                  clock=lambda: FETCHED)
    assert calls[0][0] == "https://data.alpaca.markets/v1/corporate-actions"
    assert "FB" in calls[0][1]["symbols"] and calls[0][1]["data_quality"] == "complete"
    assert [(e.symbol, e.ex_date, e.q) for e in si.events] == [("SPLT", date(2023, 3, 10), 20.0)]
    assert si.retrieved_at == FETCHED and meta["counts"]["dividends"] == 1


# ------------------------------------------------------------------ real data (local pilot artifact + stored CA)

PILOT = ROOT / "artifacts" / "pilot_replay" / "pilot_20261116T224056Z" / "batch"
CA_R = ROOT / "data" / "oos_cache" / "protocol_v2" / "stage_r" / "stage_r_20261007T093410Z" / "corporate_actions_complete.json"
CA_H = ROOT / "data" / "oos_cache" / "protocol_v2" / "stage_h" / "stage_h_20261008T100604Z" / "corporate_actions_complete.json"
real = pytest.mark.skipif(not ((PILOT / "journal.jsonl").exists() and CA_R.exists() and CA_H.exists()),
                          reason="local pilot artifact / stored corporate actions not present")
SYMS = ["AAPL", "AMZN", "META", "MSFT", "NVDA", "SPY"]


def stored_split_inputs(path):
    from acquisition.v2 import events as evs
    from acquisition.v2 import identity as idn
    from acquisition.v2.contract import CA_QUERY_ALIASES, PINNED_ALIASES
    recs = json.loads(path.read_text(encoding="utf-8"))["records"]
    q = sorted(set(SYMS) | set(CA_QUERY_ALIASES))
    identity = idn.resolve(recs, SYMS, q, PINNED_ALIASES)
    return split_inputs_from_normalised(evs.normalise(recs, identity), identity, SYMS, source="stored-stage-ca",
                                        retrieved_at=datetime(2026, 10, 8, 10, 6, tzinfo=UTC))


def pilot_bundle(ticker, day):
    st, js = ArtifactStore(PILOT / "artifacts"), ThesisJournal(PILOT / "journal.jsonl").replay()
    s = next(x for x in js.theses if x.record.thesis.ticker == ticker
             and x.record.thesis.created_at.astimezone(NY).date() == day)
    return verify_replay_bundle(st, js, s.record.thesis.thesis_id)


@real
def test_real_amzn_2022_06_16_now_resolves(tmp_path):
    b = pilot_bundle("AMZN", date(2023, 10, 27))                           # raw SIP bars incl. June 2022
    mt = datetime(2022, 6, 16, 17, 0, tzinfo=NY)
    si = stored_split_inputs(CA_R)
    pit = price_series_as_of(b.snapshot.price, mt)
    rec, norm = build_split_normalization(pit, si, market_time=mt, research_time=RESEARCH)
    g = rec.guard.splits[0]
    assert (g.ex_date, g.q, g.status) == (date(2022, 6, 6), 20.0, "MATCHED") and g.observed_ratio == pytest.approx(19.538, abs=1e-3)
    bars = {x.bar.session: x.bar for x in norm.bars}
    assert bars[date(2022, 6, 3)].close == pytest.approx(2447.0 / 20) and bars[date(2022, 6, 6)].open == 125.245
    entry, a = norm.bars[-1].bar.close, atr(norm)
    assert entry == 103.66 and a < 10 and entry - FIXTURE_RISK_ATR * a > 0
    store = ArtifactStore(tmp_path / "art")
    r = run_replay(journal=ThesisJournal(tmp_path / "j.jsonl", clock=Clock()), ids=IDS, market_time=mt,
                   price=b.snapshot.price, benchmarks=(b.snapshot.market_context.series[0],),
                   fundamentals=unavailable_block("t"), sharia=sharia_not_consulted(date(2022, 6, 16), "t"),
                   horizon_sessions=10, research_clock=Clock(), artifact_store=store, splits=si)
    assert r.thesis.prediction.invalidation > 0 and r.outcome is not None
    verify_replay_bundle(store, ThesisJournal(tmp_path / "j.jsonl").replay(), IDS.thesis_id)


@real
def test_real_nvda_2024_08_05_indicators_and_levels_coherent():
    b = pilot_bundle("NVDA", date(2025, 4, 4))                             # raw bars incl. 2021 and 2024 splits
    mt = datetime(2024, 8, 5, 17, 0, tzinfo=NY)
    rec, norm = build_split_normalization(price_series_as_of(b.snapshot.price, mt), stored_split_inputs(CA_H),
                                          market_time=mt, research_time=RESEARCH)
    assert [(e.ex_date, e.q) for e in rec.applied] == [(date(2021, 7, 20), 4.0), (date(2024, 6, 10), 10.0)]
    assert rec.guard.status == GUARD_PASS
    from thesis.market_input import compute_levels
    tech = {(t.name, dict(t.params).get("period")): t.value for t in compute_technical(norm)}
    close = norm.bars[-1].bar.close
    assert close == 100.45 and 0.7 < tech[("EMA", 200.0)] / close < 1.3   # was 522.2 on raw bars
    raw_levels = compute_levels(price_series_as_of(b.snapshot.price, mt)).levels
    levels = compute_levels(norm).levels
    max_high = max(x.bar.high for x in norm.bars)                          # all-time high in market-time units
    assert any(lv.top > 3 * close for lv in raw_levels)                    # raw: pre-split-scale levels (367..589)
    assert levels and max(lv.top for lv in levels) <= max_high < 2 * close  # normalized: within the traded range
