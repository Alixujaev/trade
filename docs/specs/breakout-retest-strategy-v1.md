# Breakout-Retest Strategy Specification v1

> **Canonical contract:** `docs/specs/breakout-retest-strategy-v1.json`. This file explains it. If the two ever
> differ, the JSON wins and the difference is a defect in this file.
> **Drift check:** `tests/test_breakout_retest_spec_v1.py`.
> **Status:** `CONDITIONALLY_ACCEPTED_FOR_CONTINUED_VALIDATION`. Not live-ready. Not ready for real capital.
> **OOS / forward testing:** `PAUSED`.

This document records the existing V1 breakout-retest strategy exactly as the frozen code and the frozen P1/P2
baseline evidence define it. It adds no parameter, indicator, filter or behavior. Nothing was run to write it.

## 1. Strategy identity

| Item | Value |
|---|---|
| Canonical function | `strategy/breakout_retest.py::generate_breakout_retest_signals`, all repository defaults, `require_trend=True` |
| Direction / timeframe | LONG only (no short side) / daily bars |
| Strategy file LF SHA-256 | `787ef85b2d1ef5b1ecdda6a8f9456a159a3e2e4722f23f7584473bdd7f48eade` |
| Parameter hash | `38c35e08521d46c548cb2f056ac4203981d457e942d0ab123ad8978d3026489b` |
| Universe hash | `10689b63e6bd2d5a087f6c8bc6134cd1a175aad335cb5490b120e160012ed2c1` (25 tickers) |
| Baseline spec LF SHA-256 | `6db86f0587dd969f24e5e0f9cafb3b9ef26da8f8871f9ef80d3b500389a1927f` |
| Evidence run | `artifacts/breakout_retest_baseline/baseline-v1_20261119T203338Z` (code commit `43ab655`) |
| Historical simulator | `backtest.portfolio.simulate_portfolio`, `PortfolioConfig` defaults, `exit_mode="fixed"` (evidence only) |

All hashes are copied from `artifacts/designs/breakout-retest-oos-v1.json`. None was regenerated. The 14 frozen
files and their LF hashes are listed in the JSON (`frozen_provenance`).

**Parameters** (`config/settings.py`, covered by the parameter hash):

| Group | Values |
|---|---|
| Structure | `SWING_LOOKBACK` 5, `ATR_PERIOD` 14 |
| Breakout | `VOLUME_MA_PERIOD` 20, `VOLUME_BREAKOUT_RATIO` 1.5, trend EMA 20 / 50 / 200 |
| Retest / confirmation | `RETEST_TOLERANCE_ATR_MULT` 0.25, `RETEST_MAX_BARS` 15, `CONFIRMATION_MAX_BARS` 5 |
| Stop / target | `BREAKOUT_STOP_MODE` structure, `BREAKOUT_SL_ATR_MULT` 1.0, `BREAKOUT_TP_R_MULTIPLE` 2.0, `MIN_BREAKOUT_RR` 1.5 |
| Risk | `RISK_PCT_PER_TRADE` 0.01, `MAX_CONCURRENT_POSITIONS` 10, `MAX_PORTFOLIO_RISK_PCT` 0.10 |
| Costs | `BREAKOUT_COMMISSION_PCT` 0.0005, `BREAKOUT_SLIPPAGE_PCT` 0.0005 |

**Not covered by the parameter hash:** the zone-clustering values `SR_CLUSTER_ATR_MULT` 0.5, `SR_CLUSTER_PCT` 0.01,
`SR_MIN_TOUCHES` 3 and `SR_TOUCH_SATURATION` 5. They are pinned only through the `config/settings.py` file hash.

## 2. Signal lifecycle

The lifecycle runs per ticker, on that ticker's full daily OHLCV history (`strategy/breakout_retest.py:181-262`).

1. **Minimum length.** Fewer than 11 bars (`2 × SWING_LOOKBACK + 1`) gives no signals.
2. **Swings.** Bar `i` is a swing high if its high is strictly above the 5 highs before it and the 5 highs after
   it. The swing is confirmed at bar `i + 5` (`smc/structure.py:23-78`).
3. **Resistance zones.** Swing highs are clustered in confirmation order. A zone is born when 3 swings cluster
   together. Its top is the highest member price and its bottom the lowest. It exists from its last member's
   confirmation bar, and later touches never change it (`levels/support_resistance.py`).
4. **Breakout.** Scanning starts at the zone's confirmation bar. The breakout bar `b` is the first bar where all
   three hold:
   - `close > zone.top`;
   - `volume / SMA20(volume) ≥ 1.5`, where the SMA includes bar `b`;
   - the ticker's own trend is BULLISH: `close > EMA200`, `EMA20 > EMA50` and `EMA50 > EMA200`.

   Volume and trend are checked **only on the breakout bar**.
5. **Retest.** Bars `b+1 … b+15` are searched, with `tol = 0.25 × ATR` on each bar.
   - A close below `zone.bottom − tol` **invalidates** the attempt.
   - Otherwise, a bar whose low lies within `[bottom − tol, top + tol]` and whose close is at least
     `bottom − tol` is the **retest**.
   - On failure, the search resumes after the invalidation bar or after the window.
6. **Confirmation.** The confirmation bar `k` is the first bar in `[retest, retest + 5]` (6 bars inclusive) with
   `close > open` and `close > zone.top`.
   - **The confirmation bar may be the retest bar itself.**
   - Bars between the retest and the confirmation are not re-checked for invalidation.
   - With no confirmation, the search resumes at `retest + 1`.
7. **Setup.** Entry, stop, target and the R:R gate are computed on bar `k` (§3–§4). The search then resumes at
   `k + 1`. Zones are never consumed, so one zone can produce later setups.
8. **Dedup.** If several zones produce a setup on the same bar, the one with the latest breakout is kept.
9. **Portfolio admission and exit.** See §4 and §5.

Indicator definitions:
- **ATR:** a simple rolling mean of true range over 14 bars, not Wilder smoothing (`indicators/atr.py`). A NaN ATR
  is read as 0.
- **EMA:** `ewm(span, adjust=False, min_periods=span)` (`indicators/ema.py`).

## 3. Entry contract

| | |
|---|---|
| **Canonical model** | **`SIGNAL_BAR_CLOSE`**, status `CANONICAL`, evidence basis `BASELINE_V1` |
| Signal bar | confirmation bar `k` |
| Entry price / time | `close[k]` / `df.index[k]` |
| Next-open (`next-open-v1`) | **`NON_CANONICAL`**, a separately tested execution experiment. It is not a v1 variant. It recorded PASS (mean net R 0.388 / 0.461) and is excluded from the frozen OOS protocol |
| Live execution gap | **`OPEN` (OIM-01).** The evidence fills at the close of the same bar that confirms the signal. The signal is only known once that bar has closed. A live implementation must define how the order is submitted and how the fill is confirmed after the confirmation bar closes |

## 4. Stop / target contract

- **Stop:** `zone.bottom − 1.0 × ATR[k]`, using the ATR on the entry bar. If `entry − stop ≤ 0`, there is no setup.
  The stop never moves.
- **Target:**
  - `R = entry − stop`.
  - If the nearest RESISTANCE zone already confirmed at `k`, with its bottom above the entry, gives
    `(bottom − entry) / R ≥ 1.5`, the target is that zone's bottom.
  - Otherwise the target is `entry + 2.0 R` (the fallback).

  The planned R:R must be at least 1.5. The target never moves. In the evidence, almost all targets were the
  fallback: 207 of 214 trades in P1 and 128 of 142 in P2.
- **Exit:** checked from bar `k+1`.
  - `low ≤ stop` exits at the stop price; otherwise `high ≥ target` exits at the target price.
  - If both are touched in one bar, the stop wins.
  - Gaps fill at the level price, not the open.
  - There is no time stop, no trailing stop and no partial exit.
  - In the historical simulation, a position still open at the end of the data exits at the last close.

## 5. Risk contract

| Item | Rule (`backtest/portfolio.py:650-695`) |
|---|---|
| Risk per trade | 1% of **realized** equity (not mark-to-market) ÷ `(entry − stop)` shares |
| Equity cap | notional ≤ realized equity |
| Portfolio risk | open risk (sum of planned risk at the original stops) + the new risk must be ≤ 10% of realized equity, otherwise the trade is skipped |
| Cash | no leverage. If notional exceeds free cash, the position shrinks to fit the cash (checked after the risk cap) |
| Positions | at most 10 concurrent, at most 1 per symbol |
| Ordering | within a session, candidates are taken in `(entry_ts, symbol)` order, i.e. alphabetically. Entries are admitted **before** that session's exits, so a position closing that day still holds its slot and its symbol |
| Share rounding | none; the evidence uses fractional shares |
| Skip reasons | `equity<=0`, `symbol_already_open`, `max_concurrent`, `degenerate_setup`, `portfolio_risk_cap`, `insufficient_capital` |
| Not defined | account drawdown limit, daily loss limit, sector or correlation limit |

## 6. Data contract

- **Bars:** daily OHLCV, one row per XNYS session, tz-aware UTC index, sorted and unique, with no NaN.
- **Evidence data:** Alpaca SIP `bars_all` (split and dividend back-adjusted as of the snapshot date), from pinned
  snapshots:
  - P1 `stage_r_20261007T093410Z` (`aefef19d…`);
  - P2 `stage_h_20261008T100604Z` (`eff95959…`).

  Nothing after 2026-06-02 is loaded. SPY is used for labels and benchmarks only.
- **Warmup:**
  - at least 11 bars for any output;
  - 200 bars before the trend filter can be BULLISH (EMA200);
  - ATR needs 14 bars and the volume SMA needs 20;
  - swings confirm with a 5-bar lag, and a zone needs 3 clustered swing highs.

  In the evidence, P2 used 2021-01-04 to 2022-12-30 as warmup only.
- **History-start dependence:** zones and EMAs depend on the first bar of the history. The live history length is
  `OPEN` (OIM-04).
- **Live data source:** `OPEN` (OIM-03).

## 7. No-lookahead contract

**Allowed at decision bar `k`:**
- the OHLCV of bars `0…k`, including `close[k]` and the full-session `volume[k]`;
- swings and zones already confirmed by the current bar;
- indicator values at or before the current bar.

**Forbidden:**
- any bar after `k`;
- swings or zones that are not yet confirmed;
- future corporate actions beyond what the evidence's as-of adjustment embeds;
- exit outcomes when admitting or sizing a trade.

`SIGNAL_BAR_CLOSE` uses `close[k]` and `volume[k]` both to decide and to fill. That is an evidence convention; its
live counterpart is OIM-01. The truncation-invariance test in `tests/test_breakout_retest_baseline.py` checks that
no future bar is used.

## 8. Cost / execution assumptions (evidence only)

- **NET case:**
  - commission is 5 bps per side on notional;
  - slippage is 5 bps adverse per side (`entry × 1.0005`, `exit × 0.9995`);
  - the round trip is about 20 bps.
- **GROSS case:** no costs.
- **R:** price-only, measured from the original stop. Net R = pnl ÷ planned risk dollars.
- **Not modelled:** spread, impact, borrow, financing and taxes.
- **Gap-through stops:** reported but never applied. They were 20 of 112 stops in P1 (−4.01R if filled at the
  open) and 20 of 69 in P2 (−6.97R).

## 9. Evidence (historical, in-sample; P2 is not blind OOS)

| | P1 (2016-01-04 → 2022-12-30) | P2 (2023-01-03 → 2026-06-02) |
|---|---|---|
| Trades / win rate | 214 / 46.73% | 142 / 51.41% |
| Mean R gross / **net** | 0.387 / **0.351** | 0.516 / **0.480** |
| Net mean R, CI95 | [0.156, 0.549] | [0.233, 0.726] |
| Net return / CAGR / max DD / Sharpe | 83.64% / 9.09% / 28.04% / 0.804 | 91.15% / 20.92% / 12.05% / 1.768 |
| SPY buy-and-hold / equal-weight 25 (context) | 113.70% / 355.77% | 108.07% / 339.24% |

Diagnostics. All are descriptive, and none changed the strategy.

| Diagnostic | Label |
|---|---|
| concentration-robustness-v1: tickers, top winners, leave-one-year-out, ±10% one-at-a-time perturbation of signal arguments | `ROBUSTNESS_SUPPORT`. The lowest variant mean net R was 0.294 (P1) and 0.396 (P2) |
| portfolio-constraint-v1 | `CONSTRAINTS_NOT_MATERIAL` (Δ −0.008 / +0.019 R) |
| loss-clustering-overlap-v1 | `CLUSTERING_CONSISTENT_WITH_LOCAL_DEPENDENCE_NULL` (`H_SENSITIVE`) |
| regime-dependence-v1 | `INCONCLUSIVE`. Time variation is clear, and the volatility regime was not run |
| next-open-v1 | PASS, `NON_CANONICAL` (execution experiment only) |

## 10. Known limitations

The full list (LIM-01…LIM-14) is in the JSON. The material ones:
- **No blind OOS or forward result.** P2 is a later in-sample segment, and OOS is paused.
- **Survivorship / hindsight universe.** The 25 tickers are present-day mega caps chosen in 2026, not point-in-time.
  The snapshots were also reused by earlier research.
- **Daily-bar execution.** Entries fill at the confirmation close, gaps fill at the level, and intrabar order is
  unknown (stop-first).
- **Regime / time dependence is unresolved.** In P1, SPY-NEUTRAL entries had −0.32R (n = 56), and 2022 had −0.35R.
- **Benchmarks.** Returns trail SPY and equal-weight buy-and-hold in both segments, with a lower drawdown and a
  higher Sharpe than SPY.
- **Sample size.** There are 214 and 142 trades; in P2, every ticker has fewer than 10 trades.
- **Sizing and holding.** Shares are fractional, priority is alphabetical, there is no time stop (the longest hold
  was 567 sessions), and there is no Sharia screen.
- **Unhashed dependencies.** `smc/structure.py` and `indicators/atr.py` are on the signal path but outside the 14
  frozen files. The `SR_*` values are outside the parameter hash.

## 11. Validation status

**`CONDITIONALLY_ACCEPTED_FOR_CONTINUED_VALIDATION`**: historically promising, and further validation is required.
It is **not** live-ready and **not** ready for real capital.

Status lineage:
1. `KEEP_FOR_ITERATION`: the baseline classification.
2. `KEEP_FOR_FURTHER_VALIDATION`: the handoff document.
3. The current status above.

## 12. Future validation gates (existing, frozen, PAUSED)

| Gate | State | Rule |
|---|---|---|
| `breakout-retest-oos-v1` (`96a89af2…`) | `OOS_EXECUTION_BLOCKED_PENDING_GOVERNANCE_APPROVAL` | INVALID → INCONCLUSIVE if fewer than 30 trades → PASS if mean net R > 0.05 → FAIL. Recorded as most likely INCONCLUSIVE |
| `breakout-retest-regime-forward-v1` (`dbd755e4…`) | `FROZEN_PENDING_FORWARD_DATA`, 2026-11-23 → 2030-11-26 | n ≥ 30 per regime; SUPPORTED iff Δ > 0 and the CI lower bound is > 0 |

None is executed under this spec.

## 13. Open implementation items

| ID | Item |
|---|---|
| OIM-01 | Live entry: order submission and fill confirmation after the confirmation bar closes |
| OIM-02 | Live stop and target order types, and gap handling |
| OIM-03 | Live daily-bar source, adjustment policy and session-close timing |
| OIM-04 | History window fed to the signal function |
| OIM-05 | Integer-share rounding and minimum order size |
| OIM-06 | Live source of realized equity, free cash and open risk |
| OIM-07 | Whether to pin `smc/structure.py` and `indicators/atr.py` |
| OIM-08 | Any universe other than the frozen 25 is unvalidated |
