"""tests/test_case_f_outcome_window_split.py: REGRESSION tests for Case F (split inside the outcome window).

Policy under test (thesis/splits.py, thesis/replay.py): thesis levels stay on the market-time basis; splits with
ex_date in (market_time, expiry] are applied to post-ex-date outcome bars (price x q, volume / q, cumulative) before
the resolver; a split effective by market_time stays in the market-time normalization (never adjusted twice); splits
after expiry are irrelevant. The raw outcome window is guarded with the existing split guard; a FAIL raises instead of
resolving mixed-basis bars. `reference()` below is an independent test-side computation of the expected outcome.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from thesis import Bar, OutcomeStatus, resolve, xnys_schedule
from thesis.artifacts import ArtifactStore, BundleConsistencyError, verify_replay_bundle
from thesis.journal import ThesisJournal
from thesis.market_input import SnapshotBar, build_price_series, sharia_not_consulted, unavailable_block
from thesis.replay import ReplayError, ReplayIds, run_replay
from thesis.splits import OUTCOME_POLICY_KIND, SplitEvent, SplitInputs

NY, UTC = ZoneInfo("America/New_York"), timezone.utc
SCHED = xnys_schedule(date(2023, 1, 3), date(2024, 6, 28))
K = 300                                              # market_time = 1h after the close of SCHED[K]
MT = SCHED[K].close_utc.astimezone(NY) + timedelta(hours=1)
FETCHED = datetime(2026, 11, 17, 0, 0, tzinfo=UTC)
SRC = "alpaca:v2/stocks/bars;feed=sip;timeframe=1Day;adjustment=raw"
IDS = ReplayIds(*[f"4d5e6f70-0000-4000-8000-00000000000{i}" for i in range(1, 6)])
FLAT = (100.0, 101.0, 99.0, 100.0)


def w(n: int) -> date:
    """n-th session relative to market time (1 = first outcome session; <= 0 = history)."""
    return SCHED[K + n].session


class Clock:
    def __init__(self):
        self.t = FETCHED + timedelta(minutes=1)

    def __call__(self):
        self.t += timedelta(seconds=1)
        return self.t


def series(prices: dict[int, tuple[float, float, float, float]] | None = None, splits=(), sym="CASEF"):
    """`prices`: market-time-scale (o, h, l, c) per relative session n (default flat 100: ATR 2, entry 100,
    invalidation 98, target 104). `splits`: [(n, q)]. Raw = market-time price * prod(q for splits with n < s) /
    prod(q for splits with s >= 1): history before a pre-market split is on the old scale, bars on/after a window
    split are on the new one."""
    prices = prices or {}
    window_q = 1.0
    for s, q in splits:
        if s >= 1:
            window_q *= q
    bars = []
    for i, ses in enumerate(SCHED):
        n = i - K
        o, h, l, c = prices.get(n, FLAT)
        f = 1.0
        for s, q in splits:
            if n < s:
                f *= q
        f /= window_q
        bars.append(SnapshotBar(Bar(ses.session, o * f, h * f, l * f, c * f, 1_000_000.0 / f), ses.close_utc))
    return build_price_series(symbol=sym, source=SRC, adjustment="raw", fetched_at=FETCHED, bars=tuple(bars),
                              expected_sessions=tuple(s.session for s in SCHED))


def split_inputs(splits=()):
    ev = tuple(SplitEvent("CASEF", w(n), q, "forward" if q > 1 else "reverse", f"casef-{n}", w(n)) for n, q in splits)
    return SplitInputs(ev, ("CASEF", "SPY"), "alpaca:v1/corporate-actions;data_quality=complete", FETCHED)


def replay(tmp_path, raw, splits, store=None):
    clock = Clock()
    return run_replay(journal=ThesisJournal(tmp_path / "j.jsonl", clock=clock), ids=IDS, market_time=MT, price=raw,
                      benchmarks=(series(sym="SPY"),), fundamentals=unavailable_block("case F"),
                      sharia=sharia_not_consulted(MT.date(), "case F"), horizon_sessions=10, research_clock=clock,
                      artifact_store=store, splits=splits)


def reference(r, prices):
    """Independent expectation: resolve the same thesis on the market-time-scale prices directly."""
    sched = xnys_schedule(MT.date(), r.thesis.expires_at.astimezone(NY).date())
    k0 = SCHED.index(next(s for s in SCHED if s.session == sched[0].session)) - K
    bars = [Bar(s.session, *prices.get(k0 + j, FLAT), 1.0) for j, s in enumerate(sched)]
    return resolve(r.thesis, bars, sched)


def core(o):
    return o.status, o.resolving_session, o.exit_price, o.realized_r


# ------------------------------------------------------------------ 7: no split baseline

def test_7_no_split_baseline_unchanged(tmp_path):
    raw = series()
    a = replay(tmp_path / "a", raw, split_inputs())
    b = replay(tmp_path / "b", raw, None)                                # raw mode
    from dataclasses import replace as _replace                          # thesis hashes differ only by evidence refs
    assert _replace(a.outcome, thesis_sha256=b.outcome.thesis_sha256) == b.outcome
    assert a.outcome.status is OutcomeStatus.EXPIRED
    assert (a.thesis.prediction.entry_reference, a.thesis.prediction.invalidation, a.thesis.prediction.target) == \
        pytest.approx((100.0, 98.0, 104.0))
    assert a.outcome_basis.window_events == () and {f for _, f in a.outcome_basis.factors} == {1.0}


# ------------------------------------------------------------------ 2 + 10: split on the last session (= expiry)

def test_2_10_split_on_expiry_session_is_included_and_no_false_gap(tmp_path):
    r = replay(tmp_path, series(splits=[(10, 4.0)]), split_inputs([(10, 4.0)]))
    assert [e.ex_date for e in r.outcome_basis.window_events] == [w(10)]          # (market_time, expiry]
    assert r.thesis.expires_at == SCHED[K + 10].close_utc
    assert r.outcome.status is OutcomeStatus.EXPIRED and not r.outcome.gap_open
    assert core(r.outcome) == core(reference(r, {}))
    assert dict(r.outcome_basis.factors)[w(10)] == 4.0 and dict(r.outcome_basis.factors)[w(9)] == 1.0


# ------------------------------------------------------------------ 3: forward split before a genuine target move

def test_3_forward_split_then_target_on_the_actual_session(tmp_path):
    prices = {5: (100.0, 105.0, 99.5, 104.5)}
    r = replay(tmp_path, series(prices, [(2, 4.0)]), split_inputs([(2, 4.0)]))
    assert core(r.outcome) == (OutcomeStatus.TARGET_HIT, w(5), 104.0, pytest.approx(2.0))
    assert core(r.outcome) == core(reference(r, prices))


# ------------------------------------------------------------------ 4: forward split before a genuine invalidation

def test_4_forward_split_then_invalidation_on_the_actual_session(tmp_path):
    prices = {6: (99.0, 99.5, 97.0, 97.5)}
    r = replay(tmp_path, series(prices, [(2, 4.0)]), split_inputs([(2, 4.0)]))
    assert core(r.outcome) == (OutcomeStatus.INVALIDATED, w(6), 98.0, pytest.approx(-1.0))
    assert core(r.outcome) == core(reference(r, prices))


# ------------------------------------------------------------------ 5: reverse split

def test_5_reverse_split_no_false_target(tmp_path):
    r = replay(tmp_path, series(splits=[(2, 0.25)]), split_inputs([(2, 0.25)]))
    assert r.outcome.status is OutcomeStatus.EXPIRED and r.outcome.exit_price == pytest.approx(100.0)
    assert dict(r.outcome_basis.factors)[w(2)] == 0.25


# ------------------------------------------------------------------ 6: multiple splits (cumulative)

def test_6_two_sequential_splits_cumulative(tmp_path):
    prices = {7: (100.0, 105.0, 99.5, 104.5)}
    r = replay(tmp_path, series(prices, [(2, 2.0), (4, 3.0)]), split_inputs([(2, 2.0), (4, 3.0)]))
    f = dict(r.outcome_basis.factors)
    assert (f[w(1)], f[w(2)], f[w(3)], f[w(4)], f[w(9)]) == (1.0, 2.0, 2.0, 6.0, 6.0)
    assert core(r.outcome) == (OutcomeStatus.TARGET_HIT, w(7), 104.0, pytest.approx(2.0))
    assert core(r.outcome) == core(reference(r, prices))


# ------------------------------------------------------------------ 8: split before market time (no double adjust)

def test_8_pre_market_time_split_not_adjusted_twice(tmp_path):
    raw = series(splits=[(-20, 4.0)])                                    # history before -20 is on the 4x scale
    r = replay(tmp_path, raw, split_inputs([(-20, 4.0)]))
    assert [e.ex_date for e in r.split_normalizations[0].applied] == [w(-20)]
    assert r.outcome_basis.window_events == () and {f for _, f in r.outcome_basis.factors} == {1.0}
    assert r.outcome.status is OutcomeStatus.EXPIRED and r.outcome.exit_price == pytest.approx(100.0)


# ------------------------------------------------------------------ 9: split after expiry

def test_9_post_expiry_split_does_not_affect_resolution(tmp_path):
    base = replay(tmp_path / "a", series(), split_inputs())
    r = replay(tmp_path / "b", series(splits=[(12, 4.0)]), split_inputs([(12, 4.0)]))
    assert r.outcome_basis.window_events == () and core(r.outcome) == core(base.outcome)


# ------------------------------------------------------------------ invariant: never resolve mixed-basis bars

def test_raw_replay_across_a_window_split_fails_explicitly(tmp_path):
    with pytest.raises(ReplayError, match="outcome-window price-basis guard FAIL"):
        replay(tmp_path, series(splits=[(2, 4.0)]), None)               # no split inputs: unknown jump


def test_recorded_split_without_observed_jump_fails_explicitly(tmp_path):
    with pytest.raises(ReplayError, match="outcome-window price-basis guard FAIL"):
        replay(tmp_path, series(), split_inputs([(2, 4.0)]))             # record says split, prices say no


# ------------------------------------------------------------------ 11: artifact verification

def test_11_artifact_verification_rederives_the_outcome(tmp_path):
    store = ArtifactStore(tmp_path / "art")
    prices = {5: (100.0, 105.0, 99.5, 104.5)}
    r = replay(tmp_path, series(prices, [(2, 4.0)]), split_inputs([(2, 4.0)]), store=store)
    assert any(x.kind == OUTCOME_POLICY_KIND for x in r.thesis.evidence)
    state = ThesisJournal(tmp_path / "j.jsonl").replay()
    b = verify_replay_bundle(store, state, IDS.thesis_id)
    assert len(b.outcome_basis) == 1 and b.outcome_basis[0].window_events[0].ex_date == w(2)
    assert b.outcome_basis[0].raw_window.adjustment == "raw"            # raw evidence kept
    sha = store.list("outcome_basis")[0]
    p = store.path("outcome_basis", sha)
    import os
    import stat
    os.chmod(p, stat.S_IREAD | stat.S_IWRITE)
    p.unlink()
    with pytest.raises(BundleConsistencyError, match="exactly one outcome-basis record"):
        verify_replay_bundle(store, state, IDS.thesis_id)


# ------------------------------------------------------------------ 1: real AMZN Case F + old bundles

PILOT = Path(__file__).resolve().parent.parent / "artifacts" / "pilot_replay" / "pilot_20261116T233957Z" / "batch"
real = pytest.mark.skipif(not (PILOT / "journal.jsonl").exists(), reason="local v1.1 pilot artifact not present")


@real
def test_1_real_amzn_split_inside_window_is_basis_consistent(tmp_path):
    st, js = ArtifactStore(PILOT / "artifacts"), ThesisJournal(PILOT / "journal.jsonl").replay()
    src = next(verify_replay_bundle(st, js, t.record.thesis.thesis_id) for t in js.theses
               if t.record.thesis.ticker == "AMZN" and t.record.thesis.created_at.astimezone(NY).date() == date(2025, 4, 4))
    recs = {x.symbol: x for x in src.split_normalizations}
    si = SplitInputs(tuple(recs["AMZN"].events_considered), ("AMZN", "SPY"), recs["AMZN"].corporate_action_source,
                     recs["AMZN"].corporate_actions_retrieved_at)
    store, clock = ArtifactStore(tmp_path / "art"), Clock()
    r = run_replay(journal=ThesisJournal(tmp_path / "j.jsonl", clock=clock), ids=IDS,
                   market_time=datetime(2022, 6, 1, 17, 0, tzinfo=NY), price=recs["AMZN"].raw,
                   benchmarks=(recs["SPY"].raw,), fundamentals=unavailable_block("t"),
                   sharia=sharia_not_consulted(date(2022, 6, 1), "t"), horizon_sessions=10, research_clock=clock,
                   artifact_store=store, splits=si)
    p, o = r.thesis.prediction, r.outcome
    assert (p.entry_reference, round(p.invalidation, 4), round(p.target, 4)) == (2433.68, 2321.3738, 2658.2924)
    assert (o.status, o.resolving_session, o.exit_price, o.gap_open) == \
        (OutcomeStatus.INVALIDATED, date(2022, 6, 10), pytest.approx(2268.3), True)   # real gap-down, basis-consistent
    assert o.realized_r == pytest.approx(-1.4726, abs=1e-4)              # was -20.555 on 2022-06-06
    g = r.outcome_basis.guard.splits[0]
    assert (g.ex_date, g.q, g.status) == (date(2022, 6, 6), 20.0, "MATCHED")
    verify_replay_bundle(store, ThesisJournal(tmp_path / "j.jsonl").replay(), IDS.thesis_id)


@real
def test_old_v11_pilot_bundles_still_verify_without_policy():
    st, js = ArtifactStore(PILOT / "artifacts"), ThesisJournal(PILOT / "journal.jsonl").replay()
    for t in js.theses:
        b = verify_replay_bundle(st, js, t.record.thesis.thesis_id)
        assert b.outcome_basis == () and not any(x.kind == OUTCOME_POLICY_KIND for x in b.thesis.evidence)
