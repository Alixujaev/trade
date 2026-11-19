# V1 breakout-retest baseline: frozen definition (2026-11-19)

> **Status: FROZEN BEFORE ANY RUN.** No breakout-retest backtest on these snapshots has been run at the time of
> this commit. This document fixes what is run, how it is measured and how the result is classified.
> Any later change to it is a new, separately dated document; it is never edited after the run.

## 1. Purpose

Establish a trustworthy **baseline** for the existing V1 breakout-retest strategy exactly as it exists in the
repository. This is not optimization and not a gate for live trading. It answers: how often it trades, how
trades end, what the R distribution and expectancy are, how deep and long the drawdowns are, and whether the
result survives the existing cost model. Diagnosis comes after; changes come after diagnosis.

## 2. Why this strategy (repository evidence)

- `strategy/breakout_retest.py` is labelled "V1 ASOSIY setup" (main setup) and is the setup emitted by the live
  scanner (`config/settings.py:94`, `signals/scanner.py`).
- It defines entry, stop, target and R (`_build_setup`), and has an existing cost model
  (`BREAKOUT_COMMISSION_PCT`, `BREAKOUT_SLIPPAGE_PCT`) and an existing portfolio simulator
  (`backtest/portfolio.py::simulate_portfolio`).
- Its only prior evidence is the 2026-09-04 legacy exit study (`reports/run_log.txt`, `experiments/*.json`):
  no protocol, yfinance, "NO SELECTION EDGE", exits "INCONCLUSIVE". No protocolled baseline exists.
- Not chosen: V2-MOM (no stop/R; baseline exists in DAY-19/21; forward test sealed until 2026-12-09);
  ORB, VWAP-momentum, V2-STR/LRV, SW-F, RSI(2), PEAD (closed; "no rerun or rescue").
- Owner choice recorded in-session 2026-11-19: "V1 breakout-retest".

## 3. Frozen strategy and engine (unchanged code)

| Item | Value (source) |
|---|---|
| Signal function | `strategy.breakout_retest.generate_breakout_retest_signals`, all defaults |
| Direction | **LONG-only** (the strategy has no short side) |
| Swing lookback | 5 (`SWING_LOOKBACK`) |
| ATR period | 14 (`ATR_PERIOD`) |
| Breakout | close above a confirmed resistance zone with volume ratio ≥ 1.5 (`VOLUME_BREAKOUT_RATIO`, MA 20) and ticker trend regime BULLISH (`require_trend=True`; EMA 20 > 50 > 200 and close > EMA200, `strategy/trend.py`) |
| Retest | low within 0.25 ATR of the zone within 15 bars (`RETEST_TOLERANCE_ATR_MULT`, `RETEST_MAX_BARS`) |
| Confirmation / entry | bullish confirmation bar within 5 bars (`CONFIRMATION_MAX_BARS`); **entry = that bar's close** |
| Stop | `structure`: zone bottom − 1.0 × ATR (`BREAKOUT_STOP_MODE`, `BREAKOUT_SL_ATR_MULT`) |
| Target | nearest resistance above if its R:R ≥ 1.5, else entry + 2.0 R (`BREAKOUT_TP_R_MULTIPLE`) |
| Setup gate | planned R:R ≥ 1.5 (`MIN_BREAKOUT_RR`); same-entry-bar duplicates keep the latest breakout |
| Score filter | none (`min_score=None`, the script default) |
| Simulator | `backtest.portfolio.simulate_portfolio` with `PortfolioConfig` defaults except costs |
| Exit | `exit_mode="fixed"`: stop or target, checked from the bar after entry; if both touched in one bar, **stop wins**; stop/target filled at the level price; unresolved at series end → `end_of_data` at last close |
| Capital | 100,000 initial; no leverage; sizing on realized equity |
| Risk per trade | 1% of equity / (entry − stop) shares (`RISK_PCT_PER_TRADE`, `risk_model="fixed_pct"`); capped so notional ≤ equity and ≤ free cash |
| Max simultaneous positions | 10 (`MAX_CONCURRENT_POSITIONS`); one position per symbol |
| Max open risk | 10% of equity (`MAX_PORTFOLIO_RISK_PCT`) |
| Entry priority within a bar | candidates sorted by (entry_ts, symbol) — alphabetical (existing engine behaviour) |
| R definition | price-only: (exit − entry) / (entry − original stop) (`backtest/portfolio.py::_realize`) |
| Market-regime filter | none beyond the ticker-level trend filter above |

The runner records the git commit and SHA-256 (LF-normalised) of `strategy/breakout_retest.py`,
`strategy/trend.py`, `strategy/types.py`, `backtest/portfolio.py`, `backtest/engine.py`, `backtest/metrics.py`,
`config/settings.py`, `levels/support_resistance.py`, `levels/types.py`, `indicators/volume.py`, `indicators/ema.py`,
`smc/signal.py`, `smc/types.py`, `smc/zones.py`. A test asserts these files are byte-identical to `HEAD`
(no strategy/engine modification).

## 4. Data, universe, period

| Item | Value |
|---|---|
| Source | Existing pinned Alpaca SIP daily snapshots, **`bars_all`** (adjustment=all: split + dividend), read-only, no network |
| P1 snapshot | `stage_r_20261007T093410Z`, manifest SHA-256 `aefef19d48b80f842bae3c61cc439b9a2a44082189e28733d5ab25a1735006bd`, sessions 2016-01-04 .. 2022-12-30 |
| P2 snapshot | `stage_h_20261008T100604Z`, manifest SHA-256 `eff959594658303c9aafeb81d18a159b742071821a4fe081e462691455be4a34`, sessions 2021-01-04 .. 2026-06-02 |
| Verification | `acquisition.v2.reevaluate.verify_snapshot` against the pins above before any bar is read; fail closed |
| Boundary | nothing after **2026-06-02** is loaded (protocol boundary); the loader refuses later sessions |
| Universe | the 25 tickers of `config.day_universe.FROZEN_DAY_UNIVERSE`, all of them, no exclusions |
| Regime reference | SPY from the same snapshots (not traded) |
| Timeframe | 1 day |
| Segments | **P1** = entries 2016-01-04 .. 2022-12-30 (Stage R). **P2** = entries 2023-01-03 .. 2026-06-02 (Stage H). Same split as RSI2/SW-F (P1 = R, P2 = H). Each segment is a fresh 100,000 portfolio. |
| Warmup | Signals are generated on each snapshot's full series. P1: the first ~200 sessions cannot be BULLISH (EMA200 warmup), so no entries are possible then. P2: 2021-01-04 .. 2022-12-30 bars are warmup only; signals with entry before 2023-01-03 are dropped before simulation (harness segmenting, not a strategy filter). |
| Segment end | positions open at a segment's last session exit `end_of_data` at its close (existing engine behaviour) |

Why `bars_all` and not `bars_raw`: the strategy reads price structure across years; raw bars contain splits
(e.g. AAPL 2020, NVDA 2021/2024, AMZN/GOOGL/TSLA 2022, AVGO 2024) that would create false breakouts and stops.
Adjustment factors are applied as of the snapshot date (standard back-adjustment); this changes absolute levels,
not the bar-to-bar relative structure the signal uses. This is a documented assumption, not a V2-protocol load
(V2 uses `bars_raw` + its own TR index).

## 5. Costs

| Run | Commission | Slippage | Round-trip cost on notional |
|---|---|---|---|
| **GROSS** | 0 | 0 | 0 |
| **NET** (existing model) | 5 bps per side on notional (`BREAKOUT_COMMISSION_PCT=0.0005`) | 5 bps adverse per side (`BREAKOUT_SLIPPAGE_PCT=0.0005`) | ≈ 20 bps |

- No spread model exists; slippage stands in for spread + impact. No borrow (long-only), no financing, no taxes.
- R (`r_multiple`) is price-only and identical in GROSS and NET. Cost-inclusive R is reported as
  **net R = pnl / planned risk dollars**, with planned risk = shares × (entry − stop), the engine's own
  definition (`_plan_entry`). This is a derived reporting quantity, stated as such.
- **Fill-realism diagnostic (reported, never applied to the baseline):** the engine fills stops at the stop level
  even when the bar opens below it, and fills entries at the signal bar's close. The report counts stop exits
  whose exit bar opened below the stop and shows the R had they filled at that open. Diagnostic only.

## 6. Outputs

`artifacts/breakout_retest_baseline/<run_id>/` with, per segment (P1, P2) and cost (GROSS, NET):
`trades.csv` (symbol, entry/exit ts and price, stop, target, target_source, exit_reason, shares, r, net_r, pnl,
hold sessions and days, mae_r, mfe_r, SPY regime at entry), `equity.csv` (session, equity, open positions,
open risk, gross exposure), `skipped.csv`, `metrics.json`; plus `config.json` (everything in §3–§5, code and data
hashes) and `report.md`.

## 7. Metrics (per segment × cost; P1+P2 shown side by side, never pooled into one equity curve)

- **Trades:** total, wins (r > 0), losses (r < 0), breakeven (r = 0), win rate; avg/median/largest win and loss
  (in R and in $ net); avg and max holding (sessions and calendar days); exits by reason; target_source mix.
- **R:** mean, median, total, std, expectancy (= mean R; win-rate form shown for reconciliation), avg win R,
  avg loss R, payoff ratio, profit factor (gross R and net $); trade-level bootstrap 95% CI of mean net R
  (10,000 resamples, seed `breakout-retest-baseline-v1`).
- **Equity:** total return, CAGR, equity curve, max drawdown, longest drawdown duration (sessions), recovery
  time of the max drawdown (or "not recovered"), longest win and loss streaks (by exit order), Sharpe/Sortino
  (existing helpers). Context only: equal-weight buy-and-hold of the same 25 tickers over the same segment
  (existing `make_buy_hold_benchmarks`).
- **Risk:** risk per trade (planned, % of equity at entry), max open risk, max/avg simultaneous positions,
  capital utilization (gross exposure / equity: mean, max), skipped entries by reason, exposure by ticker
  (position-sessions), exposure by SPY regime.
- **Breakdowns (diagnostic only, never used to select):** by ticker (count, win rate, expectancy, total R; R-unit
  cumulative drawdown); by year; by quarter (shown, flagged when n < 10); by SPY regime at entry
  (BULLISH/NEUTRAL/BEARISH from the existing `compute_trend_regime` on SPY bars up to the entry bar);
  by direction: LONG only (stated).
- **Reconciliation:** sum of trade pnl = final − initial equity (to 1e-6 relative); equity curve max drawdown
  recomputed independently; trade counts per breakdown sum to the total.

## 8. Predeclared classification

Applied once, after the run, to the NET results.

1. **NEEDS_DIAGNOSTIC** if any integrity test (§9) fails, or P1 or P2 has fewer than 30 closed trades.
2. **REJECT** only if mean **gross** R ≤ 0 in **both** P1 and P2 (no signal even before costs) **and** the
   bootstrap 95% upper bound of mean gross R is ≤ 0.05 R in both.
3. **KEEP_FOR_ITERATION** otherwise, provided at least one failure mode can be named from the evidence.
   If none can be named, NEEDS_DIAGNOSTIC.

The buy-and-hold comparison is context and does not enter the classification. After classification, at most 3
evidence-backed weaknesses are recorded as hypotheses, and exactly ONE next experiment (one change) is proposed.
Nothing is implemented in this task.

## 9. Tests (focused; the full suite is never run, per project policy)

New `tests/test_breakout_retest_baseline.py`, offline, synthetic data plus a read of the local snapshot when present:

1. Runner calls the real `generate_breakout_retest_signals` / `simulate_portfolio` (identity checks).
2. Frozen files are byte-identical (LF-normalised) to `git show HEAD:<path>`.
3. **No future data:** for a series and cut points k, signals from `df[:k]` equal the signals from the full
   `df` whose entry ≤ k − 1 (truncation invariance); loader refuses sessions after 2026-06-02.
4. Entry timestamps are session timestamps inside the segment; P2 has no entry before 2023-01-03.
5. Every exit_ts > entry_ts.
6. Position size = min(1% equity / (entry − stop), cash/equity caps) on a hand-computed case.
7. Stop/target deterministic: two signal generations are identical.
8. NET pnl matches a hand-computed 5+5 bps trade; GROSS pnl = shares × (exit − entry).
9. Trade accounting reconciles (Σ pnl = final − initial).
10. Report drawdown / duration / recovery / streaks match hand-computed fixtures.
11. Same input → identical `trades.csv` / `metrics.json` bytes on two runs.
12. Existing strategy tests stay green: `tests/test_breakout_retest.py`, `tests/test_backtest_engine.py`,
    `tests/test_backtest_portfolio.py`, `tests/test_backtest_breakout_retest.py`, `tests/test_backtest_metrics.py`.

## 10. Files

- New: `backtest/baseline_data.py` (verified snapshot → provider-format OHLCV), `backtest/baseline_report.py`
  (metrics/breakdowns), `scripts/breakout_retest_baseline.py` (runner), `tests/test_breakout_retest_baseline.py`,
  `artifacts/breakout_retest_baseline/<run_id>/`, `docs/breakout-retest-baseline-report-2026-11-19.md`.
- Not modified: anything under `strategy/`, `backtest/engine.py`, `backtest/portfolio.py`, `backtest/metrics.py`,
  `config/`, `smc/`, `levels/`, `indicators/`, `backtest/v2/`.

## 11. Known limitations (stated in advance)

- **Survivorship / hindsight universe:** 25 current mega caps chosen in 2026; results are optimistic for any
  forward universe.
- **Data reuse:** these snapshots were used by V2, SW-F, RSI2 and PEAD; the legacy exit study covered 2020–2026 on
  yfinance. P2 is a segment, not a blind out-of-sample test.
- **Fill optimism:** entry at the signal bar's own close; stops filled at the level on gaps (§5 diagnostic).
- **Alphabetical entry priority** when slots or risk cap bind.
- **No Sharia screen** applied in the historical test (no point-in-time screen exists).
- Daily bars only; intra-bar order is unknown (stop-first convention).
