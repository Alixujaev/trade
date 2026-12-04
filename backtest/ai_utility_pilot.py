"""backtest/ai_utility_pilot.py: offline AI utility pilot (`ai-utility-pilot-v1`): signals, sample and input arms.

Research harness only. It never generates, ranks, filters or changes a trading signal, and nothing in strategy/,
execution/, risk/, screening/ or ai_agent/ imports it. It reads the frozen breakout-retest baseline run (signal
identity columns only) and the pinned Stage R / Stage H `bars_all` snapshots. It has no network access and no
provider; inference is behind the local runner interface in backtest/ai_utility_eval.py.

Point-in-time rules (strategy spec §3, SIGNAL_BAR_CLOSE: signal bar = confirmation bar k, entry = close[k]):
- every input is built from bars with position <= k only (the frame is truncated at k before any computation);
- the setup itself is re-derived on the truncated frame and must equal the full-series setup (cutoff proof);
- the SPY regime is recomputed on SPY bars <= entry_ts and must equal the full-series value (PIT proof);
- outcome / exit / P&L / account columns are never read from the baseline files (usecols allowlist).

Arms (model input arms A, B, C, P; control D is never sent to a model):
- D: deterministic control report (existing scoring components, R:R, setup geometry, regimes);
- A: the exact frozen R5 12-field payload (ai_agent.egress.build_canonical_payload; consumed locally, never sent);
- B: categorical context from existing repository definitions only (see B_EXCLUDED for what is left out and why);
- C: C_WINDOW daily OHLCV bars ending at k + SPY on the same sessions, rebased, with neutral labels;
- P: C's format filled with a deterministically paired different signal's window (placebo).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
import hashlib
import json
from pathlib import Path
from typing import Any

import pandas as pd

from ai_agent.egress import build_canonical_payload
from backtest.baseline_data import PINS, load_segment
from backtest.baseline_report import regime_names
from config.day_universe import FROZEN_DAY_UNIVERSE
from execution.calendar import next_session, session_close
from execution.identity import execution_key_for
from execution.record import ExecutionRecord, StateChange, iso_utc
from execution.states import ExecState
from execution.store import _canonical
from indicators.ema import compute_ema_frame
from indicators.volume import volume_ratio
from levels.support_resistance import detect_sr_zones
from smc.market_structure import detect_structure_events
from smc.signal import compute_planned_rr
from smc.structure import detect_swings
from smc.types import TradeSetup
from smc.zones import compute_atr
from strategy.breakout_retest import generate_breakout_retest_signals
from strategy.scoring import _structure_state_at, score_breakout_setup
from strategy.trend import compute_trend_regime
import config.settings as S

ROOT = Path(__file__).resolve().parent.parent

EXPERIMENT_ID = "ai-utility-pilot-v1"
BASELINE_RUN = Path("artifacts/breakout_retest_baseline/baseline-v1_20261119T203338Z")
PERIODS = ("P1", "P2")
BOUNDARY = date(2026, 6, 2)                 # last session any input may contain (seals start after it)
SAMPLE_SIZE = 120
SAMPLE_SEED = f"{EXPERIMENT_ID}/sample"
PLACEBO_SEED = f"{EXPERIMENT_ID}/placebo"
# 60 sessions: spans breakout -> retest (RETEST_MAX_BARS 15) -> confirmation (CONFIRMATION_MAX_BARS 5) plus the
# 20-bar volume-average window before the breakout (docs/ai-agent-v1-open-decisions-2026-11-26.md §6).
C_WINDOW = 60
MODEL_ARMS = ("A", "B", "C", "P")
CONTROL_ARM = "D"

# The only baseline columns this harness reads. Everything else (exit, r, net_r, pnl, mae_r, mfe_r, hold_*,
# shares, planned_risk, realized_equity_at_entry, risk_pct_at_entry, exit_reason, skip reason) is never loaded.
TRADES_COLUMNS = ("symbol", "entry_ts", "target_source", "spy_regime")
SKIPPED_COLUMNS = ("symbol", "entry_ts")
FORBIDDEN_COLUMNS = frozenset({
    "exit_ts", "exit_price", "exit_reason", "r", "net_r", "pnl", "mae_r", "mfe_r", "hold_sessions", "hold_days",
    "shares", "planned_risk", "realized_equity_at_entry", "risk_pct_at_entry", "entry_k", "exit_k", "reason",
})

# B: only categories with an existing deterministic definition in the repository.
B_FIELDS = ("setup_type", "target_source", "instrument_trend_regime", "benchmark_trend_regime", "structure_state")
B_EXCLUDED = {
    "volatility_regime": "no frozen leakage-free definition exists (backtest/regime_dependence.py VOLATILITY_STATUS)",
    "volume_regime": "no existing categorical definition; thresholds would be invented",
    "breakout_character": "no existing categorical definition; thresholds would be invented",
    "retest_character": "no existing categorical definition; thresholds would be invented",
    "liquidity_regime": "no existing definition; no spread/quote data in the evidence snapshots",
    "score_label": "strategy/scoring.py labels are directive (STRONG_BUY/BUY/WATCH) and a ranking signal",
    "broader_market_beyond_spy": "only SPY exists in the snapshots",
}


class PilotDataError(RuntimeError):
    """An input, sample or point-in-time check failed; nothing may be built on it (fail closed)."""


@dataclass(frozen=True)
class PilotSignal:
    uid: str                  # "<period>|<symbol>|<session>"
    period: str
    symbol: str
    session: str              # session D, ISO date of the signal bar
    entry_ts: pd.Timestamp
    executed: bool
    target_source: str        # from the setup re-derived on bars <= k
    spy_regime: str           # recomputed on SPY bars <= entry_ts
    k: int                    # bar position of the signal bar in the segment frame

    @property
    def stratum(self) -> str:
        return "/".join((self.period, "EXECUTED" if self.executed else "SKIPPED", self.target_source, self.spy_regime))

    def manifest_row(self) -> dict:
        return {"uid": self.uid, "symbol": self.symbol, "session": self.session, "period": self.period,
                "executed": self.executed, "target_source": self.target_source, "spy_regime": self.spy_regime,
                "spy_regime_pit_verified": True, "stratum": self.stratum}


def sha256_hex(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def canonical_bytes(obj: Any) -> bytes:
    """The repository canonical JSON encoding (execution/store.py), reused for every input."""
    return _canonical(obj)


# --------------------------------------------------------------------------------------------- baseline signals
def read_signal_identities(run_dir: Path, period: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(executed, skipped) identity frames; only the allowlisted columns are ever parsed."""
    d = ROOT / run_dir / period / "NET"
    tr = pd.read_csv(d / "trades.csv", usecols=list(TRADES_COLUMNS))
    sk = pd.read_csv(d / "skipped.csv", usecols=list(SKIPPED_COLUMNS))
    for df in (tr, sk):
        if FORBIDDEN_COLUMNS & set(df.columns):
            raise PilotDataError("an outcome column was loaded")
        df["entry_ts"] = pd.to_datetime(df["entry_ts"], utc=True)
    return tr, sk


def _setup_key(s: TradeSetup) -> tuple:
    return (s.entry_index_pos, s.entry_price, s.stop_price, s.target_price, s.target_source, s.breakout_index_pos,
            s.retest_index_pos, s.reason)


def setup_at_cutoff(frame: pd.DataFrame, k: int) -> TradeSetup:
    """The setup at signal bar k, re-derived from bars <= k only. Raises if not exactly one exists."""
    found = [s for s in generate_breakout_retest_signals(frame.iloc[: k + 1]) if s.entry_index_pos == k]
    if len(found) != 1:
        raise PilotDataError(f"cutoff: {len(found)} setups at bar {k} on the truncated frame")
    return found[0]


def spy_regime_at(spy: pd.DataFrame, entry_ts: pd.Timestamp) -> str:
    """SPY strategy.trend regime at entry_ts computed from SPY bars <= entry_ts only."""
    prior = spy[spy.index <= entry_ts]
    if len(prior) == 0 or prior.index[-1] != entry_ts:
        raise PilotDataError("SPY has no bar at the signal session")
    return regime_names(prior).iloc[-1]


@dataclass
class SegmentData:
    period: str
    frames: dict[str, pd.DataFrame]
    spy: pd.DataFrame
    provenance: dict


def load_segments() -> dict[str, SegmentData]:
    out = {}
    for p in PERIODS:
        frames, spy, prov = load_segment(p, tickers=FROZEN_DAY_UNIVERSE)
        last = max([f.index[-1] for f in frames.values()] + [spy.index[-1]])
        if last.date() > BOUNDARY:
            raise PilotDataError(f"{p}: data after {BOUNDARY}")
        out[p] = SegmentData(p, frames, spy, prov)
    return out


def build_signal_universe(segments: dict[str, SegmentData], run_dir: Path = BASELINE_RUN) -> tuple[list[PilotSignal], dict]:
    """All baseline signals (executed + skipped), each proven point-in-time. Returns (signals, integrity)."""
    signals: list[PilotSignal] = []
    integ = {"cutoff_checked": 0, "cutoff_passed": 0, "spy_pit_checked": 0, "spy_pit_passed": 0,
             "spy_csv_compared": 0, "spy_csv_equal": 0, "target_source_csv_compared": 0, "target_source_csv_equal": 0}
    for p in PERIODS:
        seg = segments[p]
        tr, sk = read_signal_identities(run_dir, p)
        keys_tr = set(zip(tr["symbol"], tr["entry_ts"]))
        keys_sk = list(zip(sk["symbol"], sk["entry_ts"]))
        if len(keys_tr) != len(tr) or len(set(keys_sk)) != len(keys_sk) or keys_tr & set(keys_sk):
            raise PilotDataError(f"{p}: duplicate or overlapping signal identities")
        csv_by_key = {(r.symbol, r.entry_ts): r for r in tr.itertuples(index=False)}
        full_regime = regime_names(seg.spy)
        full_setups = {sym: {s.entry_ts: s for s in generate_breakout_retest_signals(f)}
                       for sym, f in seg.frames.items()}
        for (sym, ts), executed in [(k, True) for k in sorted(keys_tr)] + [(k, False) for k in sorted(set(keys_sk))]:
            frame = seg.frames[sym]
            full = full_setups[sym].get(ts)
            if full is None:
                raise PilotDataError(f"{p} {sym} {ts}: no setup on the full series")
            k = full.entry_index_pos
            if frame.index[k] != ts or ts.date() > BOUNDARY:
                raise PilotDataError(f"{p} {sym} {ts}: signal bar mismatch")
            integ["cutoff_checked"] += 1
            if _setup_key(setup_at_cutoff(frame, k)) != _setup_key(full):
                raise PilotDataError(f"{p} {sym} {ts}: setup differs when bars after k are removed")
            integ["cutoff_passed"] += 1
            integ["spy_pit_checked"] += 1
            reg = spy_regime_at(seg.spy, ts)
            if reg != full_regime.get(ts):
                raise PilotDataError(f"{p} {sym} {ts}: SPY regime is not point-in-time")
            integ["spy_pit_passed"] += 1
            if executed:
                row = csv_by_key[(sym, ts)]
                integ["spy_csv_compared"] += 1
                integ["spy_csv_equal"] += int(row.spy_regime == reg)
                integ["target_source_csv_compared"] += 1
                integ["target_source_csv_equal"] += int(row.target_source == full.target_source)
            session = ts.tz_convert("America/New_York").date().isoformat()
            signals.append(PilotSignal(f"{p}|{sym}|{session}", p, sym, session, ts, executed,
                                       full.target_source, reg, k))
    for a, b in (("spy_csv_compared", "spy_csv_equal"), ("target_source_csv_compared", "target_source_csv_equal")):
        if integ[a] != integ[b]:
            raise PilotDataError(f"baseline column disagrees with the point-in-time recomputation ({b})")
    return signals, integ


# --------------------------------------------------------------------------------------------- sample
def _rank(seed: str, uid: str) -> str:
    return sha256_hex(f"{seed}|{uid}".encode())


def stratified_sample(signals: list[PilotSignal], n: int = SAMPLE_SIZE, seed: str = SAMPLE_SEED) -> list[PilotSignal]:
    """Proportional (largest-remainder) allocation over period x executed x target_source x spy_regime, then the
    lowest seeded-hash ranks within each stratum. Outcome fields do not exist on PilotSignal, so they cannot enter."""
    if n > len(signals):
        raise PilotDataError("sample larger than the universe")
    strata: dict[str, list[PilotSignal]] = {}
    for s in signals:
        strata.setdefault(s.stratum, []).append(s)
    total = len(signals)
    quota = {k: n * len(v) / total for k, v in strata.items()}
    alloc = {k: int(q) for k, q in quota.items()}
    for k in sorted(strata, key=lambda k: (-(quota[k] - alloc[k]), k))[: n - sum(alloc.values())]:
        alloc[k] += 1
    chosen: list[PilotSignal] = []
    for k in sorted(strata):
        chosen += sorted(strata[k], key=lambda s: _rank(seed, s.uid))[: alloc[k]]
    return sorted(chosen, key=lambda s: s.uid)


def allocation_table(signals: list[PilotSignal], sample: list[PilotSignal]) -> list[dict]:
    pop: dict[str, int] = {}
    smp: dict[str, int] = {}
    for s in signals:
        pop[s.stratum] = pop.get(s.stratum, 0) + 1
    for s in sample:
        smp[s.stratum] = smp.get(s.stratum, 0) + 1
    return [{"stratum": k, "population": pop[k], "sampled": smp.get(k, 0)} for k in sorted(pop)]


def placebo_pairs(sample: list[PilotSignal], seed: str = PLACEBO_SEED) -> dict[str, str]:
    """Deterministic derangement: order by seeded hash, pair each signal with the next (cyclic). Never itself."""
    if len(sample) < 2:
        raise PilotDataError("placebo pairing needs at least two signals")
    order = sorted(sample, key=lambda s: _rank(seed, s.uid))
    pairs = {s.uid: order[(i + 1) % len(order)].uid for i, s in enumerate(order)}
    if any(a == b for a, b in pairs.items()):
        raise PilotDataError("placebo paired a signal with itself")
    return pairs


# --------------------------------------------------------------------------------------------- arms
@dataclass(frozen=True)
class Truncated:
    frame: pd.DataFrame       # instrument bars <= k
    spy: pd.DataFrame         # SPY bars <= entry_ts
    setup: TradeSetup         # re-derived on `frame`


def truncate(seg: SegmentData, sig: PilotSignal) -> Truncated:
    frame = seg.frames[sig.symbol].iloc[: sig.k + 1]
    spy = seg.spy[seg.spy.index <= sig.entry_ts]
    if frame.index[-1] != sig.entry_ts or spy.index[-1] != sig.entry_ts:
        raise PilotDataError(f"{sig.uid}: truncation does not end at the signal bar")
    return Truncated(frame, spy, setup_at_cutoff(seg.frames[sig.symbol], sig.k))


def _structure_state(frame: pd.DataFrame, k: int) -> str:
    state = _structure_state_at(detect_structure_events(frame, detect_swings(frame, lookback=S.SWING_LOOKBACK)), k)
    return state.name if state is not None else "NONE"


def arm_d(t: Truncated) -> dict:
    """Deterministic control: what the system already computes at bar k. Never sent to a model."""
    f, s = t.frame, t.setup
    k = s.entry_index_pos
    regime = compute_trend_regime(f)
    swings = detect_swings(f, lookback=S.SWING_LOOKBACK)
    score = score_breakout_setup(
        f, s, regime=regime, ema_frame=compute_ema_frame(f), swings=swings,
        structure_events=detect_structure_events(f, swings),
        sr_zones=detect_sr_zones(f, lookback=S.SWING_LOOKBACK, atr_period=S.ATR_PERIOD),
        atr=compute_atr(f, S.ATR_PERIOD), volume_ratio_series=volume_ratio(f, period=S.VOLUME_MA_PERIOD))
    rr = compute_planned_rr(s)
    return {
        "setup_type": "breakout_retest",
        "target_source": s.target_source,
        "planned_rr": None if rr is None else round(float(rr), 4),
        "bars_breakout_to_signal": k - s.breakout_index_pos,
        "bars_retest_to_signal": k - s.retest_index_pos,
        "instrument_trend_regime": regime.iloc[k].name,
        "benchmark_trend_regime": regime_names(t.spy).iloc[-1],
        "structure_state": _structure_state(f, k),
        "score_total": score.total,
        "score_label": score.label,
        "score_components": [{"name": c.name, "sub_score": round(c.sub_score, 4), "reason": c.reason}
                             for c in score.components],
    }


def arm_a(sig: PilotSignal, t: Truncated) -> tuple[dict, bytes]:
    """The exact frozen R5 payload, built by the R5 pipeline itself (validated, canonical). Local use only.

    The ExecutionRecord is the signal-time record: state SIGNAL_DETECTED for every signal (executed or not), so the
    payload carries no post-signal lifecycle information."""
    d = date.fromisoformat(sig.session)
    detected = iso_utc(session_close(d) + timedelta(minutes=1))
    rec = ExecutionRecord(
        execution_key=execution_key_for(sig.symbol, d), symbol=sig.symbol, session=sig.session,
        target_session=next_session(d).isoformat(), signal_price=t.setup.entry_price, stop_price=t.setup.stop_price,
        target_price=t.setup.target_price, detected_at=detected, state=ExecState.SIGNAL_DETECTED,
        history=(StateChange(ExecState.SIGNAL_DETECTED, detected, None),))
    canonical = build_canonical_payload(rec, t.setup)
    return json.loads(canonical.body.decode("utf-8")), canonical.body


def arm_b(t: Truncated) -> dict:
    d = arm_d(t)
    return {"context": {k: d[k] for k in B_FIELDS}}


def _rebased_rows(df: pd.DataFrame) -> list[dict]:
    base_px = float(df["close"].iloc[0])
    base_v = float(df["volume"].mean())
    if base_px <= 0 or base_v <= 0:
        raise PilotDataError("cannot rebase a non-positive series")
    n = len(df)
    return [{"t": i - (n - 1),
             "o": round(100.0 * r.open / base_px, 2), "h": round(100.0 * r.high / base_px, 2),
             "l": round(100.0 * r.low / base_px, 2), "c": round(100.0 * r.close / base_px, 2),
             "v": round(100.0 * r.volume / base_v, 1)}
            for i, r in enumerate(df.itertuples(index=False))]


def arm_c(t: Truncated, window: int = C_WINDOW) -> dict:
    """window daily bars ending at k, SPY on the same sessions; prices rebased to the first close = 100, volume to the
    window mean = 100; t = 0 is the signal bar. No symbol, no dates, no levels."""
    inst = t.frame.iloc[-window:]
    if len(inst) != window:
        raise PilotDataError("fewer bars than the fixed C window")
    bench = t.spy.loc[t.spy.index.isin(inst.index)]
    if not bench.index.equals(inst.index):
        raise PilotDataError("SPY sessions do not match the instrument window")
    return {"instrument": _rebased_rows(inst[["open", "high", "low", "close", "volume"]]),
            "benchmark": _rebased_rows(bench[["open", "high", "low", "close", "volume"]])}


@dataclass(frozen=True)
class ArmInput:
    uid: str
    arm: str
    obj: dict
    text: str
    sha256: str


def build_inputs(segments: dict[str, SegmentData], sample: list[PilotSignal],
                 pairs: dict[str, str]) -> tuple[list[ArmInput], dict[str, dict]]:
    """Model-arm inputs (A, B, C, P) and the D control reports, all from bars <= k."""
    by_uid = {s.uid: s for s in sample}
    trunc = {s.uid: truncate(segments[s.period], s) for s in sample}
    c_obj = {u: arm_c(t) for u, t in trunc.items()}
    inputs: list[ArmInput] = []
    controls: dict[str, dict] = {}
    for u in sorted(by_uid):
        sig, t = by_uid[u], trunc[u]
        controls[u] = arm_d(t)
        a_obj, a_bytes = arm_a(sig, t)
        objs = {"A": (a_obj, a_bytes), "B": (arm_b(t), None), "C": (c_obj[u], None), "P": (c_obj[pairs[u]], None)}
        for arm in MODEL_ARMS:
            obj, raw = objs[arm]
            b = raw if raw is not None else canonical_bytes(obj)
            inputs.append(ArmInput(u, arm, obj, b.decode("utf-8"), sha256_hex(b)))
    return inputs, controls
