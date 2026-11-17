"""tests/test_replay_batch.py: batch historical replay (thesis/batch.py) — PIPELINE VALIDATION EXPERIMENT.

Synthetic bars are served through the Alpaca adapter with a MOCKED transport; every ticker is built to force one
classification. No network. A module-scoped batch is reused because each replay re-validates its snapshot.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
import math
import os
import socket
import stat
from zoneinfo import ZoneInfo

import pytest

from data.alpaca_history import AlpacaDailyBars, EmptyDataError
from tests.test_alpaca_history import CREDS, Fake, z
from acquisition.v2.sessions import label_for
from thesis import xnys_schedule
from thesis.artifacts import ArtifactStore, verify_replay_bundle
from thesis.batch import (CLASSIFICATIONS, ERROR, PURPOSE, TITLE, BatchInputs, ExperimentManifest, ManifestError,
                          ManifestIntegrityError, build_manifest, load_manifest, manifest_sha256, run_batch,
                          validate_manifest, write_manifest)
from thesis.journal import ThesisJournal
from thesis.market_input import sharia_not_consulted, unavailable_block

NY, UTC = ZoneInfo("America/New_York"), timezone.utc
SCHED = xnys_schedule(date(2023, 4, 3), date(2024, 6, 28))
HISTORY_START = SCHED[0].session
MT1, MT2 = datetime(2024, 5, 1, 16, 0, tzinfo=NY), datetime(2024, 5, 8, 16, 0, tzinfo=NY)
E1, E2 = date(2024, 5, 2), date(2024, 5, 9)                 # first session after each market time
CREATED = datetime(2026, 11, 16, 19, 0, tzinfo=UTC)
FETCHED = datetime(2026, 11, 16, 19, 30, tzinfo=UTC)
RESEARCH = datetime(2026, 11, 16, 20, 0, tzinfo=UTC)
SOURCE = "alpaca:v2/stocks/bars;feed=sip;timeframe=1Day;adjustment=raw"
EXP_ID = "3f2b1c0d-9e8f-4a7b-8c6d-5e4f3a2b1c0d"
UNIVERSE = ("TGT", "INV", "AMB", "EXP", "GAP", "END", "BAD")
EXPECTED = {"AMB": ["AMBIGUOUS"] * 2, "BAD": [ERROR] * 2, "EXP": ["EXPIRED"] * 2, "GAP": ["MISSING_DATA"] * 2,
            "INV": ["INVALIDATED"] * 2, "TGT": ["TARGET_HIT"] * 2,
            # END at MT2: the ticker's data stop on 2024-05-03, so data_as_of is that close while the benchmark has
            # bars up to MT2; the existing MarketInput rule (benchmark bars <= data_as_of) rejects the snapshot ->
            # explicit ERROR / DATA_VALIDATION, not a silent pass and not a crash of the batch.
            "END": ["INSUFFICIENT_DATA", ERROR]}


def raw(d: date, i: int, kind: str) -> dict:
    c = round(100 + 0.2 * math.sin(i / 3), 4)
    o, h, l = c, c + 1.0, c - 1.0
    if d in (E1, E2) and kind in ("TGT", "AMB"):
        o, c, h = 100.0, 100.0, 106.0
        l = 96.0 if kind == "AMB" else 99.5
    elif d in (E1, E2) and kind == "INV":
        o, c, h, l = 100.0, 100.0, 100.5, 96.0
    return {"t": z(label_for(d)), "o": o, "h": h, "l": l, "c": c, "v": 1_000_000 + i}


def bars_for(kind: str) -> list[dict]:
    if kind == "BAD":
        return []
    out = []
    for i, s in enumerate(SCHED):
        if kind == "GAP" and s.session in (E1, E2):
            continue
        if kind == "END" and s.session > date(2024, 5, 3):
            break
        out.append(raw(s.session, i, kind))
    return out


def fetch(symbol: str, kind: str | None = None):
    a = AlpacaDailyBars(CREDS, get=Fake(bars_for(kind or symbol), symbol=symbol, page_size=500),
                        sleep=lambda s: None, clock=lambda: FETCHED)
    return a.fetch(symbol, first_session=HISTORY_START, as_of=FETCHED).price


def inputs() -> BatchInputs:
    return BatchInputs(
        price_for=lambda t: fetch(t),
        benchmarks=(fetch("SPY", "EXP"),),
        fundamentals_for=lambda t, mt, rt: unavailable_block("not consulted in the pipeline validation experiment"),
        sharia_for=lambda t, mt: sharia_not_consulted(mt.astimezone(NY).date(), "not consulted (pipeline validation)"))


class Clock:
    def __init__(self, start=RESEARCH):
        self.t = start

    def __call__(self):
        self.t += timedelta(seconds=1)
        return self.t


def manifest(**over):
    kw = dict(experiment_id=EXP_ID, universe=UNIVERSE, market_times=(MT2, MT1), horizon_sessions=10,
              data_source=SOURCE, history_start=HISTORY_START, created_at=CREATED)
    kw.update(over)
    return build_manifest(**kw)


def run(tmp, m=None, clock=None, inp=None):
    m = m or manifest()
    sha = write_manifest(m, tmp / "manifest.json")
    return run_batch(manifest_path=tmp / "manifest.json", expected_manifest_sha256=sha, out_dir=tmp / "out",
                     inputs=inp or inputs(), research_clock=clock or Clock())


@pytest.fixture(scope="module")
def batch(tmp_path_factory):
    d = tmp_path_factory.mktemp("batch")
    return d, run(d)


# ------------------------------------------------------------------ 1–5: manifest

def test_1_manifest_validation():
    m = manifest()
    validate_manifest(m)
    assert m.universe == tuple(sorted(UNIVERSE)) and m.market_times == (MT1, MT2) and m.purpose == PURPOSE
    with pytest.raises(ManifestError, match="ticker format"):
        manifest(universe=("AAPL", "msft"))
    with pytest.raises(ManifestError, match="horizon_sessions"):
        manifest(horizon_sessions=0)
    with pytest.raises(ManifestError, match="sorted"):
        validate_manifest(replace(m, universe=("TGT", "AMB")))
    with pytest.raises(ManifestError, match="fixture_rule"):
        validate_manifest(replace(m, fixture_rule="entry=open"))
    with pytest.raises(ManifestError, match="historical_data_mode"):
        validate_manifest(replace(m, historical_data_mode="exact"))


def test_2_deterministic_manifest_hash():
    a, b = manifest(), manifest(universe=tuple(reversed(UNIVERSE)), market_times=(MT1.astimezone(UTC), MT2))
    assert manifest_sha256(a) == manifest_sha256(b) and len(manifest_sha256(a)) == 64
    assert manifest_sha256(manifest(horizon_sessions=11)) != manifest_sha256(a)


def test_3_duplicate_ticker_rejected():
    with pytest.raises(ManifestError, match="duplicate tickers"):
        manifest(universe=("AAPL", "MSFT", "AAPL"))
    with pytest.raises(ManifestError, match="duplicate tickers"):
        validate_manifest(replace(manifest(), universe=("AAPL", "AAPL")))


def test_4_duplicate_market_time_rejected():
    with pytest.raises(ManifestError, match="duplicate market_times"):
        manifest(market_times=(MT1, MT1.astimezone(UTC)))                 # same instant, other zone


@pytest.mark.parametrize("bad,needle", [
    (datetime(2024, 5, 1, 16, 0), "timezone-aware"),
    (datetime(2024, 5, 1, 12, 0, tzinfo=NY), "inside an open XNYS session"),
    (datetime(2027, 1, 4, 18, 0, tzinfo=NY), "future"),
    (datetime(2023, 4, 3, 18, 0, tzinfo=NY), "history_start"),
])
def test_5_invalid_market_time_rejected(bad, needle):
    with pytest.raises(ManifestError, match=needle):
        manifest(market_times=(bad,))


# ------------------------------------------------------------------ 6–13: execution and classification

def test_6_deterministic_ticker_by_date_ordering(batch):
    _, r = batch
    order = [(s.ticker, s.market_time) for s in r.replays]
    assert order == [(t, mt) for t in sorted(UNIVERSE) for mt in (MT1, MT2)]


def test_7_one_failure_does_not_hide_other_replays(batch):
    _, r = batch
    bad = [s for s in r.replays if s.ticker == "BAD"]
    assert [s.classification for s in bad] == [ERROR, ERROR]
    assert all(s.error_category == "DATA_SOURCE" and s.error_stage == "fetch" and s.error_type == "EmptyDataError"
               for s in bad)
    msgs = [x.error_message for x in r.executions if x.ticker == "BAD"]
    assert all(m and "BAD" in m for m in msgs)                             # reproducible failure context
    assert sum(1 for s in r.replays if s.classification != ERROR) == 11
    end_mt2 = next(s for s in r.replays if s.ticker == "END" and s.market_time == MT2)
    assert (end_mt2.error_category, end_mt2.error_stage, end_mt2.error_type) == ("DATA_VALIDATION", "replay",
                                                                                 "MarketInputError")


def test_8_9_artifacts_and_verification_for_every_successful_replay(batch):
    d, r = batch
    store, state = ArtifactStore(d / "out" / "artifacts"), ThesisJournal(d / "out" / "journal.jsonl").replay()
    for s, x in zip(r.replays, r.executions):
        if s.classification == ERROR:
            assert x.artifacts_persisted == 0 and not s.verified
            continue
        assert x.artifacts_persisted == 4 and s.verified
        b = verify_replay_bundle(store, state, x.thesis_id)                # independently re-verifiable
        assert b.thesis_sha256 == x.thesis_sha256 and b.outcome_sha256s == (x.outcome_sha256,)
        assert b.context.market_time == s.market_time


@pytest.mark.parametrize("ticker", sorted(EXPECTED))
def test_10_to_13_classifications(batch, ticker):
    _, r = batch
    got = [s.classification for s in r.replays if s.ticker == ticker]
    assert got == EXPECTED[ticker]
    for s in r.replays:
        if s.ticker == ticker and s.classification in ("MISSING_DATA", "INSUFFICIENT_DATA", "AMBIGUOUS"):
            assert s.realized_r is None                                    # never scored as a loss
        if s.ticker == ticker and s.classification == "MISSING_DATA":
            assert s.missing_sessions and s.missing_sessions[0] in (E1, E2)


def test_14_batch_summary_correctness(batch):
    _, r = batch
    sm = r.semantic
    assert sm["coverage"] == {"requested": 14, "executed": 14, "completed": 11, "failed": 3, "missing_data": 2,
                              "insufficient_data": 1, "error_categories": {"DATA_SOURCE": 2, "DATA_VALIDATION": 1}}
    assert sm["resolution"] == {"target_hit": 2, "invalidated": 2, "expired": 2, "ambiguous": 2,
                                "unresolved_non_final": 3}
    assert sm["integrity"] == {"verification_passed": 11, "verification_failed": 0, "reference_mismatch": 0}
    dq = sm["data_quality"]
    assert dq["sharia_unknown"] == 11 and dq["fundamentals_unavailable"] == 11
    # BAD fetch x2 + GAP at MT2 (its missing 2024-05-02 bar is inside the MT2 history; at MT1 it lies in the future)
    assert dq["price_coverage_failures"] == 2 + 1
    assert sm["timing"] == {"market_time_first": MT1, "market_time_last": MT2}
    assert r.execution["integrity"]["artifacts_persisted"] == 44
    fx = sm["fixture_outcome_mechanics"]
    assert fx["n_scored"] == 6 and fx["target_hit_share"] == pytest.approx(2 / 6)


# ------------------------------------------------------------------ 15–16: manifest link and determinism

def test_15_manifest_hash_linked_and_enforced(batch, tmp_path):
    d, r = batch
    sha = manifest_sha256(manifest())
    assert r.manifest_sha256 == sha == r.semantic["manifest_sha256"] == r.execution["manifest_sha256"]
    assert load_manifest(d / "manifest.json", sha) == manifest()
    assert (d / "out" / "semantic_result.json").exists() and (d / "out" / "execution_metadata.json").exists()
    with pytest.raises(ManifestIntegrityError, match="modified"):
        run_batch(manifest_path=d / "manifest.json", expected_manifest_sha256="0" * 64, out_dir=tmp_path / "o",
                  inputs=inputs(), research_clock=Clock())
    assert not (tmp_path / "o" / "journal.jsonl").exists()                # nothing ran


def test_15_manifest_changed_during_execution_aborts(tmp_path):
    m = manifest(universe=("EXP", "TGT"), market_times=(MT1,))
    path = tmp_path / "manifest.json"
    sha = write_manifest(m, path)

    def price_for(t):
        if t == "EXP":                                                      # tamper after the first fetch
            os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
            path.write_bytes(path.read_bytes().replace(b'"horizon_sessions":10.0', b'"horizon_sessions":12.0'))
        return fetch(t)

    inp = replace(inputs(), price_for=price_for)
    with pytest.raises(ManifestIntegrityError, match="modified"):
        run_batch(manifest_path=path, expected_manifest_sha256=sha, out_dir=tmp_path / "out", inputs=inp,
                  research_clock=Clock())


def test_16_same_manifest_same_semantic_result(batch, tmp_path):
    d, a = batch
    b = run(tmp_path / "b")
    assert b.semantic == a.semantic and b.semantic_sha256 == a.semantic_sha256
    tree = lambda root: sorted((str(p.relative_to(root)), p.read_bytes()) for p in root.rglob("*.json"))
    assert tree(tmp_path / "b" / "out" / "artifacts") == tree(d / "out" / "artifacts")   # same clock -> same hashes
    c = run(tmp_path / "c", clock=Clock(RESEARCH + timedelta(days=3)))     # different research time
    assert c.semantic == a.semantic and c.semantic_sha256 == a.semantic_sha256
    assert [x.thesis_sha256 for x in c.executions] != [x.thesis_sha256 for x in a.executions]
    assert [x.thesis_id for x in c.executions] == [x.thesis_id for x in a.executions]   # ids stable


# ------------------------------------------------------------------ 17–18

def test_17_no_network(tmp_path, monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("network access attempted")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    import requests
    monkeypatch.setattr(requests, "get", refuse)
    r = run(tmp_path, m=manifest(universe=("TGT",), market_times=(MT1,)))
    assert [s.classification for s in r.replays] == ["TARGET_HIT"]


def test_18_fixture_results_not_labelled_as_strategy_performance(batch):
    _, r = batch
    sm = r.semantic
    assert sm["title"] == TITLE and "PIPELINE VALIDATION EXPERIMENT" in sm["title"]
    assert "NOT strategy performance" in sm["title"] and "must not be read as a trading edge" in sm["disclaimer"]
    assert sm["fixture_outcome_mechanics"]["interpretation"].startswith("NOT STRATEGY PERFORMANCE")
    assert not {"win_rate", "mean_r", "performance", "edge"} & set(sm)       # no top-level performance figures
    assert set(CLASSIFICATIONS) == {"TARGET_HIT", "INVALIDATED", "EXPIRED", "AMBIGUOUS", "MISSING_DATA",
                                    "INSUFFICIENT_DATA", ERROR}
