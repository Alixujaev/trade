"""tests/test_pilot_amzn_split_diagnostic.py: root cause of the pilot's AMZN 2022-06-16 replay ERROR.

Root cause: the pilot uses adjustment=raw (no corporate-action normalization, a documented limitation). AMZN's 20:1
split took effect on 2022-06-06, eight sessions before the market time. The fixture's ATR(14) window therefore mixes
pre-split (~2400) and post-split (~105) prices; the split-day true range |low - previous close| = |123.81 - 2447.00| =
2323.19 lifts ATR(14) to 206.10 > entry 103.66, so invalidation = entry - 1*ATR = -102.44 and thesis validation
(correctly) rejects it. No production code is changed by this file.

- test_mechanism_*            synthetic raw bars, always runs, no network.
- test_real_amzn_*            exact numbers from the verified real-data pilot artifact; skipped when that local,
                              untracked artifact is absent (the repository's pattern for local snapshots).
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
import math
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from thesis import Bar, ThesisValidationError, xnys_schedule
from thesis.journal import ThesisJournal
from thesis.market_input import (SnapshotBar, build_price_series, compute_technical, sharia_not_consulted,
                                 unavailable_block)
from thesis.replay import FIXTURE_RISK_ATR, ReplayIds, price_series_as_of, run_replay

NY, UTC = ZoneInfo("America/New_York"), timezone.utc
PILOT = Path(__file__).resolve().parent.parent / "artifacts" / "pilot_replay" / "pilot_20261116T224056Z" / "batch"
FETCHED = datetime(2026, 11, 16, 22, 41, tzinfo=UTC)
IDS = ReplayIds(replay_id="1a2b3c4d-0000-4000-8000-000000000001", snapshot_id="1a2b3c4d-0000-4000-8000-000000000002",
                thesis_id="1a2b3c4d-0000-4000-8000-000000000003",
                thesis_event_id="1a2b3c4d-0000-4000-8000-000000000004",
                outcome_event_id="1a2b3c4d-0000-4000-8000-000000000005")


class Clock:
    def __init__(self, start=FETCHED + timedelta(minutes=5)):
        self.t = start

    def __call__(self):
        self.t += timedelta(seconds=1)
        return self.t


def atr14(series) -> float:
    return next(t for t in compute_technical(series) if t.name == "ATR").value


def replay(tmp_path, price, bench, market_time):
    return run_replay(journal=ThesisJournal(tmp_path / "j.jsonl", clock=Clock()), ids=IDS, market_time=market_time,
                      price=price, benchmarks=(bench,), fundamentals=unavailable_block("diagnostic"),
                      sharia=sharia_not_consulted(market_time.astimezone(NY).date(), "diagnostic"),
                      horizon_sessions=10, research_clock=Clock())


# ------------------------------------------------------------------ synthetic mechanism (always runs)

SCHED = xnys_schedule(date(2023, 1, 3), date(2024, 6, 28))


def series(symbol, split_index=None, ratio=20.0, adjusted=False):
    bars = []
    for i, s in enumerate(SCHED):
        c = 2400.0 * (1 + 0.01 * math.sin(i / 5))
        scale = 1.0 / ratio if split_index is not None and (i >= split_index or adjusted) else 1.0
        c *= scale
        b = Bar(s.session, round(c, 4), round(c * 1.01, 4), round(c * 0.99, 4), round(c, 4), 1_000_000)
        bars.append(SnapshotBar(b, s.close_utc))
    return build_price_series(symbol=symbol, source="alpaca:v2/stocks/bars;feed=sip;timeframe=1Day;adjustment=raw",
                              adjustment="split_adjusted" if adjusted else "raw", fetched_at=FETCHED,
                              bars=tuple(bars), expected_sessions=tuple(s.session for s in SCHED))


def mt_after(index, sessions_after):
    s = SCHED[index + sessions_after]
    return s.close_utc.astimezone(NY) + timedelta(hours=1)


def test_mechanism_split_inside_atr_window_makes_invalidation_negative(tmp_path):
    k = 300
    raw = series("SPLT", split_index=k)
    mt = mt_after(k, 8)                                                   # split 8 sessions before market time
    snap = price_series_as_of(raw, mt)
    entry, atr = snap.bars[-1].bar.close, atr14(snap)
    assert atr > entry                                                    # ATR inflated by the split-day range
    assert entry - FIXTURE_RISK_ATR * atr <= 0
    with pytest.raises(ThesisValidationError, match="prediction.invalidation must be a finite positive number"):
        replay(tmp_path, raw, series("SPY"), mt)


def test_mechanism_controls_split_outside_window_and_adjusted_series(tmp_path):
    k = 300
    far = series("SPLT", split_index=k)
    mt_far = mt_after(k, 40)                                              # split outside the 14-session window
    s_far = price_series_as_of(far, mt_far)
    assert 0 < atr14(s_far) < s_far.bars[-1].bar.close
    assert replay(tmp_path / "a", far, series("SPY"), mt_far).outcome is not None
    adj = series("SPLT", split_index=k, adjusted=True)                    # same economics, one price scale
    s_adj = price_series_as_of(adj, mt_after(k, 8))
    assert 0 < atr14(s_adj) < 0.1 * s_adj.bars[-1].bar.close
    assert replay(tmp_path / "b", adj, series("SPY"), mt_after(k, 8)).outcome is not None


# ------------------------------------------------------------------ exact real-data reproduction (local artifact)

real = pytest.mark.skipif(not (PILOT / "journal.jsonl").exists(), reason="local pilot artifact not present")


def _amzn_source():
    from thesis.artifacts import ArtifactStore, verify_replay_bundle
    st, js = ArtifactStore(PILOT / "artifacts"), ThesisJournal(PILOT / "journal.jsonl").replay()
    s = next(x for x in js.theses if x.record.thesis.ticker == "AMZN"
             and x.record.thesis.created_at.astimezone(NY).date() == date(2023, 10, 27))
    return verify_replay_bundle(st, js, s.record.thesis.thesis_id)        # hash-verified real SIP bars


@real
def test_real_amzn_2022_06_16_exact_values():
    b = _amzn_source()
    mt = datetime(2022, 6, 16, 17, 0, tzinfo=NY)
    p = price_series_as_of(b.snapshot.price, mt)
    bars = {x.bar.session: x.bar for x in p.bars}
    assert p.quality.value == "COMPLETE" and len(p.bars) == 1123 and p.adjustment == "raw"
    assert bars[date(2022, 6, 3)].close == 2447.0 and bars[date(2022, 6, 6)].open == 125.245   # x1/19.54 scale jump
    tr_split = max(bars[date(2022, 6, 6)].high - bars[date(2022, 6, 6)].low,
                   abs(bars[date(2022, 6, 6)].high - 2447.0), abs(bars[date(2022, 6, 6)].low - 2447.0))
    assert tr_split == pytest.approx(2323.19)
    entry, atr = p.bars[-1].bar.close, atr14(p)
    assert entry == 103.66 and atr == pytest.approx(206.1022071, abs=1e-6)
    assert entry - FIXTURE_RISK_ATR * atr == pytest.approx(-102.4422071, abs=1e-6)


@real
def test_real_amzn_2022_06_16_replay_reproduces_pilot_error(tmp_path):
    b = _amzn_source()
    mt = datetime(2022, 6, 16, 17, 0, tzinfo=NY)
    with pytest.raises(ThesisValidationError, match="prediction.invalidation must be a finite positive number"):
        replay(tmp_path, b.snapshot.price, b.snapshot.market_context.series[0], mt)
