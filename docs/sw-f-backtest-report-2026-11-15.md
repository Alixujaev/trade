# SW-F: broad-index time-series trend timing — historical backtest report

| Field | Value |
|---|---|
| Date | 2026-11-15 |
| Decision | **FAIL** (predeclared gate, §11) |
| Predeclaration | `artifacts/swf/predeclaration.md` (SHA-256 `37ae7a70…6cef`, recorded in `run_summary.json`), including Addendum A, written before any SW-F result |
| Code | `backtest/swf.py` (new). `tests/test_swf.py` (new, 16 synthetic tests) |
| Artifacts | `artifacts/swf/run/` (`run_summary.json`, `diagnostics.json`, `full/`, `P1/`, `P2/`) |
| Label | SPY is a **research proxy**, not a Shariah-screened instrument. Historical backtest on data the authors have seen. Not forward evidence |

## 1. What was inspected

- **Engine:** `backtest/v2/engine.py::simulate_targets`, the frozen protocol-v2 simulator. It decides at a close, fills at the next raw open, applies per-side costs, the segment-end liquidation cost, dividends credited as cash, and splits. It is reused unchanged.
- **Benchmarks:** `backtest/v2/run.py::run_family`.
  - **B2** = SPY buy-and-hold.
  - **B1** = equal-weight 25-name buy-and-hold.
  - Both are reused unchanged.
- **Data:** `backtest/v2/data.py::load_stage_r` / `load_stage_h`, the verifying loaders.
  - Stage R `stage_r_20261007T093410Z` covers 2016-01-04..2022-12-30.
  - Stage H `stage_h_20261008T100604Z` covers 2021-01-04..2026-06-02.
  - Each holds 26 symbols, including SPY. There is no other ETF or index history in the repository.
- **Metrics:** `backtest/v2/metrics.py::compute` (Sharpe with rf = 0, 252-day annualisation, HAC lag 5) and the `run.py` artifact formats (`equity.csv`, `fills.csv`, `decisions/executions/episodes/metrics.json`).
- **Costs:** the project convention of 0 / 5 / 10 bps per side (`run.py::COSTS`). There is no spread or slippage model.
- **Tests:** the DAY-29/30 and audit test modules. The full suite is not run (§10).
- **Not modified:** nothing in `backtest/v2/`, and no V2-MOM code or artifact. `git status` shows no changes there.

## 2. Exact SW-F implementation

- **Signal:** at the last XNYS session of each month (`signals.month_end_flags`), the signal is **LONG** iff `C_t > SMA_t`, where `SMA_t = fsum(C_{t−199..t}) / 200` on SPY **raw** closes.
  - Equality → CASH.
  - Fewer than 200 closes, or a missing close in the window → CASH.
- **Execution:** only when the month-end signal differs from the position held. The trade is a 100% buy (cash-capped by the engine's λ rule) or a full sale at the **next session's raw open**.
- **Constraints:** no leverage, short, partial sizing or other indicators. Cash earns 0%. Dividends received while long are kept as cash until the next entry, the same convention B2 uses.
- **Fixed parameters:** SMA 200, monthly signal, next-open execution. Nothing else was run.

## 3. Dataset

| | |
|---|---|
| Instrument | SPY (research proxy) |
| Source | Existing Alpaca SIP daily snapshots (Stage R, Stage H) through the verifying loaders. No network access and no new data |
| Warm-up | P1: 2016-01-04..2016-10-31 (210 sessions). P2: 2021-01-04..2022-12-30 (Stage H's own history, 503 sessions) |
| Eligible period | **2016-11-01 → 2026-06-02, 2,408 sessions** (P1: 1,552, P2: 856) |
| Splice | **Failed its predeclared precondition** on 1 of 26 × 503 overlap cells: CSCO dividend on 2021-01-04 (Stage R 0.36, Stage H 0.0). `load_stage_h` drops events on its snapshot's first session. SPY is unaffected. The predeclared fallback was applied: separate P1 (Stage R) and P2 (Stage H) runs, chained for the full period (Addendum A, written before any result) |

**Effect of the fallback:**
- Each segment ends with a liquidation cost, and P2 starts flat.
- The 2022-12-30 signal was CASH, so a continuous run would also have sold on 2023-01-03. The only difference is the liquidation price and cost at the boundary (2022-12-30 close vs. 2023-01-03 open).

**Limitations:**
- Only about 9.6 years of data. There is no 2008 crisis and no 2000–2002 bear market.
- SPY's path over this period is well known to the authors, and B2's results were already published in the V2 artifacts.
- There is no Shariah-screened ETF history in the repository.

## 4. Results (5 bps per side, primary)

| | SW-F | B2 (SPY B&H) | B1 (25 stocks EW) |
|---|---|---|---|
| Total return | **+152.4%** | +296.7% | +1,254% |
| CAGR | **10.17%** | 15.51% | 31.35% |
| Annualised volatility | **12.05%** | 17.08% | 26.57% |
| Sharpe (rf = 0) | **0.865** | 0.930 | 1.160 |
| Sortino | 1.177 | 1.308 | 1.660 |
| Max drawdown | **26.07%** (2022-01-03 → 2023-03-13) | 32.28% (2020-02-19 → 2020-03-23) | 46.74% |
| Calmar | 0.390 | 0.481 | 0.671 |
| Longest underwater spell | **630 sessions** (2022-01-03 → 2024-07-09) | 488 (2022-01-03 → 2023-12-12) | 560 |
| Time in market | **81.8%** of sessions (mean exposure 0.81) | 100% (mean exposure 0.97: idle dividend cash) | 100% (0.98) |
| Fills / annual turnover | 18 / 0.94 | 2 / 0.10 | 50 / 0.10 |
| Total costs | $1,714 | $430 | $1,029 |
| Best / worst year | 2021 +28.1% / **2022 −21.8%** | 2019 +29.8% / 2022 −17.2% | — / 2022 −42.3% |

**Where the difference against B2 comes from:**
- **Lower volatility:** −5.0 pp.
- **Lower max drawdown:** 0.81 × B2's.
- **Lower return:** CAGR −5.3 pp.

The return given up is larger than the risk saved: Sharpe and Calmar are both below B2's.

**Daily SW-F − B2 difference:** −5.5% a year, HAC t = −1.50, p = 0.13. This is a diagnostic only; it is not significant in either direction.

**Costs:** 0 bps CAGR 10.29%, 10 bps 10.06%. Cost drag is 0.11 pp at 5 bps. Costs are not what drives the result.

## 5. Year-by-year results (5 bps)

| Year | SW-F | B2 | B1 | SW-F max DD | B2 max DD |
|---|---|---|---|---|---|
| 2016 (from 11-01) | +5.5% | +5.5% | +6.4% | 2.1% | 2.1% |
| 2017 | +21.5% | +21.5% | +38.0% | 2.6% | 2.6% |
| 2018 | **+2.5%** | −4.8% | +2.9% | 9.8% | 18.8% |
| 2019 | +7.8% | +29.8% | +45.9% | 10.4% | 6.4% |
| 2020 | +15.5% | +17.2% | +74.2% | 12.7% | 32.3% |
| 2021 | +28.1% | +26.9% | +43.4% | 5.0% | 4.9% |
| 2022 | **−21.8%** | −17.2% | −42.3% | 23.4% | 23.1% |
| 2023 | +9.4% | +25.3% | +63.4% | 9.9% | 9.9% |
| 2024 | +24.7% | +24.5% | +39.5% | 8.3% | 8.3% |
| 2025 | +11.6% | +17.2% | +30.8% | 9.9% | 18.3% |
| 2026 (to 06-02) | +1.1% | +11.3% | +43.0% | 8.8% | 8.6% |

**SW-F beat B2 in 3 of 11 years (2018, 2021, 2024) and lost in 6.**
- In **2022, the main bear year, SW-F did worse than buy-and-hold** (−21.8% vs. −17.2%).
- The cause was whipsaw: an exit in March, a re-entry in April that was sold in May, and a re-entry in December that was sold in early 2023.

## 6. Regime results (5 bps, predeclared rules)

**Quarterly classification by SPY TR** (bull > +5%, bear < −5%, sideways otherwise; 39 quarters):

| Regime | Quarters | SW-F compounded | B2 compounded | Quarters SW-F ≥ B2 |
|---|---|---|---|---|
| Bull | 21 | +232% | +537% | 14 |
| Sideways | 15 | **−3.6%** | +3.8% | 10 |
| Bear | 3 | **−21.2%** | −40.0% | 3 |

**SPY drawdown episodes of 10% or more** (peak → trough):

| Episode | Type | SPY TR | SW-F | B2 |
|---|---|---|---|---|
| 2018-01-26 → 2018-02-08 | correction | −10.1% | −9.8% | −9.8% |
| 2018-09-20 → 2018-12-24 | correction | −19.3% | **−6.9%** | −18.8% |
| 2020-02-19 → 2020-03-23 | bear | −33.8% | **−11.8%** | −32.3% |
| 2022-01-03 → 2022-10-12 | bear | −24.5% | **−17.2%** | −23.1% |
| 2025-02-19 → 2025-04-08 | correction | −18.8% | **−8.7%** | −18.3% |

**Reading:**
- The rule did cut losses inside every decline of 10% or more except the fast one in January–February 2018.
- But it gave back more than that in the rebounds it missed. In quarters where SW-F was in cash and the market recovered, it earned +1.1% vs. +12.9% (2019-Q1) and +2.2% vs. +19.3% (2020-Q2).
- It also lost in whipsaws: 2022-Q4 was −6.1% vs. +6.9%.

## 7. Cost and slippage assumptions

- Costs are 5 bps per side (primary) and 10 bps (stress), charged on every fill and on the segment-end liquidation.
- There is no spread model. Fills use the raw daily open, which is not guaranteed to be the opening-auction print.
- Cash earns 0%. Dividend cash is not reinvested by B2, and is reinvested by SW-F only at the next entry.
- With 18 fills in 9.6 years, cost sensitivity is low: CAGR ranges from 10.29% to 10.06% between 0 and 10 bps.

## 8. Look-ahead validation

**Real data, both segments, all passed** (`run_summary.json` → `segments.*.pit_checks`):
- **Truncation invariance:** for each of the 116 month-end signals, recomputing on data truncated at that close gives the same signal.
- **Future-perturbation invariance:** every later close ×1.37 → same signal.
- **Execution:** all 18 fills are at the open of the session immediately after a month-end switch close, at that raw open.
- **Determinism:** two in-process runs per cost give identical fills, equity and decisions.

**Synthetic tests** (`tests/test_swf.py`): SMA and signal on known closes; equality, +1 tick and −1 tick; fewer than 200 closes or a missing close; switch-only trading; the month-end schedule including a year boundary (2016-12-30, because the 31st was a Saturday); no position change within a month; next-open fills; future-change invariance; determinism and B2 compatibility; no leverage; splice identity and mismatch; chained returns; episode and regime rules; censored holding spells; gate edge cases.

## 9. Shariah considerations

| Item | Status |
|---|---|
| Strategy mechanics | Long-only, cash when out, no margin, no leverage, no short sale, and full ownership of the shares while long. This **meets** the project's intended constraints. Cash earns no interest in the simulation |
| Instrument compliance | **SPY: UNCERTAIN — requires screening/methodology verification.** SPY holds conventional banks and other names that standard screens exclude. ETF instrument eligibility is not settled in the project (D13 covers stocks) |
| Halal implementation instrument | SPUS / HLAL histories are **not in the repository**; their inception (≈2019) would allow at most ≈6 years, with SMA warm-up. Not fabricated; not run |
| Dividends and purification | Dividends while long would need the purification ruling (D10, adviser) |

**The strategy is not labelled halal.**

## 10. Acceptance criteria

| Criterion | Status |
|---|---|
| Existing repository / backtest framework inspected | PASS |
| Existing benchmark convention inspected | PASS (B1 and B2 reused unchanged; B2 is the primary comparator, B1 is reported) |
| Existing data convention inspected | PASS |
| SW-F implemented exactly as specified | PASS |
| SMA = 200 | PASS |
| Monthly signal only | PASS |
| Signal at month-end close | PASS |
| Execution at next session open | PASS (verified on every fill) |
| No look-ahead bias | PASS (§8) |
| No parameter optimization | PASS (one configuration run) |
| No additional indicators | PASS |
| No dynamic position sizing | PASS |
| Long / cash only | PASS |
| Existing V2-MOM code / results untouched | PASS |
| Historical period fixed before interpreting results | PASS (predeclaration and Addendum A precede results) |
| Full eligible period reported | PASS (chained P1 + P2 per the predeclared fallback) |
| Year-by-year performance reported | PASS |
| Drawdown reported | PASS |
| Benchmark comparison reported | PASS |
| Signal / holding statistics reported | PASS |
| Costs / slippage assumptions documented | PASS |
| Shariah instrument limitation documented | PASS |
| Relevant tests pass | PASS: `test_swf.py`, `test_day29_stability.py`, `test_day30_attribution.py` and `test_v2mom_concentration_audit.py` give 80 passed. The full suite was not run because legacy tests download live intraday data |
| Negative results reported without modification | PASS |

**Signal statistics:**
- 116 month-ends evaluated; 95 were LONG.
- 10 entries and 8 exits, for 18 switches. One entry comes from P2 starting flat.
- Holding spells: mean 197 sessions, median 178.5. Two spells are censored at segment ends.

## 11. Decision

**FAIL**, against the predeclared gate at 5 bps, full period vs. B2:

| Condition | Required | Observed | Result |
|---|---|---|---|
| B-a | MaxDD ≤ 0.75 × B2 = 24.21% | 26.07% (0.81 ×) | not met |
| B-b | Sharpe ≥ B2's 0.930 | 0.865 | not met |
| B-c | P1 and P2 each meet B-a or B-b | P1: MaxDD 23.4% vs. 32.3% and Sharpe 0.721 vs. 0.687 (both met). P2: MaxDD 9.9% vs. 18.3% | met |
| 10 bps | B-a and B-b | not met | — |

Neither B-a nor B-b holds on the full period, which is the predeclared FAIL condition.

**What this does not say:**
- SW-F did reduce volatility and drawdown depth, and it met B-c inside each sub-period.
- But the reduction was smaller than the predeclared 25%, and it cost more return than it saved in risk. Sharpe, Calmar and the longest underwater spell are all worse than B2's.

## 12. Limitations

- **Sample:** about 9.6 years, with 2 bear episodes and 3 corrections. Every comparison rests on a handful of episodes. The HAC diagnostic is not significant.
- **Data:** a single, well-known period. B2's figures were already published in V2 artifacts. Not blind.
- **Splice fallback:** it adds one boundary liquidation and re-entry cost. This is small, but it is a deviation from a single continuous run.
- **Proxy instrument:** SPY is not the instrument the project could hold. No Shariah-screened ETF history exists in the repository.
- **Execution realism:** raw daily open, not the auction print. No spread model. Cash earns 0%, while a real cash sweep might earn something; a riba-free cash sweep would earn nothing.
- **Benchmark scope:** B1 is a hindsight-selected stock basket, reported only because the convention requires it.
- **Interpretation:** only the 200-day SMA was tested. Per the predeclaration, no other length, frequency or filter was or will be run on this data.

## 13. Single next step

Commit the SW-F predeclaration, code, artifacts and this report unchanged as the closing record of SW-F with status **FAIL**, so that no variant of this rule is re-tested on the same data.
