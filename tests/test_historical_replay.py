"""tests/test_historical_replay.py: HISTORICAL_REPLAY experiment (thesis/replay.py, thesis/replay_context.py).

Bars are retrieved through the Alpaca adapter with a MOCKED transport (tests.test_alpaca_history.Fake). market_time is
2024-05-01 16:00 America/New_York; research_time is 2026-11-17 01:00 Asia/Tashkent. No network.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
import json
import socket
from zoneinfo import ZoneInfo

import pytest

from data.alpaca_history import AlpacaDailyBars
from screening.eligibility import (AKINDA_COMPLIANCE_METHODOLOGY, Eligibility, EligibilityDecision, EligibilityRecord,
                                   RecordStatus)
from tests.test_alpaca_history import CREDS, Fake, raw_bar
from thesis import OutcomeStatus, xnys_schedule
from thesis.journal import JOURNAL_SCHEMA_VERSION_REPLAY, JournalLifecycleError, ThesisJournal
from thesis.market_input import (DataQuality, InputMode, MarketInputError, build_market_input,
                                 fundamentals_from_edgar_rows, sharia_from_decision, validate_market_input)
from thesis.replay import ReplayError, ReplayIds, price_series_as_of, run_replay
from thesis.replay_context import RECONSTRUCTED, ReplayContextError, validate_replay_context

NY, TASHKENT, UTC = ZoneInfo("America/New_York"), ZoneInfo("Asia/Tashkent"), timezone.utc
MARKET_TIME = datetime(2024, 5, 1, 16, 0, tzinfo=NY)
RESEARCH_START = datetime(2026, 11, 17, 1, 0, tzinfo=TASHKENT)
FETCHED = RESEARCH_START - timedelta(minutes=5)
SCHED = xnys_schedule(date(2023, 4, 3), date(2024, 6, 28))
IDS = ReplayIds(replay_id="11111111-1111-4111-8111-111111111111", snapshot_id="22222222-2222-4222-8222-222222222222",
                thesis_id="33333333-3333-4333-8333-333333333333",
                thesis_event_id="44444444-4444-4444-8444-444444444444",
                outcome_event_id="55555555-5555-4555-8555-555555555555")


class ResearchClock:
    """Returns RESEARCH_START on the first call, then one second later on every call."""

    def __init__(self, start=RESEARCH_START):
        self.t = start - timedelta(seconds=1)

    def __call__(self):
        self.t += timedelta(seconds=1)
        return self.t


def retrieve(symbol="AAPL", skip=()):
    bars = [raw_bar(s.session, i) for i, s in enumerate(SCHED) if s.session not in skip]
    a = AlpacaDailyBars(CREDS, get=Fake(bars, symbol=symbol, page_size=200), sleep=lambda s: None,
                        clock=lambda: FETCHED)
    return a.fetch(symbol, first_session=SCHED[0].session, as_of=FETCHED).price


def sharia(reviewed_on=date(2024, 4, 15)):
    rec = EligibilityRecord(symbol="AAPL", status=RecordStatus.COMPLIANT, valid_from=date(2024, 4, 1),
                            valid_until=date(2024, 6, 30), methodology=AKINDA_COMPLIANCE_METHODOLOGY,
                            source="akinda_b2b_api_v1", source_ref="sha256:abc", source_date=date(2024, 3, 31),
                            reviewer="owner", reviewed_on=reviewed_on, note="", line=2)
    return sharia_from_decision(EligibilityDecision("AAPL", date(2024, 5, 1), Eligibility.COMPLIANT,
                                                    "recorded_compliant", rec),
                                registry_source="config/sharia_eligibility.csv", registry_sha256="b" * 64)


EDGAR = [{"ticker": "AAPL", "cik": "320193", "accession": "0000320193-24-000006", "form": "8-K",
          "filing_date": "2024-02-01", "acceptance_datetime": "2024-02-01T21:30:30.000Z"},
         {"ticker": "AAPL", "cik": "320193", "accession": "0000320193-24-000069", "form": "8-K",
          "filing_date": "2024-05-02", "acceptance_datetime": "2024-05-02T20:30:43.000Z"}]   # after market_time


def fundamentals():
    return fundamentals_from_edgar_rows(EDGAR, ticker="AAPL", retrieved_at=FETCHED, created_at=MARKET_TIME,
                                        source_ref="test", mode=InputMode.HISTORICAL_REPLAY,
                                        research_time=RESEARCH_START)


def replay(tmp_path, name="j.jsonl", ids=IDS, price=None, horizon=10):
    clock = ResearchClock()
    j = ThesisJournal(tmp_path / name, clock=clock)
    r = run_replay(journal=j, ids=ids, market_time=MARKET_TIME, price=price or retrieve(),
                   benchmarks=(retrieve("SPY"),), fundamentals=fundamentals(), sharia=sharia(),
                   horizon_sessions=horizon, research_clock=clock)
    return r, j


def pit_snapshot(**over):
    kw = dict(snapshot_id=IDS.snapshot_id, ticker="AAPL", created_at=MARKET_TIME,
              price=price_series_as_of(retrieve(), MARKET_TIME), benchmarks=(), fundamentals=fundamentals(),
              sharia=sharia(), mode=InputMode.HISTORICAL_REPLAY, research_time=RESEARCH_START)
    kw.update(over)
    return build_market_input(**kw)


def replay_errors(s) -> str:
    with pytest.raises(MarketInputError) as ei:
        validate_market_input(s, mode=InputMode.HISTORICAL_REPLAY, research_time=RESEARCH_START)
    return " | ".join(ei.value.errors)


# ------------------------------------------------------------------ 1, 6, 7, 9

def test_1_9_replay_with_market_time_before_research_time(tmp_path):
    r, j = replay(tmp_path)
    assert r.market_time == MARKET_TIME and r.research_time == RESEARCH_START and r.research_time > r.market_time
    assert r.data_as_of == datetime(2024, 5, 1, 20, 0, tzinfo=UTC)          # 2024-05-01 close (EDT)
    assert r.data_quality is DataQuality.COMPLETE
    assert r.outcome_status in OutcomeStatus and r.resolved_at > r.research_time
    s = j.replay().get(IDS.thesis_id)
    assert s.lifecycle == "RESOLVED" and s.record.thesis.prediction.direction.value == "LONG"
    assert s.record.sha256 == r.thesis_sha256


def test_6_research_time_never_becomes_market_time(tmp_path):
    r, j = replay(tmp_path)
    st = j.replay().get(IDS.thesis_id)
    assert st.record.thesis.created_at == MARKET_TIME
    assert r.snapshot.created_at == MARKET_TIME and r.snapshot.price.fetched_at == FETCHED   # not back-dated
    assert st.replay_context.market_time == MARKET_TIME and st.replay_context.research_time == RESEARCH_START
    with pytest.raises(ReplayError, match="research_time"):
        run_replay(journal=ThesisJournal(tmp_path / "x.jsonl"), ids=IDS, market_time=MARKET_TIME, price=retrieve(),
                   benchmarks=(), fundamentals=fundamentals(), sharia=sharia(), horizon_sessions=10,
                   research_clock=lambda: MARKET_TIME - timedelta(days=1))


def test_7_replay_is_explicitly_reconstructed(tmp_path):
    r, j = replay(tmp_path)
    ctx = j.replay().get(IDS.thesis_id).replay_context
    assert r.historical_data_mode == ctx.historical_data_mode == RECONSTRUCTED
    assert r.replay_mode == ctx.mode == "HISTORICAL_REPLAY"
    assert any("asof" in x for x in r.limitations) and any("current historical dataset" in x for x in r.limitations)
    with pytest.raises(ReplayContextError, match="historical_data_mode"):
        validate_replay_context(replace(ctx, historical_data_mode="exact_point_in_time"))


# ------------------------------------------------------------------ 2–5: no future information in the snapshot

def test_2_future_bar_rejected_from_thesis_snapshot():
    full = retrieve()                                                      # contains bars after market_time
    with pytest.raises(MarketInputError, match="data_as_of must not be after created_at"):
        pit_snapshot(price=full)
    trunc = price_series_as_of(full, MARKET_TIME)
    assert trunc.bars[-1].bar.session == date(2024, 5, 1) and trunc.coverage_end == date(2024, 5, 1)
    assert all(b.close_utc <= MARKET_TIME for b in trunc.bars) and trunc.quality is DataQuality.COMPLETE


def test_3_future_technical_evidence_rejected():
    s = pit_snapshot()
    t0 = s.technical[0]
    bad = replace(s, technical=(replace(t0, available_at=MARKET_TIME + timedelta(days=1)),) + s.technical[1:])
    assert "future indicator" in replay_errors(bad)


def test_4_future_fundamental_evidence_rejected():
    s = pit_snapshot()
    assert [e.accession for e in s.fundamentals.events] == ["0000320193-24-000006"]   # 2024-05-02 filing excluded
    ev = s.fundamentals.events[0]
    bad = replace(s, fundamentals=replace(s.fundamentals,
                                          events=(replace(ev, available_at=MARKET_TIME + timedelta(hours=1)),)))
    assert "future fundamental" in replay_errors(bad)


def test_5_future_sharia_evidence_rejected():
    with pytest.raises(MarketInputError, match="reviewed_on"):              # rejected while building
        pit_snapshot(sharia=sharia(reviewed_on=date(2024, 5, 2)))
    s = pit_snapshot()
    assert "decided_for" in replay_errors(replace(s, sharia=replace(s.sharia, decided_for=date(2024, 5, 3))))


# ------------------------------------------------------------------ 8: live validation unchanged

def test_8_live_point_in_time_validation_remains_strict():
    s = pit_snapshot()                                                     # valid as a replay
    validate_market_input(s, mode=InputMode.HISTORICAL_REPLAY, research_time=RESEARCH_START)
    with pytest.raises(MarketInputError, match="fetched_at is after created_at"):
        validate_market_input(s)                                           # LIVE default: retrieval after creation
    with pytest.raises(MarketInputError, match="only meaningful in HISTORICAL_REPLAY"):
        validate_market_input(s, research_time=RESEARCH_START)
    with pytest.raises(MarketInputError, match="requires a timezone-aware research_time"):
        validate_market_input(s, mode=InputMode.HISTORICAL_REPLAY)
    with pytest.raises(MarketInputError, match="fetched_at is after research_time"):
        validate_market_input(s, mode=InputMode.HISTORICAL_REPLAY, research_time=FETCHED - timedelta(minutes=1))
    with pytest.raises(MarketInputError, match="retrieved_at"):
        fundamentals_from_edgar_rows(EDGAR, ticker="AAPL", retrieved_at=FETCHED, created_at=MARKET_TIME,
                                     source_ref="t")                       # LIVE: retrieved after market_time


# ------------------------------------------------------------------ 10, 12, 13, 14: outcome

def test_10_outcome_uses_only_post_market_time_bars(tmp_path):
    r, _ = replay(tmp_path)
    o = r.outcome
    assert o.ignored_before == 1                                           # the 2024-05-01 bar (used by the thesis)
    assert 1 <= o.bars_evaluated <= 10 and o.resolving_session > date(2024, 5, 1)
    assert r.thesis.expires_at == xnys_schedule(date(2024, 5, 2), date(2024, 5, 16))[9].close_utc
    # bars after expiry do not change anything
    late = [s.session for s in SCHED if s.session > date(2024, 5, 20)]
    r2, _ = replay(tmp_path, "j2.jsonl", price=retrieve(skip=tuple(late)))
    assert r2.outcome == o


def test_12_13_deterministic_with_fixed_ids(tmp_path):
    a, _ = replay(tmp_path, "a.jsonl")
    b, _ = replay(tmp_path, "b.jsonl")
    assert a == b
    assert (tmp_path / "a.jsonl").read_bytes() == (tmp_path / "b.jsonl").read_bytes()
    other = ReplayIds(replay_id="66666666-6666-4666-8666-666666666666", snapshot_id="77777777-7777-4777-8777-777777777777",
                      thesis_id="88888888-8888-4888-8888-888888888888",
                      thesis_event_id="99999999-9999-4999-8999-999999999999",
                      outcome_event_id="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
    c, _ = replay(tmp_path, "c.jsonl", ids=other)
    assert c.snapshot_sha256 != a.snapshot_sha256                          # differs only through the unique ids …
    from thesis.market_input import market_input_sha256
    assert market_input_sha256(replace(c.snapshot, snapshot_id=IDS.snapshot_id)) == a.snapshot_sha256
    assert c.thesis.prediction == a.thesis.prediction and c.outcome.status == a.outcome.status
    assert c.outcome.realized_r == a.outcome.realized_r


@pytest.mark.parametrize("kind,status", [("gap", OutcomeStatus.MISSING_DATA), ("end", OutcomeStatus.INSUFFICIENT_DATA)])
def test_14_missing_future_bars_are_not_losses(tmp_path, kind, status):
    after = [s.session for s in SCHED if s.session > date(2024, 5, 1)]
    skip = (after[1],) if kind == "gap" else tuple(after[2:])
    r, j = replay(tmp_path, price=retrieve(skip=skip))
    assert r.outcome_status is status and r.realized_r is None and not r.outcome.is_final
    st = j.replay().get(IDS.thesis_id)
    assert st.outcome.status is status and st.lifecycle == "RESOLVED"


# ------------------------------------------------------------------ 11: journal keeps both clocks

def test_11_journal_preserves_market_and_research_time(tmp_path):
    r, j = replay(tmp_path)
    lines = j.path.read_bytes().splitlines()
    ev = json.loads(lines[0])
    assert ev["schema_version"] == JOURNAL_SCHEMA_VERSION_REPLAY and ev["event_type"] == "THESIS_CREATED"
    ctx = ev["payload"]["replay_context"]
    assert ctx["market_time"] == "2024-05-01T20:00:00.000000Z"
    assert ctx["research_time"] == "2026-11-16T20:00:00.000000Z"            # 01:00 Asia/Tashkent
    assert ev["payload"]["thesis"]["created_at"] == ctx["market_time"]
    assert ev["event_timestamp"] >= ctx["research_time"]
    assert json.loads(lines[1])["schema_version"] == "thesis-journal/1.0"   # outcome events unchanged


def test_journal_rejects_inconsistent_replay_context(tmp_path):
    r, _ = replay(tmp_path)
    j2 = ThesisJournal(tmp_path / "k.jsonl", clock=ResearchClock())
    from thesis import seal_thesis
    from thesis.replay_context import ReplayContext
    ctx = ReplayContext(replay_id=IDS.replay_id, schema_version="historical-replay/1.0", mode="HISTORICAL_REPLAY",
                        historical_data_mode=RECONSTRUCTED, market_time=MARKET_TIME, research_time=RESEARCH_START,
                        data_as_of=r.data_as_of, outcome_window_start=MARKET_TIME,
                        outcome_window_end=r.thesis.expires_at, ticker="AAPL", snapshot_sha256=r.snapshot_sha256,
                        data_source=r.snapshot.price.source, limitations=r.limitations)
    shifted = replace(ctx, market_time=MARKET_TIME - timedelta(days=1), outcome_window_start=MARKET_TIME - timedelta(days=1))
    with pytest.raises(JournalLifecycleError, match="replay"):
        j2.append_thesis(seal_thesis(r.thesis), replay_context=shifted)
    with pytest.raises(JournalLifecycleError, match="replay reference"):
        j2.append_thesis(seal_thesis(r.thesis))                             # replay thesis without its context
    j2.append_thesis(seal_thesis(r.thesis), replay_context=ctx)            # the consistent context is accepted


# ------------------------------------------------------------------ 15: no external API

def test_15_no_external_api_called(tmp_path, monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("network access attempted")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    import requests
    monkeypatch.setattr(requests, "get", refuse)
    r, _ = replay(tmp_path)
    assert r.thesis_id == IDS.thesis_id
