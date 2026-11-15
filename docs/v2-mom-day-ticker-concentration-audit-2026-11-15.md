# V2-MOM: trading-day stability and ticker concentration audit

| Field | Value |
|---|---|
| Date | 2026-11-15 |
| Branch / HEAD | `feature/day-trading-research` at `ef0cdac` (the working tree has staged, uncommitted changes; see §4) |
| Nature | **Arithmetic consolidation** of saved, pinned DAY-19/DAY-21 run artifacts. No engine run, re-simulation, data acquisition or parameter change. |
| Label | DERIVED FROM PRIOR OBSERVATION — descriptive arithmetic on reused historical data — outcome-dependent rankings — survivor universe — not independent or forward evidence |
| Status of V2-MOM | Unchanged by this document: RESEARCH-PASSED · HOLDOUT-PASSED (historical pseudo-OOS) · `fwd-gate2` PENDING (≥ 2026-12-09) |
| Outputs | `artifacts/v2mom_concentration_audit/{5bps,10bps,run_summary}.json`, produced by `scripts/v2mom_concentration_audit.py` |

All figures are at **5 bps per side (primary)**. 10 bps is a secondary sensitivity and is reported only where it differs. "Research" and "holdout" are always analysed separately and never pooled.

---

## 1. What was checked

**Datasets.** All were verified by SHA-256 against their run-summary pins before use:

| Role | Files |
|---|---|
| V2-MOM, research | `artifacts/day19/v2/V2-MOM-R001/{5bps,10bps}/{equity.csv,metrics.json}` |
| B1, research | `artifacts/day19/v2/V2-B1-research/{5bps,10bps}/{equity.csv,metrics.json}` |
| V2-MOM, holdout | `artifacts/day21/v2/V2-MOM-H001/{5bps,10bps}/{equity.csv,metrics.json}` |
| B1, holdout | `artifacts/day21/v2/V2-B1-holdout/{5bps,10bps}/{equity.csv,metrics.json}` |
| Pin manifests | `artifacts/day19/v2/run_summary.json`, `artifacts/day21/v2/run_summary.json` (each checked against `run_provenance.json`) |
| Cross-check citations | DAY-29 `t0.json`/`t2.json`, DAY-30 `o1.json` (5 and 10 bps), DAY-25B `d1.json`/`d2.json` (each checked against its own run-summary pin) |

**Historical period.**
- Research: 2017-02-01 → 2022-12-30, 1,490 XNYS sessions.
- Holdout: 2023-01-03 → 2026-06-02, 856 sessions.
- No forward (`fwd-gate2`), F003, P001 or sealed data was read.

**Universe.** 25 tickers: the keys of B1's `symbol_pnl_contribution`. V2-MOM never held CRM or MSFT in the holdout.

**Script and tests.**
- `scripts/v2mom_concentration_audit.py` is new. It reuses the DAY-29 parser and pin rules, refuses network sockets, writes atomically and never overwrites.
- `tests/test_v2mom_concentration_audit.py` is new, with 10 synthetic tests.

**Definitions.**
- `a_t = r_MOM,t − r_B1,t`: the daily simple active return. It is unweighted, and the distribution statistics use it.
- `c_t = [(E_MOM,t − E_MOM,t−1) − (E_B1,t − E_B1,t−1)] / E₀`: the additive dollar contribution. Σc_t equals the total-return difference R_MOM − R_B1 exactly, and the day-removal tables use it.
- Removal of the top-k days is **descriptive subtraction**, not a re-simulation.
- Ticker P&L is `metrics.symbol_pnl_contribution`: the net dollar flows per ticker, including dividends, costs and the final liquidation.

## 2. Results

### 2.1 Trading-day stability (5 bps)

| | Research | Holdout |
|---|---|---|
| CAGR V2-MOM / B1 (copied from metrics) | 28.82% / 18.44% (+10.38 pp) | 71.25% / 53.24% (+18.01 pp) |
| Total-return difference R_MOM − R_B1 (= Σc) | +1.7490 | +1.9543 |
| HAC p, active vs B1 (copied) | 0.101 | 0.166 |
| Days with a_t > 0 / < 0 / = 0 | 776 / 714 / 0 (52.1% positive) | 436 / 420 / 0 (50.9% positive) |
| Mean / median a_t | +0.042% / +0.035% | +0.056% / +0.017% |
| Std a_t (sample) | 0.991% | 1.127% |
| Best a_t day | +4.59% (2017-05-10) | +6.66% (2026-04-24) |
| Worst a_t day | −5.27% (2022-11-10) | −4.18% (2026-01-23) |
| Σa_t (simple, not compounded) | +0.6270 | +0.4808 |
| Gross positive / negative Σa_t | +5.734 / −5.107 | +3.638 / −3.157 |
| Gross positive / negative Σc_t | +17.33 / −15.58 | +9.08 / −7.13 |
| Σc_t by year | 2017 +0.06, 2018 −0.06, 2019 +0.26, 2020 +1.29, **2021 −0.71**, 2022 +0.92 | **2023 −0.10**, 2024 +0.19, **2025 −0.24**, **2026 +2.11** |

**Removing the largest positive days** (descriptive subtraction; "% net" is the share of the net total):

| k | Research, c basis: removed (% net) → remaining | Research, a basis: remaining | Holdout, c basis: removed (% net) → remaining | Holdout, a basis: remaining |
|---|---|---|---|---|
| 1 | 0.165 (9%) → **+1.584** | +0.581 | 0.335 (17%) → **+1.619** | +0.414 |
| 3 | 0.465 (27%) → **+1.284** | +0.506 | 0.912 (47%) → **+1.043** | +0.301 |
| 5 | 0.707 (40%) → **+1.042** | +0.443 | 1.349 (69%) → **+0.605** | +0.216 |
| 10 | 1.221 (70%) → **+0.528** | +0.296 | 2.125 (109%) → **−0.171** | +0.022 |

- **Years of the removed days.** The holdout top-5 days (c basis) are all in 2026, and the top 10 are 9 in 2026 plus 1 in 2025. The research top-10 days are spread over 2020 (5), 2021 (3) and 2022 (2).
- **Largest negative days, for symmetry.** Removing the worst 10 days raises the remaining net to +3.13 in research and +3.08 in holdout. The holdout worst-10 days are also 9 in 2026, so 2026 holds both the best and the worst dollar days.
- **Cited DAY-29 T2** (spliced compounding with best-k days removed, active CAGR):
  - research: k=5 **+6.51 pp**, k=10 **+3.51 pp**, k=20 **−1.60 pp**;
  - holdout: k=5 **+5.63 pp**, k=10 **−2.41 pp**, k=20 **−13.69 pp**.
- **10 bps.** Qualitatively unchanged. Holdout c basis: removing the top 10 leaves −0.202. Research c basis: removing the top 10 leaves +0.474.

### 2.2 Ticker concentration (V2-MOM net dollar P&L, 5 bps)

| | Research | Holdout |
|---|---|---|
| V2-MOM total P&L | $346,912 (gross +$385,743 / −$38,832) | $521,683 (gross +$539,224 / −$17,541) |
| B1 total P&L | $172,013 | $326,251 |
| Top 1 | TSLA $136,128: **39.2%** of net | MU $147,246: **28.2%** of net |
| Top 2 | TSLA+NVDA $197,540: **56.9%** | MU+AMD $240,824: **46.2%** |
| Top 5 | TSLA, NVDA, XOM, AAPL, AMD: $295,968, **85.3%** | MU, AMD, INTC, AVGO, NVDA: $428,492, **82.1%** |
| Top-2 share of \|P&L\| (= `metrics.top2_concentration`) | 0.465 | 0.433 |
| HHI of \|P&L\| shares (1/25 = 0.04 if equal) | 0.150 | 0.147 |
| Bottom 5 | WMT −10,676; ORCL −7,309; AVGO −6,154; AMZN −5,154; QCOM −4,725 | QCOM −5,954; ORCL −3,572; TSLA −2,635; JNJ −2,577; AAPL −1,956 |
| Tickers with positive P&L | 18 of 25 | 17 of 25 (CRM and MSFT never held) |

### 2.3 Top-contributor removal

**Accounting leave-out.** These are total-return units (P&L / E₀). They are **not counterfactual**: they show what is left of the realised path, not what V2-MOM would have earned without the tickers.

| Removed | Research: V2-MOM residual | vs full B1 (1.720) | vs B1 minus the same tickers | Holdout: V2-MOM residual | vs full B1 (3.263) | vs B1 minus the same tickers |
|---|---|---|---|---|---|---|
| none | 3.469 | **+1.749** | — | 5.217 | **+1.954** | — |
| top 1 | 2.108 | +0.388 | +0.640 | 3.744 | +0.482 | +1.284 |
| top 2 | 1.494 | **−0.226** | +0.198 | 2.809 | **−0.454** | +0.624 |
| top 5 | 0.509 | **−1.211** | **−0.438** | 0.932 | **−2.331** | **−0.266** |

**Cited DAY-25B re-simulations.** In these, the other symbols replace the removed ones, and the result is measured as active CAGR vs B1. This is a different estimand from the table above.
- D1, drop any single ticker: active vs B1 stays positive in **25/25** cases in both segments. The minimum is +7.08 pp (research) and +6.86 pp (holdout), both when NVDA is dropped.
- D2, drop the top-2: active vs full B1 is **+0.80 pp** (research) and **+0.56 pp** (holdout). Against B1-sub it is +3.21 pp and +10.75 pp.
- A top-5 re-simulation **was not run**. That was out of scope by owner decision.

### 2.4 Reconciliation (all passed; any failure would have aborted the run)

| # | Check | Result |
|---|---|---|
| R1 | Σc_t = (E_MOM,T − E_B1,T)/E₀ in exact rational arithmetic | exact equality, all 4 segment × cost cases |
| R2 | Recomputed r_MOM and r_B1 = DAY-29 T0 rows | bit-identical, every session |
| R3 | Σa_t vs the DAY-30 O1 exact total | \|diff\| ≤ 2.3e-15 |
| R4 | fsum(ticker P&L) vs ending − starting equity, for V2-MOM and B1 | relative error ≤ 1.2e-15 |
| R5 | Top-2 tickers = DAY-25B D2 sets; \|P&L\| top-2 share = `metrics.top2_concentration` | equal |
| R6 | Holdout 5 bps net, top-5 and top-10 values = the 2026-10-17 doc (4 d.p.) | equal (1.9543, 1.3490, 2.1250) |
| — | Sessions: count, unique, ascending, first and last; MOM and B1 lists identical; last equity = `metrics.ending_equity` | passed |
| — | Leave-out and day-removal residual + removed = total, exactly (`Fraction`) | passed |
| — | Two in-process runs and two separate-process runs | byte-identical outputs (`5bps.json` `adbb9a49…`, `10bps.json` `cfaadb88…`) |

## 3. Interpretation

**FACT** (the computed and reconciled values above)
- Removing the top 2 tickers' realised P&L leaves V2-MOM's residual **below the full B1 return** in both segments: −0.23 in research, −0.45 in holdout. Removing the top 5 leaves it below B1 even after the same five tickers are removed from B1: −0.44 and −0.27.
- In the holdout, the 10 largest dollar-contribution days, 9 of them in 2026, sum to 109% of the net excess. Without them the net is −0.17. Even on the unweighted a_t basis, the top 10 days take 95% of Σa_t.
- In research, the net excess stays positive (+0.53) after the top 10 dollar days are removed. Those days are spread over 2020–2022.
- Calendar-year contributions are negative in 2018, 2021, 2023 and 2025. 2026 alone (+2.11) exceeds the holdout total (+1.95).
- The share of positive active days is close to a coin flip: 52.1% in research, 50.9% in holdout. The median daily active return is much smaller than the mean in the holdout (0.017% vs 0.056%).

**OBSERVATION**
- The research excess is less day-concentrated than the holdout excess, but it is more ticker-concentrated: TSLA alone gives 39% and the top 2 give 57%.
- The holdout excess is concentrated in time (April–May 2026) and in semiconductor names: MU, AMD, INTC, AVGO and NVDA are the top 5.
- The accounting leave-out and the DAY-25B re-simulation agree in direction. Without the top-2 names, the excess over B1 is close to zero or negative: +0.80 / +0.56 pp CAGR in the re-simulation, below zero in accounting. The re-simulation shows that other names partly replace the removed ones.
- The concentration pattern holds at 10 bps.

**HYPOTHESIS** (not tested here)
- The historical excess may come mainly from V2-MOM holding a few high-momentum names during a few strong rallies (TSLA/NVDA in 2020–2022, semiconductors in 2026), rather than from a persistent daily selection edge.
- The 25-name survivor universe, chosen with present knowledge, may inflate exactly these winners.

None of this implies future profitability or production readiness.

## 4. Methodological limitations

- **Survivor bias.** The 25-ticker universe was fixed with present knowledge (Q5). Names like TSLA, NVDA and MU are in it partly because they succeeded. Concentration in winners is the expected symptom of this bias, and this audit cannot separate the two.
- **Outcome-dependent selection.** The top days and top tickers are ranked by realised results, so their large shares are partly mechanical. Removing them is a stress description, not a neutral test. The worst days are reported for symmetry.
- **Dollar weighting.** c_t is scaled by E₀, so later sessions with larger equity weigh more. This is why the a-basis tables are reported alongside.
- **Accounting is not counterfactual.** The leave-out subtracts realised flows and does not model reallocating capital to other names. For that, see DAY-25B D1/D2. A top-5 re-simulation does not exist.
- **Not independent evidence.** This audit reuses the same data as DAY-19/21/25B/29/30 and was designed after their results were seen. It adds no inferential evidence. No significance test was run (HAC p = 0.101 / 0.166, not significant).
- **Holdout is not blind** (DAY-21 §8). It is historical pseudo-OOS.
- **Missing data.** None in the inputs: all session counts match XNYS, and the snapshots record `missing_bars: 0` per DAY-30 §2. Daily per-ticker P&L was not used, so this audit does not cross day and ticker. That is DAY-30's attribution.
- **Reconciliation / provenance finding.**
  - In this checkout, 24 of 26 pinned inputs do **not** match their pins as raw bytes. `core.autocrlf=true` stored CRLF copies of the LF files the engine wrote.
  - Each one matches its pin **exactly** after CRLF→LF, and the git index blobs equal the pinned bytes. The script accepts only these two exact forms and records which one matched for each file (`run_summary.json` → `pin_match_form`).
  - DAY-25B files match raw because `.gitattributes` marks them `-text`. The DAY-19/21/29/30 artifacts lack that protection. **Any tool that hashes raw working-tree bytes (for example DAY-29/30 preflights) will fail on this checkout.**
- **Repository state.**
  - Local HEAD (`ef0cdac`) does not contain the DAY-29/30 commits, which exist on `origin/feature/day-trading-research`. Their files are only staged here.
  - The working tree was already dirty before this audit. The `fwd-gate2` capture preflight requires a clean tree, so this must be resolved before 2026-12-09.
  - This audit's new files are uncommitted.
- **Platform.** CPython 3.12.10 and numpy 2.5.2 on Windows x86-64 (recorded in `run_summary.json`).

## 5. Acceptance criteria

| Criterion | Status |
|---|---|
| Existing V2-MOM/B1 source data identified and documented | PASS |
| Exact historical period documented | PASS |
| Trading-day analysis reproducible | PASS (deterministic script; byte-identical reruns) |
| Daily excess-return distribution reported | PASS |
| Largest daily contributors quantified | PASS |
| Ticker-level P&L contribution quantified | PASS |
| Top 1 / 2 / 5 ticker concentration quantified | PASS |
| Leave-out diagnostics calculated where data permits | PASS (accounting leave-out for top 1/2/5; re-simulation cited for drop-1 and top-2 only; a top-5 re-simulation was out of scope) |
| All calculations reconcile to source totals | PASS (R1–R6) |
| No strategy parameters optimized or changed | PASS |
| No look-ahead or new data introduced | PASS |
| Source-data / methodological limitations documented | PASS |
| Existing tests / research checks pass | PASS: `tests/test_v2mom_concentration_audit.py`, `test_day29_stability.py` and `test_day30_attribution.py` give 64 passed. The full suite was deliberately not run, because legacy tests download live intraday data. |

## 6. Decision relevance

**It weakens confidence.**
- In the holdout, the excess over B1 disappears once about 10 days are removed. Those days are almost all in April–May 2026.
- In both segments, the excess over B1 disappears in accounting terms once the top 2 tickers' realised P&L is removed.
- The research segment is more robust to day removal, but depends heavily on TSLA and NVDA.
- The excess is **not broadly distributed**. It is concentrated in a small number of days (holdout) and a small number of tickers (both segments). These findings agree with DAY-25B, DAY-29 and DAY-30, and they are not independent of them.

## 7. Next step

Make no further historical V2-MOM analysis. Evaluate the pre-registered `fwd-gate2` (`V2-MOM-F003`) exactly once, unchanged, no earlier than 2026-12-09 16:15 ET, as the 2026-10-19 evidence summary already prescribes.

Before the capture, two repository-hygiene items need attention:
- bring the tree to a clean, committed state, including these audit files and the staged DAY-29/30 files;
- confirm that the capture preflight's hash checks are unaffected by the `core.autocrlf` finding in §4.
