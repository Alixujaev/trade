# V1 breakout-retest baseline report (2026-11-19)

Run `baseline-v1_20261119T203338Z` (`artifacts/breakout_retest_baseline/baseline-v1_20261119T203338Z/`); spec
`docs/breakout-retest-baseline-spec-2026-11-19.md` (`56c3bdb`); code commit `43ab655`.
Labels: **FACT** = read from the run artifacts; **OBSERVATION** = a pattern across facts; **HYPOTHESIS** = an untested explanation.
All breakdowns are diagnostic only. None of them was used to select trades, tickers or periods.

## 1. What was tested

| Item | Frozen value |
|---|---|
| Strategy | `strategy/breakout_retest.py::generate_breakout_retest_signals`, repository defaults, **LONG-only** |
| Entry | Close above a confirmed resistance zone with volume ≥ 1.5× MA20 and the ticker's own trend BULLISH (EMA20 > 50 > 200, close > EMA200). Then a retest within 0.25 ATR in ≤ 15 bars, and confirmation in ≤ 5 bars. Entry is the confirmation bar's **close** |
| Stop / target | Stop = zone bottom − 1.0 × ATR(14) (the "structure" mode). Target = nearest resistance if R:R ≥ 1.5, else entry + 2R. The gate is MIN_BREAKOUT_RR 1.5 |
| Simulator | `backtest/portfolio.py::simulate_portfolio`, `PortfolioConfig` defaults: 100,000 capital, 1% risk per trade on realized equity, max 10 positions, max 10% open risk, one position per symbol, exit_mode `fixed` |
| Fill rules | If stop and target are hit in the same bar, the stop wins. Stops fill at the stop level, even on gaps. An open position at the segment end exits at the last close (`end_of_data`) |
| R | Price-only, measured from the original stop (engine). Net R = net $ pnl / planned $ risk |
| Data | Alpaca SIP `bars_all` daily snapshots, both manifest-verified: Stage R `stage_r_20261007T093410Z` (`aefef19d…`) and Stage H `stage_h_20261008T100604Z` (`eff95959…`). Nothing after 2026-06-02 was loaded |
| Universe | All 25 tickers of `FROZEN_DAY_UNIVERSE`. SPY is used for the regime label and benchmark only |
| Periods | P1 entries 2016-01-04 → 2022-12-30. P2 entries 2023-01-03 → 2026-06-02, with 2021-22 used as warmup only. Each segment starts with a fresh 100,000. P2 is a later segment, **not a blind out-of-sample test** (spec §11) |
| Costs | GROSS has none. NET = commission 5 bps per side + slippage 5 bps per side, about 20 bps round trip (`BREAKOUT_COMMISSION_PCT`, `BREAKOUT_SLIPPAGE_PCT`). There is **no separate spread model** in the existing engine (undefined) |
| Regime labels | The existing `strategy/trend.py::compute_trend_regime` applied to SPY. No new model was built |
| Undefined in the repo | No spread model, no exclusions, no short side, no time stop |

## 2. Baseline results

| Metric | P1 GROSS | P1 NET | P2 GROSS | P2 NET |
|---|---|---|---|---|
| Trades (stop / target / end-of-data) | 214 (112/98/4) | 214 | 142 (69/70/3) | 142 |
| Win rate | 46.73% | 46.73% | 51.41% | 51.41% |
| Avg win / avg loss (R) | +1.957 / −0.990 | +1.918 / −1.023 | +1.949 / −1.000 | +1.914 / −1.037 |
| Median win / median loss (R) | +2.0 / −1.0 | — | +2.0 / −1.0 | — |
| Avg win / avg loss ($) | 2,706.51 / −1,527.44 | 2,562.90 / −1,514.47 | 2,617.86 / −1,326.73 | 2,513.96 / −1,338.68 |
| Largest win / loss ($) | 4,209.13 / −2,132.42 | 3,911.33 / −2,122.06 | 3,867.33 / −1,895.64 | 3,632.47 / −1,914.19 |
| Largest win / loss (R) | +2.00 / −1.00 | — | +2.51 / −1.00 | — |
| Mean R (expectancy) | **0.387** | net **0.351** | **0.516** | net **0.480** |
| Mean R, bootstrap CI95 (10k, seeded) | [0.192, 0.586] | [0.156, 0.549] | [0.268, 0.761] | [0.233, 0.726] |
| Median R / std R | −1.0 / 1.485 | −1.011 / 1.482 | +0.864 / 1.492 | +0.846 / 1.492 |
| Total R | 82.84 | 75.10 | 73.28 | 68.20 |
| Payoff ratio | 1.977 | 1.874 | 1.949 | 1.847 |
| Profit factor, R / $ | 1.734 / 1.554 | 1.644 / 1.484 | 2.062 / 2.088 | 1.954 / 1.987 |
| Return / CAGR | 96.52% / 10.15% | 83.64% / 9.09% | 99.56% / 22.45% | 91.15% / 20.92% |
| Sharpe / Sortino | 0.889 / 1.201 | 0.804 / 1.079 | 1.884 / 2.947 | 1.768 / 2.743 |
| Max DD | 27.64% | 28.04% | 11.82% | 12.05% |
| DD peak → trough → recovery | 2020-02-19 → 2020-03-20 → 2021-07-06 | → 2021-07-14 | 2025-01-28 → 2025-04-08 → 2025-10-08 | → 2025-10-27 |
| Sessions: fall / recovery / longest underwater | 22 / 325 / 346 | 22 / 331 / 352 | 49 / 126 / 174 | 49 / 139 / 187 |
| Max loss / win streak (trades) | 26 / 7 | 26 / 7 | 9 / 7 | 9 / 7 |
| Avg hold, sessions (days); max sessions | 35.9 (52.1); 567 | same | 25.9 (37.7); 166 | same |
| Max open risk; max / avg positions | 9.24%; 10 / 5.08 | 9.24% | 7.10%; 8 / 4.52 | 7.11% |
| Mean risk at entry; trades sized below the 1% rule | 0.920%; 34 (median 0.45%) | 0.919% | 0.919%; 28 (median 0.62%) | 0.918% |
| Share of sessions invested; mean utilization | 87.9%; 55.5% | 87.9%; 55.5% | 96.6%; 64.1% | 96.6%; 64.2% |
| Skipped: already open / no cash / risk cap / max positions | 168 / 28 / 3 / 1 | same | 100 / 36 / 0 / 0 | same |
| Target source (2R fallback / resistance) | 207 / 7 | same | 128 / 14 | same |
| Gap-through stops; R lost if filled at the open | 20 of 112 (17.9%); −4.01R | same | 20 of 69 (29.0%); −6.97R | same |
| SPY buy-and-hold: return / max DD / Sharpe | 113.70% / 33.79% / 0.676 | | 108.07% / 18.75% / 1.505 | |
| Equal-weight 25-ticker buy-and-hold | 355.77% / 50.49% / 0.877 | | 339.24% / 25.48% / 1.959 | |

**Gross vs net.** Costs remove 7.74R in P1 (12.88 pp of return) and 5.08R in P2 (8.41 pp), about 0.036R per trade. Slippage is 5 bps per side, about 10 bps of the 20 bps round trip. Gross R ("r") is identical in both cost cases because R is price-only. Net R carries the costs.

**Breakdowns (NET run, diagnostic only; every figure is net R unless marked gross):**

- **By year, mean net R:**
  - P1: 2016 +1.10 (n = 7, small sample), 2017 +1.13, 2018 +0.08, 2019 +0.66, 2020 +0.07, 2021 +0.42, **2022 −0.35**.
  - P2: 2023 +0.88, 2024 +0.23, 2025 +0.28, 2026 +0.65 (n = 12).
- **By quarter (total net R):**
  - P1: 25 quarters with trades, 9 negative, 18 flagged small (n < 10).
  - P2: 14 quarters, 2 negative, 6 small.
- **By SPY regime:**
  - P1: BULLISH n = 143, +0.61R. **NEUTRAL n = 56, −0.32R, win rate 25%, cumulative R drawdown 22.9R gross (24.1R net).** BEARISH n = 15, +0.37R.
  - P2: BULLISH n = 123, +0.47R. NEUTRAL n = 18, +0.63R. BEARISH n = 1.
- **By ticker:** in P1, 10 of 25 tickers have ≥ 10 trades. In P2, all 25 have fewer than 10.
  - P1: 5 of 25 tickers have total net R ≤ 0. The worst is XOM, −4.36R net (−4R gross, n = 7).
  - P2: 4 of 25. The worst is PEP, −4.35R net (−4R gross, n = 7).
- **By direction:** LONG only (214 / 142).

## 3. What the results actually tell us

### FACT
- Integrity passed on every check in all four runs. The checks were: P&L sum equals the equity change; final mark-to-market equals final capital; trade count, position count and max drawdown match the engine; exits come after entries; entries fall inside the window; no trade risks more than 1%; open risk stays within the 10% cap at each entry; positions never exceed 10; full legs only. `integrity_ok = True`, and the frozen files are clean.
- Expectancy is positive in both segments after costs: +0.351R and +0.480R. The bootstrap CI95 lower bounds are 0.156R and 0.233R, both above zero.
- 26 consecutive losses closed between 2020-02-24 and 2020-03-23. Twenty of those trades were in the SPY NEUTRAL regime. That run is the P1 drawdown of 28.04%.
- 27 of 112 P1 stops, and 16 of 69 P2 stops, first reached ≥ +1R of favorable excursion.
- The strategy returned less than SPY buy-and-hold in both segments: 83.6% vs 113.7%, and 91.2% vs 108.1%. It was far behind equal-weight buy-and-hold of the same 25 tickers: 355.8% and 339.2%. It did so with a higher Sharpe than SPY (0.80 vs 0.68; 1.77 vs 1.51) and a lower max drawdown.

### OBSERVATION
Here is how the results map onto the brief's Cases A–G:

| Case | Verdict | Evidence |
|---|---|---|
| A (too few trades) | Not met | 214 and 142 trades, both ≥ 30 |
| B (high win rate, negative expectancy) | Not met | |
| C (low win rate, positive expectancy) | Applies to P1 | 46.7% win rate at about a 2:1 payoff is acceptable as designed |
| D (positive gross, negative net) | Not met | Costs cost about 0.036R per trade |
| E (one strong period) | Partially | Every year is positive except 2022, but the level varies 0.07R → 1.13R |
| F (strong in-sample, weak out-of-sample) | Not shown | P2 ≥ P1, but P2 is not blind |
| G (large drawdown despite positive expectancy) | **Yes in P1** | 28% drawdown, 26-trade loss streak, 352 sessions underwater |

Other patterns:
- The exit is in practice a fixed 2R target: 207 of 214 and 128 of 142 targets are the fallback.
- Results are stable across the two segments.
- Costs are not what limits the result: they take about 0.036R per trade. Whether capital limits (H3) or correlated stop-outs (H2) are the binding constraint is untested.

### HYPOTHESIS
- (H1) The fill assumptions make the baseline optimistic. Entry fills at the same close that confirms the signal, and gap stops fill at the stop level.
- (H2) Losses cluster when the market is not trending, because all positions are correlated longs.
- (H3) Wide structural stops make the 1% risk rule infeasible under cash limits, which caps returns.

## 4. Main weaknesses

This is ranked as a validity gate, not as the largest observed damage. The largest damage observed is #2.

**1. Untested execution assumption (validity gate).**
- *Evidence:*
  - The entry fills at the confirmation bar's own close. Its effect cannot be measured from daily bars.
  - The measured part is small. Gap-through stops were 17.9% of stops in P1 and 29.0% in P2. Re-pricing them at the open costs −4.01R and −6.97R, which is 5.3% and 10.2% of NET total R. Mean net R would fall to about 0.33R and 0.43R.
- *Mechanism:*
  - Filling at the signal close assumes market-on-close-style execution. That is feasible but optimistic.
  - Next-open is the conservative alternative. It is not the only realistic fill.
  - Gap stops can't fill better than the open.
- *Confidence:* high that the effect goes against the strategy. Low on how large it is.
- *Experiment:* a next-open entry. The rules are frozen in §6.
- *Expected outcome:* mean net R falls but stays > 0.05R in both segments.
- *Rejection criterion:* the "edge survives conservative execution" hypothesis is rejected if mean net R is ≤ 0.05R in either segment.

**2. Correlated clustered losses (Case G).**
- *Evidence:*
  - P1 SPY-NEUTRAL trades: −0.32R mean net R, 25% win rate, 22.9R gross (24.1R net) R-drawdown (n = 56).
  - The 26-loss streak in February–March 2020 (20 of 26 trades NEUTRAL) drove the 28.0% max drawdown and 352 sessions underwater.
  - 2022 came in at −0.35R.
  - *Counter-evidence:* P2 NEUTRAL is +0.63R (n = 18).
- *Mechanism:* up to 10 long positions in correlated large caps get stopped together when the market turns.
- *Confidence:* low to medium. The pattern is driven by one episode and is contradicted in P2.
- *Experiment (later):* a predeclared SPY-regime entry gate. P1 and P2 are both already seen, so only forward data after the protocol boundary can confirm it. A P1/P2 result is in-sample.
- *Expected outcome:* lower max drawdown without lower mean net R.
- *Rejection criterion:* max drawdown does not improve by ≥ 25% relative, or mean net R falls in either segment.

**3. Sizing infeasibility (capital-bound).**
- *Evidence:*
  - Trades sized below the 1% rule: 34 of 214 (median 0.45%) and 28 of 142 (median 0.62%).
  - Skips for no cash: 28 and 36.
  - Skips because the symbol was already open: 168 and 100.
  - Median stop distance is 6.15% and 5.88% of price, which means about 16% notional per 1% risk.
  - Mean utilization is 55–64%.
  - Returns trail both benchmarks.
- *Mechanism:* 10 slots × about 16% notional is more than 100% of equity, so the cash cap binds.
- *Confidence:* medium. The accounting is fact; the effect on return is uncertain.
- *Experiment (later):* report what the sizing would be if the cap did not bind, as a diagnostic, before changing any rule.
- *Expected outcome:* quantifies how much return is lost to the cap.
- *Rejection criterion:* capped trades and skips explain less than 10% of the return gap to SPY.

## 5. Strategy decision

**`KEEP_FOR_ITERATION`.**
- The mechanical §8 result: NET trades are 214 and 142 (≥ 30), integrity is OK, and gross mean R is 0.387 and 0.516. Neither segment is ≤ 0, so the REJECT conditions are not met.
- A named failure mode exists: correlated clustered losses (Case G, weakness 2).
- An open validity question also remains: execution (weakness 1).
- This is not a deployment recommendation. The edge has to survive the conservative-execution check before anything else is tested.

## 6. Next experiment

**Next-open entry, single change: the fill moves from the signal close (bar k) to the open of bar k+1.**

These rules are frozen now, before any run:
- **(a) Bar k+1 is evaluated.** Stop and target are checked against bar k+1's full range. If both are touched in that bar, the stop wins, which is the engine's existing rule. Today the engine scans from `entry_index_pos + 1`, so bar k+1 would otherwise be skipped. That would be optimistic.
- **(b) The R denominator is open(k+1) − original stop.** The stop and target price levels are unchanged. Signal-time R is reported alongside for comparison.
- **(c) If open(k+1) ≤ stop or ≥ target, no trade is taken.** Each such case is counted and reported by reason.
- **(d) The MIN_BREAKOUT_RR 1.5 gate is not re-applied.** The strategy's levels stay frozen. Only (c) can remove a trade.
- **(e) Sizing is 1% of realized equity / (open(k+1) − stop)**, with the existing caps.
- **(f) This is not a plain re-run.** `strategy/` and the engine stay frozen, so it needs a new harness-level transform of each `TradeSetup`, under a new dated spec that freezes (a)–(e).

Everything else stays identical: costs (GROSS and NET), data pins, universe, P1/P2, metrics, and the gap-through-stop diagnostic.

**Primary metric:** mean net R per segment, with its CI95.
**Pass:** mean net R > 0.05R in both segments.
**Fail (hypothesis rejected):** mean net R ≤ 0.05R in either segment.

Not implemented in this task.

## 7. Validation

- **Tests run, targeted only (the full suite was never run):**
  - Command: `python -m pytest tests/test_breakout_retest.py tests/test_backtest_engine.py tests/test_backtest_portfolio.py tests/test_backtest_breakout_retest.py tests/test_backtest_metrics.py tests/test_baseline_data.py tests/test_baseline_report.py tests/test_breakout_retest_baseline.py -q`
  - Result: **119 passed**, 0 failed, 1 third-party warning (a websockets DeprecationWarning).
  - Existing strategy and engine tests: 13 + 14 + 19 + 12 + 9.
  - New tests: 9 + 24 + 19.
- **How the 12 required checks are covered:**

| # | Check | Test(s) |
|---|---|---|
| 1 | Actual implementation | `test_runner_uses_the_existing_strategy_and_engine` |
| 2 | No logic modified | `test_frozen_files_identical_to_head` (14 files, LF-normalised) |
| 3 | No future data | `test_no_future_data_truncation_invariance_on_real_bars` (AAPL, NVDA, XOM; cuts 400, 800, 1200, 1600) and `test_frame_refuses_bar_after_boundary` |
| 4 | Valid entry timestamps | `reconcile.entries_inside_window`, `test_reconcile_flags_entry_outside_window` |
| 5 | Exits after entries | `test_reconcile_all_pass_and_exit_after_entry` |
| 6 | Sizing per the risk rules | `test_gross_trade_accounting_and_sizing`, both open-risk-cap tests |
| 7 | Deterministic stop/target | `test_subset_run_reconciles_and_is_deterministic` (two generations byte-identical), the truncation test (compares entry, stop and target), `test_fill_realism_counts_gap_through_stop` |
| 8 | Costs per the existing model | `test_net_costs_follow_existing_model` (1958.0005) |
| 9 | Trade accounting reconciles | `test_session_frame_reconciles_with_engine`, run reconciliation |
| 10 | Equity / drawdown reconcile | `test_drawdown_*`, `max_drawdown_matches_engine` |
| 11 | Determinism | `test_subset_run_reconciles_and_is_deterministic` (byte-identical), `test_bootstrap_is_deterministic` |
| 12 | Existing strategy tests pass | the existing files above |

- **Files created:**
  - `backtest/baseline_data.py`
  - `backtest/baseline_report.py`
  - `scripts/breakout_retest_baseline.py`
  - `tests/test_baseline_data.py`
  - `tests/test_baseline_report.py`
  - `tests/test_breakout_retest_baseline.py`
  - `artifacts/breakout_retest_baseline/baseline-v1_20261119T203338Z/` (18 files)
  - the plan file and this report
- **Files changed:** none existing.
- **Git diff:** `git diff --stat 56c3bdb..eb55932` (code and run, before this report) gives 25 files changed, 12,700 insertions, 0 deletions. The report adds one docs file.
- **Independent reproduction:** the final reviewer re-ran the CLI at `e70078e` into a temporary directory. All 16 per-segment artifacts were byte-identical (LF-normalised). A truncation check over all 25 tickers × P1/P2 × 5 cuts found 0 mismatches across 226 non-vacuous cuts. `git diff --name-only 56c3bdb..HEAD` over the frozen paths (`strategy/ config/ smc/ levels/ indicators/ backtest/v2/ backtest/engine.py backtest/portfolio.py backtest/metrics.py`) lists **0 files**, and `frozen_files_dirty == ""`.
- **Strategy logic unchanged:** confirmed.
