# SW-F: broad index ETF time-series trend timing — predeclaration

| Field | Value |
|---|---|
| Written | 2026-11-15, before any SW-F signal, return or metric was computed |
| Approval | Owner approved the design in chat on 2026-11-15 ("xa") |
| Nature | One historical backtest of a fixed rule. No optimization, no variants, no parameter search |
| Context | V2-MOM research line closed and `fwd-gate2` cancelled by the owner (2026-11-15). The research hold is lifted for this research; no new data is acquired |
| Integrity | The SHA-256 of this file is recorded in `artifacts/swf/run/run_summary.json` by the run. A run against a different hash is not this study |

## 1. Rule (immutable)

- **Instrument:** SPY. It is a **research proxy** for "a broad US equity index", **not** a Shariah-screened or halal
  tradable instrument.
- **Price for the signal:** the raw (unadjusted) daily close `C_t` of SPY, as loaded by the existing Stage R / Stage H
  loaders. Owner decision 2026-11-15; no adjusted or total-return series is used for the signal.
- **Signal at session t:** `SMA_t = (C_{t-199} + … + C_t) / 200`. `LONG` if `C_t > SMA_t`, otherwise `CASH`.
  Equality is `CASH`. Fewer than 200 closes, or any missing close in the window, is `CASH`.
- **Schedule:** the signal is evaluated only at the last XNYS session of each calendar month
  (`backtest/v2/signals.py::month_end_flags`).
- **Execution:** a trade happens only when the month-end signal differs from the current position. It executes at the
  **next session's raw open** through the frozen engine `backtest/v2/engine.py::simulate_targets` (target 100% SPY or
  0%). Never at the signal close.
- **Position:** 100% long (all available cash, cash-capped by the engine's λ rule) or 0% (all cash). No partial
  sizing, no leverage, no short, no margin.
- **Cash:** earns 0%. Dividends received while long are credited as cash (engine §11.2) and are invested only at the
  next CASH→LONG switch, exactly as B2 leaves dividend cash uninvested.
- **Fixed parameters:** SMA length 200, monthly schedule, next-open execution. No other value is run.

## 2. Data and period

- **Source:** existing repository snapshots only: Stage R `stage_r_20261007T093410Z` (2016-01-04..2022-12-30) and
  Stage H `stage_h_20261008T100604Z` (2021-01-04..2026-06-02), loaded only through `load_stage_r` / `load_stage_h`,
  which verify their manifests. No network access, no new data.
- **Splice:** one continuous series: Stage R rows for sessions ≤ 2022-12-30, Stage H rows after. Precondition: on the
  overlap 2021-01-04..2022-12-30, `open`, `close`, `q` and `d` of all 26 symbols are identical (NaN = NaN).
  **Fallback if the precondition fails (fail-closed):** no splice; two separate runs, 2016-11-01..2022-12-30 on Stage
  R and 2023-01-03..2026-06-02 on Stage H (SMA warm-up from Stage H's own history), reported separately.
- **Warm-up:** 2016-01-04..2016-10-31 (inputs only). First signal at the 2016-10-31 close.
- **Eligible (traded) period:** **2016-11-01 → 2026-06-02**, every session reported.
- **Sub-periods (fixed; the existing V2 segment boundaries):** P1 2016-11-01..2022-12-30, P2 2023-01-03..2026-06-02.
  Sub-period statistics are slices of the one full run, not re-simulations.

## 3. Benchmarks and costs

- **B2 (primary comparator):** SPY buy-and-hold, existing definition (`backtest/v2/run.py::run_family("B2")`), bought
  at the 2016-11-01 open.
- **B1 (secondary, reported as required):** equal-weight buy-and-hold of the 25-name frozen universe, existing
  definition (`run_family("B1")`). It is a different asset (a hindsight-selected stock basket), so it is not the
  hypothesis comparator.
- **Costs:** 0 / 5 / 10 bps per side (project convention); 5 bps primary, 10 bps stress. Applied by the engine to
  every fill and to the segment-end liquidation. No spread or slippage model exists beyond this.

## 4. Diagnostics (fixed)

- Full-period metrics from `backtest/v2/metrics.py::compute`: total return, CAGR, volatility, Sharpe (rf = 0),
  Sortino, max drawdown, Calmar, turnover, costs, exposure.
- Calendar years 2016 (partial, from 2016-11-01) … 2026 (partial, to 2026-06-02).
- **Regime view 1 (quarters):** each calendar quarter of the eligible period is classified by the SPY total-return
  index (`tr_index`) return over the quarter: **bull > +5%**, **bear < −5%**, **sideways** otherwise. First quarter
  starts from the 2016-10-31 close; the last quarter is partial. Strategy and benchmark returns are reported per class.
- **Regime view 2 (drawdown episodes):** on the SPY total-return index over the eligible period, every underwater
  spell (from a running peak to the recovery of that peak) whose maximum decline is ≥ 10% is an episode: **≥ 20% bear
  market**, **10–20% correction**. SW-F and B2 returns are reported from peak to trough.
- Drawdown: maximum drawdown with peak and trough dates; longest underwater duration in sessions.
- Signal statistics: monthly signals, LONG entries, exits to cash, switches, holding durations (mean, median; last
  spell censored at the segment end), share of sessions invested.
- HAC (Newey–West lag 5, `metrics.hac_t`) t-statistic of the daily return difference SW-F − B2: **diagnostic only**.

## 5. Decision gate (5 bps, against B2, full eligible period)

- **B-a:** `MaxDD(SW-F) ≤ 0.75 × MaxDD(B2)`.
- **B-b:** `Sharpe(SW-F) ≥ Sharpe(B2)`.
- **B-c:** in each sub-period P1 and P2, B-a or B-b holds.

| Decision | Condition |
|---|---|
| **PROMISING** | B-a and B-b and B-c at 5 bps, and B-a and B-b also at 10 bps |
| **FAIL** | at 5 bps, neither B-a nor B-b holds on the full period |
| **INCONCLUSIVE** | anything else |

PROMISING is not evidence of an edge: about ten years contain only a few drawdown episodes.

## 6. Validation required before results are used

- Look-ahead: for every month-end, the signal computed on data truncated at that close equals the signal computed on
  the full data; the signal is unchanged when every later close is perturbed.
- Execution: every fill is at the open of the session immediately after a month-end decision close, at that open's
  raw price.
- Determinism: two in-process runs produce identical fills, equity and decisions.
- Splice precondition (§2).

## 7. Not done (backlog only)

Other SMA lengths, other averages, other frequencies or execution prices, filters, stops, sizing rules, other
instruments, a Shariah-screened ETF run. A failed or inconclusive result is not re-parameterized.

## 8. Addendum A (2026-11-15, written after the splice check failed and before any SW-F result was computed)

- **Event:** the §2 splice precondition failed on exactly one cell: CSCO cash dividend on 2021-01-04 (Stage R 0.36,
  Stage H 0.0). Cause: `load_stage_h` drops events on the Stage H snapshot's first session (FIRST_SESSION_UNTESTABLE
  rule). SPY is unaffected. As predeclared, the splice is **not** done and the §2 fallback applies.
- **Fallback runs:** P1 = Stage R data, segment 2016-11-01..2022-12-30. P2 = Stage H data, segment
  2023-01-03..2026-06-02, SMA warm-up from Stage H's own sessions; P2 starts flat, so a LONG signal at the 2022-12-30
  close is entered at the 2023-01-03 open. Each run ends with the engine's segment-end liquidation cost. B1 and B2 are
  run in each segment with their existing definitions.
- **Full-period figures for the §5 gate (not specified in §2–§5; fixed here):** the daily returns of the P1 and P2 runs
  are concatenated in date order and treated as one series for SW-F, B1 and B2 alike (Sharpe, max drawdown, CAGR,
  calendar years, regimes, episodes). The P1/P2 boundary therefore carries one extra liquidation and re-entry cost for
  every series. B-c uses the P1 and P2 runs directly. Nothing else in §1–§7 changes.
