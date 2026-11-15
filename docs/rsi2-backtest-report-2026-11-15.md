# RSI(2) mean reversion on SPY — historical backtest report

| Field | Value |
|---|---|
| Date | 2026-11-15 |
| Decision | **FAIL** (predeclared gate, §21) |
| Predeclaration | `artifacts/rsi2/predeclaration.md`, SHA-256 `589700dc…6d66` (recorded in `run_summary.json`); written before any data was read |
| Code / tests | `backtest/rsi2.py`, `tests/test_rsi2.py` (new) |
| Artifacts | `artifacts/rsi2/run/` (`run_summary.json`, `diagnostics.json`, `full/`, `P1/`, `P2/` incl. `signal_trace.json`) |
| Label | SPY = **research proxy**, not Shariah-screened. Same mechanism family as the STOPPED V2-STR. Historical, non-blind, not forward evidence |

Labels used below: **FACT** (computed and recorded in the artifacts), **OBSERVATION** (a pattern in the facts),
**HYPOTHESIS** (an untested explanation) and **RECOMMENDATION**.

## 1. Research question

Does a fixed, textbook RSI(2) mean-reversion rule, long-only on a broad US index proxy, deliver better risk-adjusted
performance than buying and holding the same index, without depending on a few trades, costs or regimes?

## 2. Decision this research supports

Whether to spend more research time on a short-horizon index mean-reversion line. Nothing about live trading is
decided here.

## 3. Predeclared strategy (FACT; predeclaration §1)

- **Indicators:** SPY raw close C; SMA5 and SMA200 (fsum mean); Wilder RSI(2), seeded from the first two changes of the
  loaded series. `AL = 0` gives 100; both averages 0 gives 50.
- **State machine:** one evaluation per close, chosen by the state at that close.
  - **FLAT → ENTER** iff `C > SMA200` and `RSI2 < 10`.
  - **LONG → EXIT** iff `C > SMA5` or `RSI2 > 70`.
  - All comparisons are strict. Both exit conditions true counts as one exit.
  - The entry session's close is evaluated for exit.
  - An exit at close t allows a new entry evaluation from close t+1.
- **Execution:** every action fills at the next session's raw open. The position is 100% or 0%, with no stops.
- **Owner decisions before data:**
  - The family conflict with V2-STR is acknowledged and the test was allowed.
  - Wilder RSI was chosen.

## 4. Repository inspection (FACT)

- **Engine:** `backtest/v2/engine.py::simulate_targets` (frozen v2 engine), reused unchanged. It handles next-open
  fills, per-side costs, segment-end liquidation, dividends and splits.
- **Benchmarks:** B2 (SPY buy-and-hold) and B1 (equal-weight 25), from `backtest/v2/run.py::run_family`.
- **Data:** `backtest/v2/data.py` loaders. Stage R covers 2016-01-04..2022-12-30 and Stage H covers
  2021-01-04..2026-06-02, 26 symbols each, including SPY.
- **Metrics:** `backtest/v2/metrics.py` (Sharpe with rf = 0; HAC Newey–West lag 5).
- **Costs:** 0 / 5 / 10 bps per side. No spread model exists.
- **Indicators:** no RSI utility existed. A minimal Wilder RSI and SMA were written in `backtest/rsi2.py`.
- **SW-F helpers** (`chain`, `splice`, regimes, drawdown functions, artifact writer) were imported from
  `backtest/swf.py`, not modified.
- **Prior evidence:** the repository had already rejected RSI(2) on the frozen 25 as a rename of V2-STR
  (`docs/strategy-candidate-selection-and-forward-protocol-review-2026-10-17.md:153,162`).
- **Shariah infrastructure:** `config/sharia_eligibility.csv` is header-only. The Akinda client exists, but there is no
  ETF screening. There is no SPUS or HLAL price history.

## 5. Dataset and instrument (FACT)

- **Instrument:** SPY, a research proxy. No stock universe is used, so there is no hindsight ticker selection.
- **Source:** the existing Alpaca SIP daily snapshots through the verifying loaders. No network access and no new data.
- **Method:**
  - P1 = Stage R and P2 = Stage H, run separately and with daily returns chained. This follows the SW-F Addendum A
    method, predeclared.
  - The splice check was re-run and recorded: it fails on 1 cell (CSCO dividend, 2021-01-04). SPY is unaffected.

## 6. Historical period (FACT)

- **Eligible period:** 2016-11-01 → 2026-06-02, 2,408 sessions (P1 1,552; P2 856).
- **Warm-up:** P1 2016-01-04..2016-10-31 (210 sessions); P2 2021-01-04..2022-12-30 (503 sessions).
- **First possible decision:** the 2016-10-31 close.
- P2 starts flat. Neither segment held a position at its end, so no trade was closed by liquidation.

## 7. Execution model (FACT)

- Decisions are taken at the close and filled at the next raw open by the engine.
- Target `{SPY: 100%}` on ENTER (cash-capped by λ) and `{}` on EXIT.
- Cash earns 0%. Dividend cash is invested at the next entry. No margin, leverage, short sale or derivatives.

## 8. Transaction costs (FACT)

| | 0 bps | 5 bps | 10 bps |
|---|---|---|---|
| CAGR | 3.31% | 2.44% | 1.57% |
| Sharpe | 0.566 | 0.426 | 0.287 |
| Mean net trade return | +0.40% | +0.30% | +0.20% |
| Total costs | $0 | $8,671 | $16,629 |

**OBSERVATION:**
- With 162 fills and annual turnover of 8.5×, costs remove about a quarter of the per-trade edge at 5 bps and half
  of it at 10 bps.
- Costs are material, but they are **not** what decides the outcome: even at 0 bps the Sharpe (0.566) is below B2's
  (0.931).

## 9. Look-ahead tests (FACT; `run_summary.json` → `segments.*.pit_checks`; all passed)

- **Truncation invariance:** in both segments, at every one of the 2,408 evaluated closes, the RSI2 value and the
  action are unchanged when the data are truncated at that close.
- **Future-perturbation invariance:** the same holds when every later close is ×1.37 + 3.
- **Execution:** all 162 fills are at the open of the session immediately after an action close, at that raw open.
- **Determinism:** two in-process runs per cost give identical fills, equity and decisions.

**Synthetic tests** (`tests/test_rsi2.py`, 14 tests):
- hand-computed Wilder RSI, its edge cases and missing closes;
- SMA5 and SMA200, including warm-up;
- the entry and exit conditions with strict equality;
- unavailable indicators;
- one evaluation per close by state, an exit followed by entry eligibility at the next close, and the entry-session
  exit;
- warm-up gives no entry;
- next-open fills, alternating sides, and exposure of 0 or about 1;
- a one-session round trip;
- future-mutation invariance;
- determinism, B2 alignment and chain compatibility;
- trade statistics and the gate decision table.

## 10. Performance metrics (FACT, 5 bps)

| | RSI(2) | B2 (SPY B&H) | B1 (25 EW) |
|---|---|---|---|
| Total return | **+25.9%** | +296.7% | +1,254% |
| CAGR | **2.44%** | 15.51% | 31.35% |
| Annualised volatility | **6.09%** | 17.08% | 26.57% |
| Sharpe | **0.426** | 0.930 | 1.160 |
| Sortino | 0.602 | 1.308 | 1.660 |
| Max drawdown | **15.65%** (2017-11-16 → 2020-02-28) | 32.28% | 46.74% |
| Calmar | 0.156 | 0.481 | 0.671 |
| Longest underwater spell | **877 sessions** (2017-11-16 → 2021-05-14) | 488 | 560 |
| Time in market | **11.25%** | 100% (exposure 0.97) | 100% |
| Fills / annual turnover | 162 / 8.47 | 2 / 0.10 | 50 / 0.10 |

**Trading behaviour (FACT, 5 bps):**
- 81 entries, 81 exits and 81 closed trades.
- Holding period: mean 3.35 sessions, median 3.
- Win rate 70.4%. Average win +1.04%, average loss −1.47%. Mean trade +0.30%, median +0.66%.
- Profit factor (on trade returns) 1.68. Longest losing streak: 2.

## 11. Benchmark comparison (FACT, 5 bps)

| vs B2 | RSI(2) − B2 |
|---|---|
| CAGR | −13.07 pp |
| Total return | −270.8 pp |
| Volatility | −11.0 pp |
| Sharpe | −0.504 |
| Max drawdown | −16.6 pp (0.48× B2) |
| Longest underwater | +389 sessions |

**OBSERVATION:** the drawdown and volatility reductions are what you would expect from being in cash 89% of the
time. Per unit of risk, the strategy earned less than half of buy-and-hold: Sharpe 0.43 vs. 0.93. B1, the secondary
benchmark, is better still, but it is a hindsight basket.

## 12. Calendar-year results (FACT, 5 bps; return / max DD)

| Year | RSI(2) | B2 | Trades (by entry year): n, compounded, win rate |
|---|---|---|---|
| 2016 (from 11-01) | +0.9% / 1.0% | +5.5% / 2.1% | 1, +0.9%, 100% |
| 2017 | +3.6% / 0.7% | +21.5% / 2.6% | 8, +3.6%, 88% |
| 2018 | **−9.5%** / 12.0% | −4.8% / 18.8% | 8, −9.5%, 50% |
| 2019 | +1.4% / 5.2% | +29.8% / 6.4% | 8, +1.4%, 50% |
| 2020 | +4.6% / 8.6% | +17.2% / 32.3% | 7, +4.6%, 86% |
| 2021 | +10.3% / 4.1% | +26.9% / 4.9% | 11, +10.3%, 73% |
| 2022 | −3.1% / 5.9% | −17.2% / 23.1% | 2, −3.1%, 50% |
| 2023 | +0.0% / 5.4% | +25.3% / 9.9% | 10, +0.0%, 50% |
| 2024 | +10.3% / 2.0% | +24.5% / 8.3% | 13, +10.4%, 77% |
| 2025 | +5.8% / 2.9% | +17.2% / 18.3% | 8, +5.8%, 88% |
| 2026 (to 06-02) | +0.6% / 3.3% | +11.3% / 8.6% | 5, +0.6%, 80% |

**FACT:**
- RSI(2) beat B2 in 1 of 11 years (2022). It lost in the other 10, including **2018, when it did worse than SPY**
  (−9.5% vs. −4.8%).
- It had two loss years: 2018 and 2022.

## 13. Regime analysis (FACT, predeclared rules, 5 bps)

**Quarterly regimes by SPY TR** (bull > +5%, bear < −5%, sideways otherwise):

| Regime | Quarters | RSI(2) compounded | B2 compounded | Quarters RSI(2) ≥ B2 |
|---|---|---|---|---|
| Bull | 21 | +33.5% | +537% | **0** |
| Sideways | 15 | +1.4% | +3.8% | 8 |
| Bear | 3 | −7.0% | −40.0% | 3 |

**SPY drawdown episodes of 10% or more:**

| Episode | Type | SPY | RSI(2) peak→trough | B2 | RSI(2) trades entered in the episode (n, compounded) |
|---|---|---|---|---|---|
| 2018-01-26 → 02-08 | correction | −10.1% | −5.8% | −9.8% | 5, −7.2% |
| 2018-09-20 → 12-24 | correction | −19.3% | −3.3% | −18.8% | 2, −2.6% |
| 2020-02-19 → 03-23 | bear | −33.8% | −4.3% | −32.3% | 1, −4.3% |
| 2022-01-03 → 10-12 | bear | −24.5% | −3.1% | −23.1% | 12, −3.1% |
| 2025-02-19 → 04-08 | correction | −18.8% | −1.1% | −18.3% | 2, +0.3% |

**FACT:**
- The SMA200 filter blocked 64 flat closes with `RSI2 < 10` (price at or below SMA200).
- Only 2 entries were signalled in 2022.

**OBSERVATION:**
- In selloffs, the filter kept the strategy mostly out of the market. The trades that did trigger near the start of
  selloffs were net losers: 2018-02, 2018-10 and 2020-02-24, which was the worst trade at −4.3%.
- The losses come from the "buy the dip" entries that occur early in a decline, while price is still above SMA200.

## 14. Trade and holding-period analysis (FACT, 5 bps)

- **Holding distribution:** 1 session: 13; 2: 20; 3: 22; 4–5: 13; 6–10: 13; more than 10: 0.
- **Best 10 trades** (+1.5% … +4.2%): entries 2020-10-29, 2024-11-01, 2020-09-21, 2021-05-13, 2024-08-06, 2021-08-19,
  2021-07-19, 2019-10-03, 2023-05-25, 2021-01-28.
- **Worst 10 trades** (−1.7% … −4.3%): entries 2020-02-24, 2022-01-19, 2018-02-05, 2018-10-05, 2018-03-20, 2018-06-20,
  2023-09-21, 2026-03-04, 2019-08-01, 2023-10-20. They are long holds, 6–10 sessions.
- **Signal clustering:**
  - entries per signal year: 2 to 14;
  - gaps between entries in sessions: median 21, interquartile range 10–36, minimum 3, maximum 138;
  - 20 of 79 within-segment gaps are 10 sessions or less.
- **Ex-dividend artefact:** 4 of 81 entries were signalled on SPY ex-dividend closes, where the raw close falls by the
  dividend. This is minor and is disclosed.
- **Trade-count sufficiency:** 81 closed trades, at least the predeclared 30, so N is met. The per-trade standard
  deviation is 1.49%, which gives a standard error of the mean of about 0.17% against a mean of +0.30%. This is
  descriptive only.

**OBSERVATION:** the losers are larger than the winners (−1.47% vs. +1.04%), and winners are frequent (70%). This is
the classic mean-reversion profile, and the expectancy is small: +0.30% per trade.

## 15. Drawdown analysis (FACT, 5 bps)

- **Max drawdown:** 15.65% (2017-11-16 → 2020-02-28), compared with B2's 32.28% (2020-02-19 → 2020-03-23).
- **Longest underwater spell:** RSI(2) **877 sessions**, about 3.5 years (2017-11-16 → 2021-05-14). B2's was 488.
- The largest losing stretch built slowly through 2018 (−9.5% for the year) and ended with the 2020-02-24 trade.

## 16. Concentration analysis (FACT)

**Compounded trade return excluding the best k trades:**

| Excluding | 0 bps | 5 bps | 10 bps |
|---|---|---|---|
| none | +36.5% | +25.9% | +16.1% |
| best 1 | +30.9% | +20.9% | +11.6% |
| best 3 | +24.1% | +14.8% | +6.2% |
| best 5 | +19.2% | **+10.4%** (G4 passes) | +2.4% |
| best 10 | +8.6% | +1.1% | **−5.8%** |

**OBSERVATION:**
- The profit does not hinge on 1–5 trades at 5 bps.
- At 10 bps, the best 10 of 81 trades (12%) carry the whole result.

## 17. Statistical diagnostics (FACT)

- **Daily return difference RSI(2) − B2:** −13.3% a year at 5 bps. HAC t = −2.76, p = 0.006. At 0 bps t = −2.58; at
  10 bps t = −2.94.
- **Interpretation (OBSERVATION):** this is a significant shortfall in *return* against an always-invested benchmark,
  and it is mostly mechanical (89% of the time in cash). It says nothing in favour of a timing edge. No test of
  risk-adjusted difference (for example a Sharpe-difference test) exists in the repository, and none was built.

## 18. Shariah assessment (not a fatwa)

| Item | Assessment |
|---|---|
| Strategy mechanics | Long-only, cash when flat, no margin, leverage, short sale or derivatives. Full ownership while long. **Meets** the project's intended constraints |
| Riba (mechanics) | No borrowing. Idle cash earns 0% in the simulation. A real broker sweep could pay interest, so the account must not use an interest-bearing sweep (broker item, D15) |
| Gharar / maysir (mechanics) | Ordinary spot purchases of an existing security with immediate price discovery. No contingent or derivative contracts. Very short holds (median 3 sessions) with high turnover. Whether this frequency raises a speculation concern is an **adviser question**, not decided here |
| Settlement | Holds of 1–3 sessions in a cash account interact with T+1 settlement and good-faith rules. NOT VERIFIED (broker) |
| Instrument (SPY) | **UNCERTAIN — requires screening/methodology verification.** SPY holds conventional banks and other non-compliant issuers. The project's screening covers stocks (D13); ETF instrument eligibility is unsettled |
| Halal implementation | SPUS / HLAL price history does not exist in the repository and was not fabricated |
| Dividends | Positions spanning ex-dates need the D10 purification ruling (adviser) |

The strategy is **not** labelled halal.

## 19. Acceptance criteria checklist

| # | Criterion | Status |
|---|---|---|
| 1 | Existing engine inspected and reused where appropriate | PASS |
| 2 | Strategy rules exactly match the predeclared RSI(2) specification | PASS |
| 3 | No parameter optimization performed | PASS (one configuration) |
| 4 | No post-result rule changes | PASS (the predeclaration hash precedes the run; there was no addendum) |
| 5 | No hindsight universe selection | PASS (SPY only) |
| 6 | No look-ahead | PASS (§9) |
| 7 | Entry is next-session OPEN | PASS |
| 8 | Exit is next-session OPEN | PASS |
| 9 | Position strictly 100% long or 0% cash | PASS |
| 10 | Costs explicitly modelled per repository convention | PASS (0 / 5 / 10 bps) |
| 11 | Benchmark comparison complete | PASS (B2 primary, B1 secondary) |
| 12 | Calendar-year results reported | PASS |
| 13 | Drawdown diagnostics reported | PASS |
| 14 | Trade-count and holding-period diagnostics reported | PASS |
| 15 | Deterministic tests pass | PASS: `test_rsi2.py`, `test_swf.py`, `test_day29_stability.py`, `test_day30_attribution.py` and `test_v2mom_concentration_audit.py` give 94 passed. The full suite was not run, because legacy tests download live intraday data |
| 16 | V2-MOM files unchanged | PASS (`git diff HEAD` is empty) |
| 17 | SW-F files unchanged | PASS (same check) |
| 18 | Shariah mechanics and instrument screening separated | PASS (§18) |
| 19 | Limitations reported | PASS (§20) |
| 20 | Final decision is exactly one label | PASS |

## 20. Limitations

- **Family overlap:** same economic mechanism as V2-STR, which is STOPPED. The result is not independent of that
  finding.
- **Known data:** SPY 2016–2026 was used for SW-F and is the B2 of the V2 studies. The test is not blind.
- **Short sample:** about 9.6 years with 81 trades. There is no 2008 crisis or 2000–2002 bear market.
- **Execution realism:** fills at the raw daily open, not the auction print. No spread model; at 8.5× turnover a
  real spread would matter more than for SW-F. Intraday dynamics on entry days are not modelled.
- **Raw-close signal:** 4 entries fall on ex-dividend closes.
- **Fallback chaining:** P1 and P2 run separately, so each starts flat. Neither ended with an open position.
- **Benchmark mismatch:** a mostly-cash strategy against an always-invested benchmark. Sharpe is the fair comparison
  and was the predeclared primary test.

## 21. Final decision: **FAIL**

**FACT (predeclared gate, 5 bps, full period vs. B2):**

| Item | Result |
|---|---|
| N = 81 ≥ 30 | met |
| G1: Sharpe 0.426 ≥ 0.930 | **false** |
| G2: MaxDD 15.65% ≤ 0.75 × 32.28% | true |
| G3: G1 at 10 bps (0.287 vs. 0.929) and mean trade at 10 bps > 0 (+0.20%) | false (G1 fails) |
| G4: excluding the best 5 trades, +10.4% > 0 | true |
| G5: G1 in P1 (0.204 vs. 0.687) and in P2 (0.951 vs. 1.486) | false in both |

The FAIL condition "N met and G1 false" applies.

**OBSERVATION:** the result is consistent across costs, segments and years. Risk-adjusted performance is roughly half
of buy-and-hold, and the drawdown benefit comes almost entirely from being out of the market.

## 22. Recommended next step (RECOMMENDATION; exactly one)

**Stop testing short-horizon reversal rules on SPY or the frozen 25.**

Record RSI(2) as a FAIL in the same family as V2-STR. Commit `artifacts/rsi2/`, `backtest/rsi2.py`,
`tests/test_rsi2.py` and this report unchanged, so that no variant from the backlog is run on this data.

## 23. Backlog (intentionally NOT tested)

- Other RSI periods (3, 5, 7, 14), entry thresholds (5, 15, 20) and exit thresholds (60, 80).
- Other filter SMAs (50, 100, 150, 250) and exit SMAs (10, 20, 21).
- Cutler RSI; a total-return-basis signal.
- ATR, percentage or trailing stops; take-profit.
- Volume, volatility, ADX, market-regime or earnings filters; AI filters.
- Ticker ranking or rotation; dynamic sizing.
- Other instruments; a Shariah-screened ETF run once real history exists.

**HYPOTHESIS, untested and not to be acted on without new data:** a cost-aware variant or a multi-instrument
version could change the trade-level expectancy. Under the family rule, any such work would be a new predeclared
study on data not used here.
