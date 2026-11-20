# Loss Clustering Diagnostic v1 — report (2026-11-21)

Run `loss-clustering-v1_20261120T212809Z`
(`artifacts/loss_clustering_diagnostic/loss-clustering-v1_20261120T212809Z/`, 11 files). Frozen spec
`docs/loss-clustering-diagnostic-v1-spec-2026-11-21.md` (commit `dd6cc31`, LF SHA-256
`7cebfd10cf20c02556aabf7b0b697ea21b139179b689fe787cdb9fa07e6e6eee`, no amendments). Code commit at run time
`c63f4d2`; the run artifacts are committed in `0c97c33`.

This is an observational diagnostic of the existing V1 breakout-retest baseline trades. It is not a regime
experiment, a filter experiment or a strategy optimization. Every number below is taken from the committed run
artifacts (`config.json`, `comparison.json`, `streaks.json`, `iid_benchmark.json`, `sequence_P{1,2}.csv`,
`rolling_P{1,2}.csv`, `monthly_P{1,2}.csv`), except section 9, which quotes the baseline report. Net R values are
rounded to 4 decimals and shares to 4 decimals unless shown in full.

**Frozen decision: `WEAK_CLUSTERING_EVIDENCE`.**

## 1. Research question

Verbatim from spec §1:

> Are the losses of the existing breakout/retest strategy temporally clustered beyond what would reasonably be
> expected from an iid sequence with the observed loss rate?

Purpose (spec §1): decide whether loss clustering is a strong and reproducible enough weakness to justify
designing ONE future strategy hypothesis. This experiment does not design or test that hypothesis.

## 2. Frozen decision rule

Verbatim from spec §2.

Primary statistics, computed per period (P1, P2) on the trade sequence defined in §4:

| ID | Statistic |
|---|---|
| S1 | longest losing streak |
| S2 | number of losing streaks with length ≥ 5 |
| S3 | maximum number of losses in any rolling 20-trade window |

For each period and each of S1–S3, p is the upper-tail share of the iid benchmark (§5):
`p = #{simulations with statistic ≥ observed} / N_SIM`. A p of 0 is reported exactly as `<1/20,000`
(canonical format, used identically in the spec, implementation, tests and report).

The decision is exactly one of four labels, evaluated in this order:

1. **`INVALID_METHODOLOGY_OR_DATA`** — if any one of these fails:
   - provenance / source-artifact verification;
   - reconciliation with the baseline canonical values;
   - determinism / reproducibility;
   - no-lookahead or any other integrity check predeclared in §7.
2. **`CLUSTERING_EVIDENCE_SUPPORTED`** — in P1 AND in P2, at least 2 of S1–S3 have p ≤ 0.05.
   The 2-of-3 condition must hold inside each period separately. "At least 4 of the 6 tests" is NOT sufficient.
3. **`WEAK_CLUSTERING_EVIDENCE`** — SUPPORTED is not met, but in at least one of P1 or P2 at least one of S1–S3
   has p ≤ 0.05.
4. **`NO_MEANINGFUL_CLUSTERING_EVIDENCE`** — in both P1 and P2, none of S1–S3 has p ≤ 0.05.

No other labels exist. Labels, statistics, threshold and evaluation order do not change after results are seen.

**Methodological note (frozen).**
- p ≤ 0.05 is used here as a predeclared tail threshold under the iid null. It is not a universal statistical
  definition of "materially stronger".
- The report therefore shows two things separately:
  - p ≤ 0.05 → "statistically unusual under the iid null";
  - observed statistic vs iid median and iid 95% interval → effect magnitude and context.
- The report must NOT state that the multiple-comparison problem is covered or controlled. It only records, as a
  limitation, that there are 3 primary statistics × 2 periods.

## 3. Data and methodology

### 3.1 Source data

Source run: `artifacts/breakout_retest_baseline/baseline-v1_20261119T203338Z/` (baseline spec
`docs/breakout-retest-baseline-spec-2026-11-19.md`, run commit `43ab655`). Only NET trade files are used.

| File | LF SHA-256 (pinned in spec §3, verified in I1) |
|---|---|
| `P1/NET/trades.csv` | `c9b9001313ec759f6887f76ef8be78e92ef543f0762b1ed1560d613ebec950c2` |
| `P1/NET/metrics.json` | `c2f837255aff4990d3cae41ed8f03ab63a203e3e2d6e36549d948fd60f6abe61` |
| `P2/NET/trades.csv` | `3f53b87397b89b603e20abb4e0c08b1b99278708f27af9f269219f5fa1fd8b04` |
| `P2/NET/metrics.json` | `dcd74aeabf6075d1d7332f681c9062f2587a2b0b94432727a5c55cb74b35223e` |
| `config.json` | `5919e81987182c7f540f6561341e1645d88550100d2842335780fd5555a65bc9` |

- Inherited unchanged from the baseline: P1 entries 2016-01-04 … 2022-12-30, P2 entries 2023-01-03 … 2026-06-02;
  the 25-ticker `FROZEN_DAY_UNIVERSE`; NET costs (5 bps commission + 5 bps slippage per side) already inside
  `net_r`; all strategy parameters.
- The strategy was not re-run. No market data was read, no network was used, and baseline artifacts were read-only.
- Tickers with trades: 25 in P1 and 25 in P2 (`streaks.json`).
- Environment recorded in `config.json`: Python 3.13.15, numpy 2.5.2, pandas 3.0.5.

### 3.2 Loss definition and order

- Loss: `net_r < 0`; win: `net_r > 0`. A trade with `net_r == 0` is neither and breaks a streak. Its count is 0
  in both periods.
- Order: one sequence per period, in source row order, which is exit order `(exit_ts, entry_ts, symbol)`. P1 and P2
  are never mixed in a primary statistic. The combined view (P1 followed by P2) is descriptive only.
- Rolling window: 20 consecutive trades, n − 19 windows per period (195 in P1, 123 in P2).
- Calendar month: year-month of `exit_ts` in America/New_York.

### 3.3 IID benchmark, N_SIM and seeds

- `N_SIM = 20000` per period.
- Streak benchmark: Bernoulli(p̂) sequences of length n, with n and p̂ fixed at the observed values
  (P1: n = 214, p̂ = 0.5327; P2: n = 142, p̂ = 0.4859).
- Net R benchmark (descriptive only): length-n draws with replacement from the period's observed `net_r`.
- Generator `numpy.random.default_rng(seed_int)`, `seed_int = int.from_bytes(sha256(seed_str).digest()[:8], "big")`.
  Seed strings: `loss-clustering-v1:P1:bernoulli`, `loss-clustering-v1:P1:netr`, `loss-clustering-v1:P2:bernoulli`,
  `loss-clustering-v1:P2:netr`.
- Summaries: median, 2.5 % and 97.5 % quantiles (`numpy.quantile`, linear); upper-tail share for S1–S3 and the
  streak counts; lower-tail share for the worst rolling mean net R.

### 3.4 Tolerances

Reconciliation (I3) with the baseline `metrics.json`: `mean(net_r)` abs tolerance 1e-8, `sum(net_r)` abs tolerance
1e-6, recomputed `bootstrap_mean_ci` abs tolerance 1e-8. Integer counts and gross streaks are compared exactly. The
reason (spec §7): the CSV stores floats with `%.10g`, so each value carries up to about 5e-10 of rounding error,
summed over at most 214 values.

### 3.5 Integrity checks I1–I8 and reconciliation (from `config.json`)

`integrity_ok = true`. Every sub-check is `true`:

| Check | Sub-checks recorded | Result |
|---|---|---|
| I1 Provenance | LF SHA-256 of all 5 source files; source `config.json` run_id; spec path | all true |
| I2 Artifacts unchanged | `git diff` clean since spec commit over frozen paths; no untracked baseline artifacts | all true |
| I3 Reconciliation | per period: `n_trades`, `n_net_wins`, `mean_net_r`, `total_net_r`, `gross_streaks`, `mean_net_r_ci95` | all true (P1 and P2) |
| I4 Order | stable sort by `(exit_ts, entry_ts, symbol)` | true (P1 and P2) |
| I5 Periods | entries inside window; exit not before entry (per period); no trade in both periods | all true |
| I6 Universe | `universe` equals `FROZEN_DAY_UNIVERSE` | true |
| I7 No look-ahead | `spy_regime` verbatim; socket creation blocked during the run | all true |
| I8 Determinism | second in-process run byte-identical; decision equal; socket blocked in replay | all true |

Reconciled values (equal to the baseline, not new results): mean net R 0.3509 in P1 with bootstrap CI95
[0.1559, 0.5488], and 0.4803 in P2 with CI95 [0.2330, 0.7260]. Trades 214 / 142 and net wins 100 / 73 match
`metrics.json`.

### 3.6 Known contamination (spec §10, disclosed before the run)

- The following inputs were already public in earlier reports:
  - P1 longest losing streak 26 (baseline report §3), P2 longest losing streak 9 (next-open report table);
  - loss rates of ≈ 0.53 (P1) and ≈ 0.49 (P2), from the published win rates.
- A rough expectation for the iid longest streak at these sizes was about 8 (P1) and 7 (P2). So P1 S1 was very
  likely to have p ≤ 0.05, and P2 was uncertain. That was not a computed benchmark result.
- The regime breakdown and the February–March 2020 episode are prior baseline evidence, not findings of this
  experiment.

Consequence: the P1 S1 hit was predictable before the run and is not a surprise finding. The decision rule was
frozen with this known.

## 4. Observed loss-streak results

| Measure | P1 | P2 | Combined (descriptive) |
|---|---|---|---|
| Trades | 214 | 142 | 356 |
| Wins | 100 | 73 | 173 |
| Losses | 114 | 69 | 183 |
| `net_r == 0` | 0 | 0 | 0 |
| Loss rate | 0.5327 | 0.4859 | 0.5140 |
| Losing streaks (runs) | 39 | 33 | 72 |
| Longest streak (S1) | 26 | 9 | 26 |
| Mean streak length | 2.9231 | 2.0909 | 2.5417 |
| Median streak length | 1.0 | 1.0 | 1.0 |
| Streaks ≥ 3 | 13 | 9 | 22 |
| Streaks ≥ 5 (S2) | 7 | 4 | 11 |
| Streaks ≥ 10 | 1 | 0 | 1 |
| Max losses in a 20-trade window (S3) | 20 | 15 | 20 |

Full run-length distribution (streak length → number of streaks):

| Length | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 26 |
|---|---|---|---|---|---|---|---|---|---|---|
| P1 | 23 | 3 | 5 | 1 | 2 | 0 | 2 | 2 | 0 | 1 |
| P2 | 19 | 5 | 5 | 0 | 2 | 1 | 0 | 0 | 1 | 0 |
| Combined | 42 | 8 | 10 | 1 | 4 | 1 | 2 | 2 | 1 | 1 |

No streak crosses the P1/P2 boundary in the combined view (its distribution is the sum of P1 and P2).

Location of the longest streaks (from `sequence_P{1,2}.csv`):
- P1: source rows 100–125; exits 2020-02-24 → 2020-03-23; 16 distinct symbols; stored `spy_regime` NEUTRAL 20,
  BULLISH 6; sum of net R −26.5656. Entries of these 26 trades range from 2019-08-16 to 2020-03-16; 7 of them were
  entered on or before the streak's first exit (2020-02-24), i.e. were open at the same time.
- P2: source rows 91–99; exits 2025-02-11 → 2025-04-04; 8 distinct symbols; NEUTRAL 3, BULLISH 6.

## 5. IID benchmark results

From `iid_benchmark.json` (`N_SIM = 20000` per period). Streak statistics use the Bernoulli benchmark; the worst
rolling mean net R uses the net R resampling benchmark.

| Statistic | P1 median | P1 95 % interval | P2 median | P2 95 % interval |
|---|---|---|---|---|
| S1 longest streak | 7 | [5, 13] | 6 | [4, 11] |
| S2 streaks ≥ 5 | 4 | [1, 8] | 2 | [0, 5] |
| S3 max losses in 20 trades | 15 | [13, 18] | 14 | [11, 17] |
| Streaks ≥ 3 (descriptive) | 15 | [10, 20] | 8 | [4, 13] |
| Streaks ≥ 10 (descriptive) | 0 | [0, 1] | 0 | [0, 1] |
| Worst rolling 20-trade mean net R (descriptive) | −0.3004 | [−0.7327, 0.0051] | −0.1390 | [−0.5857, 0.1941] |

The computed iid medians for S1 (7 and 6) are close to the rough pre-run expectation of about 8 and 7 in spec §10.

## 6. Observed vs IID comparison

### 6.1 Tail test ("statistically unusual under the iid null")

Tail share is from `comparison.json` (`tail_share_text`). Upper tail for every row except the worst rolling mean
net R, which uses the lower tail. The p ≤ 0.05 flag applies to the primary statistics only; for descriptive rows
it is not evaluated (—).

| Period | Statistic | Role | Observed | IID median | IID 95 % interval | Tail share | p ≤ 0.05 |
|---|---|---|---|---|---|---|---|
| P1 | S1 longest streak | primary | 26 | 7 | [5, 13] | `<1/20,000` | yes |
| P1 | S2 streaks ≥ 5 | primary | 7 | 4 | [1, 8] | 0.10950 | no |
| P1 | S3 max losses in 20 | primary | 20 | 15 | [13, 18] | 0.00025 | yes |
| P1 | streaks ≥ 3 | descriptive | 13 | 15 | [10, 20] | 0.81945 | — |
| P1 | streaks ≥ 10 | descriptive | 1 | 0 | [0, 1] | 0.16845 | — |
| P1 | worst rolling 20 mean net R | descriptive | −1.0249 | −0.3004 | [−0.7327, 0.0051] | 0.00020 (lower) | — |
| P2 | S1 longest streak | primary | 9 | 6 | [4, 11] | 0.10155 | no |
| P2 | S2 streaks ≥ 5 | primary | 4 | 2 | [0, 5] | 0.11790 | no |
| P2 | S3 max losses in 20 | primary | 15 | 14 | [11, 17] | 0.32975 | no |
| P2 | streaks ≥ 3 | descriptive | 9 | 8 | [4, 13] | 0.45630 | — |
| P2 | streaks ≥ 10 | descriptive | 0 | 0 | [0, 1] | 1.00000 | — |
| P2 | worst rolling 20 mean net R | descriptive | −0.2858 | −0.1390 | [−0.5857, 0.1941] | 0.27605 (lower) | — |

The worst rolling 20-trade loss count is S3 itself (same row).

### 6.2 Effect magnitude (reported separately from the tail test)

| Period | Statistic | Observed − iid median | Position relative to the iid 95 % interval |
|---|---|---|---|
| P1 | S1 | +19 | above; 13 above the upper bound of 13 |
| P1 | S2 | +3 | inside [1, 8] |
| P1 | S3 | +5 | above; 2 above the upper bound of 18 (20 is the maximum possible in a 20-trade window) |
| P1 | streaks ≥ 3 | −2 | inside [10, 20] |
| P1 | streaks ≥ 10 | +1 | inside, at the upper bound of 1 |
| P1 | worst rolling 20 mean net R | −0.7245 | below; 0.2922 below the lower bound of −0.7327 |
| P2 | S1 | +3 | inside [4, 11] |
| P2 | S2 | +2 | inside [0, 5] |
| P2 | S3 | +1 | inside [11, 17] |
| P2 | streaks ≥ 3 | +1 | inside [4, 13] |
| P2 | streaks ≥ 10 | 0 | inside, at the lower bound of 0 |
| P2 | worst rolling 20 mean net R | −0.1469 | inside [−0.5857, 0.1941] |

Reading the two tables together:
- P1 S1 and P1 S3 are statistically unusual under the iid null, and their effect is large in the case of S1
  (26 against a median of 7) and moderate for S3 (+5, at the ceiling of 20).
- P1 S2 and all three P2 primary statistics lie above their iid medians but inside the iid 95 % interval, with
  tail shares between 0.10 and 0.33.
- The P1 worst 20-trade window with 20 losses (S3) lies inside the 26-trade streak (rows 100–119 within rows
  100–125; section 7). The two P1 hits therefore describe the same episode, not two separate ones.

## 7. Rolling 20-trade analysis

From `streaks.json` `rolling20` and `rolling_P{1,2}.csv`.

| Measure | P1 | P2 | Combined (descriptive) |
|---|---|---|---|
| Windows | 195 | 123 | 337 |
| Worst rolling mean net R | −1.0249 | −0.2858 | −1.0249 |
| Windows with mean net R < 0 | 57 | 18 | 79 |
| Longest run of consecutive negative windows | 24 | 16 | 24 |
| Max losses in a window (S3) | 20 | 15 | 20 |

- P1 worst window: rows 100–119, exits 2020-02-24 → 2020-03-13, 20 losses, win rate 0. The longest negative run
  covers windows starting at rows 93–116 (first exit 2019-12-12, last exit 2020-08-13).
- P2 worst window: rows 78–97, exits 2024-11-01 → 2025-04-01, 15 losses, win rate 0.25. The longest negative run
  covers windows starting at rows 76–91 (first exit 2024-10-28, last exit 2025-10-01).
- The combined view has 19 windows that span the P1/P2 boundary; it is descriptive only.

**Net R iid comparison (descriptive, not part of the decision).** Against resampled net R sequences, the P1 worst
rolling mean net R (−1.0249) has a lower-tail share of 0.00020 and lies below the iid 95 % interval
[−0.7327, 0.0051]. The P2 value (−0.2858) has a lower-tail share of 0.27605 and lies inside [−0.5857, 0.1941].
Consecutive windows overlap by 19 trades, so negative-window counts and runs are strongly autocorrelated by
construction.

## 8. Calendar loss concentration

Descriptive only. Months are **not** used to define any filter, and no month-based rule is proposed. Ranking is by
loss amount `Σ|net_r|` over losing trades in the month (exit month, New York time).

Top 5 months, P1 (total loss amount 116.6722 R over 114 losses; 66 months with trades, 48 with at least one loss):

| Rank | Month | Loss amount (R) | Losses | Trades | Month net R |
|---|---|---|---|---|---|
| 1 | 2020-03 | 21.3863 | 21 | 21 | −21.3863 |
| 2 | 2018-10 | 6.1987 | 6 | 7 | −4.2882 |
| 3 | 2018-12 | 5.1983 | 5 | 5 | −5.1983 |
| 4 | 2020-02 | 5.1793 | 5 | 7 | −1.2310 |
| 5 | 2019-05 | 5.1549 | 5 | 5 | −5.1549 |

Top 5 months, P2 (total loss amount 71.5187 R over 69 losses; 42 months with trades, 34 with at least one loss):

| Rank | Month | Loss amount (R) | Losses | Trades | Month net R |
|---|---|---|---|---|---|
| 1 | 2024-11 | 4.2054 | 4 | 5 | −2.2434 |
| 2 | 2024-07 | 4.1550 | 4 | 4 | −4.1550 |
| 3 | 2023-09 | 4.1423 | 4 | 5 | −2.2030 |
| 4 | 2025-02 | 4.1054 | 4 | 4 | −4.1054 |
| 5 | 2025-11 | 4.0842 | 4 | 5 | −2.1238 |

Share of all losses in the worst month and in the worst 3 months (ranked by loss amount):

| Period | Worst-1 share by amount | Worst-1 share by count | Worst-3 share by amount | Worst-3 share by count |
|---|---|---|---|---|
| P1 | 0.1833 | 0.1842 | 0.2810 | 0.2807 |
| P2 | 0.0588 | 0.0580 | 0.1748 | 0.1739 |

In P1 one month (2020-03) holds 0.1833 of the loss amount; in P2 the five worst months are almost tied
(4.0842 to 4.2054 R, 4 losses each).

## 9. Previously disclosed regime evidence

**PREVIOUSLY DISCLOSED BASELINE EVIDENCE.** Nothing in this section is a new finding. No regime was recalculated,
re-defined or optimized; `spy_regime` is the stored label, read verbatim (I7).

Previously published in `docs/breakout-retest-baseline-report-2026-11-19.md`:
- §2 "By SPY regime": P1 BULLISH n = 143, +0.61R; NEUTRAL n = 56, −0.32R, win rate 25%; BEARISH n = 15, +0.37R.
  P2 BULLISH n = 123, +0.47R; NEUTRAL n = 18, +0.63R; BEARISH n = 1.
- §3 FACT: "26 consecutive losses closed between 2020-02-24 and 2020-03-23. Twenty of those trades were in the
  SPY NEUTRAL regime. That run is the P1 drawdown of 28.04%."
- §3 also lists, as a HYPOTHESIS (H2), that losses cluster when the market is not trending.

Loss counts by stored `spy_regime` in this run (`streaks.json`, `losses_by_spy_regime_PREVIOUSLY_DISCLOSED`):

| Period | BULLISH | NEUTRAL | BEARISH | Total |
|---|---|---|---|---|
| P1 | 64 | 42 | 8 | 114 |
| P2 | 60 | 8 | 1 | 69 |

These counts and the 20 NEUTRAL / 6 BULLISH split of the 26-trade streak (section 4) are consistent with the
baseline report. They restate prior evidence and are not used in the decision.

## 10. Evidence classification

### FACT (directly measured or recorded in the artifacts)
- The frozen decision recorded in `config.json` is `WEAK_CLUSTERING_EVIDENCE`, with `integrity_ok = true` and every
  I1–I8 sub-check true.
- P1: S1 = 26, S2 = 7, S3 = 20; tail shares `<1/20,000`, 0.10950, 0.00025.
- P2: S1 = 9, S2 = 4, S3 = 15; tail shares 0.10155, 0.11790, 0.32975.
- Primary hits at p ≤ 0.05: 2 of 3 in P1 (S1, S3), 0 of 3 in P2.
- IID medians and 95 % intervals are as in section 5 (P1 S1 median 7, interval [5, 13]; P2 S1 median 6,
  interval [4, 11]).
- The P1 26-loss streak occupies source rows 100–125 with exits 2020-02-24 → 2020-03-23; the P1 worst 20-trade
  window (rows 100–119) lies inside it.
- 2020-03 holds 21 losses out of 21 trades and 0.1833 of the P1 loss amount.
- `net_r == 0` count is 0 in both periods.

### OBSERVATION (patterns in the measured values)
- The P1 hits come from one contiguous episode (February–March 2020 exits): S1 and S3 both measure it.
- Outside the longest streak, the P1 streak structure is not unusual: S2 = 7 and streaks ≥ 3 = 13 lie inside
  their iid intervals, and streaks ≥ 3 is below its iid median.
- P2 shows no statistic outside its iid 95 % interval; every P2 primary statistic is at or slightly above its iid
  median (+1 to +3).
- P1 loss concentration by month is dominated by 2020-03; P2 losses are spread with no dominant month.
- The P1 26-trade streak spans 16 symbols, and 7 of its trades were entered on or before its first exit.

### INFERENCE (reasoned from the facts; not measured)
- Loss clustering beyond the iid null is shown in P1 only, and there it rests on a single episode. It was not
  reproduced in P2. The evidence therefore does not establish clustering as a reproducible, period-independent
  property of the strategy.
- Because positions overlap (up to 10 concurrent in P1) and are correlated long positions, some excess of S1 and
  S3 over the iid null is expected mechanically. The iid tail shares therefore overstate how unusual the P1
  episode is relative to a null that respects overlap; by how much is not measured here.
- The P1 S1 hit carries little new information because it was predictable from the published streak of 26
  (spec §10).

### HYPOTHESIS (untested)
- The February–March 2020 streak reflects a single market-wide shock acting on simultaneously open, correlated long
  positions, rather than a recurring tendency of losses to cluster.
- Under a null that preserves the observed overlap of open positions, the P1 S1 and S3 hits would be weaker or
  absent.
- (Previously disclosed, baseline H2) Losses cluster when the market is not trending.

### RECOMMENDATION (research only)
- Do not treat this result as support for designing a clustering-based strategy hypothesis: the frozen
  SUPPORTED condition was not met and P2 shows nothing unusual.
- Do not cite the P1 S1 and S3 hits as two independent pieces of evidence.
- Before any further use of clustering evidence, measure it against a null that respects position overlap
  (section 13).

## 11. Final decision

**`WEAK_CLUSTERING_EVIDENCE`** (exactly the label in `config.json`).

| Period | S1 p ≤ 0.05 | S2 p ≤ 0.05 | S3 p ≤ 0.05 | Primary hits |
|---|---|---|---|---|
| P1 | yes (`<1/20,000`) | no (0.10950) | yes (0.00025) | 2 of 3 |
| P2 | no (0.10155) | no (0.11790) | no (0.32975) | 0 of 3 |

Why the frozen rule yields this label, in its evaluation order:
1. `INVALID_METHODOLOGY_OR_DATA` does not apply: every integrity check I1–I8, including reconciliation and
   determinism, is true.
2. `CLUSTERING_EVIDENCE_SUPPORTED` requires at least 2 of 3 hits in P1 AND in P2. P1 has 2, P2 has 0, so it is not
   met.
3. `WEAK_CLUSTERING_EVIDENCE` requires that SUPPORTED is not met and that at least one period has at least one hit.
   P1 has 2 hits, so this label applies.

## 12. Limitations

- **Finite sample.** P1 has 214 trades, 114 losses and 39 streaks; P2 has 142 trades, 69 losses and 33 streaks.
  A single episode can determine the longest streak and the worst window.
- **P2 is not blind out-of-sample.** P2 is a later segment of the same baseline, already seen in earlier reports.
- **Ticker-universe selection and survivorship.** The analysis covers only the fixed 25-ticker
  `FROZEN_DAY_UNIVERSE`, a list of companies that exist today. Tickers that were delisted, or not selected, are
  absent, so the loss sequence may differ from that of a point-in-time universe; results may not transfer to other
  universes.
- **Overlapping trades violate the iid null mechanically.** Up to 10 positions are open at once (baseline report
  §2: max positions 10 in P1, 8 in P2), and all trades are long (baseline report §2, "By direction"). Trades that are open together share market moves,
  so their outcomes are dependent and sequences of exits ordered in time are not iid. Part of any excess
  clustering is therefore expected from this structure alone.
- **The iid benchmark is a simplifying null.** It holds n and p̂ fixed and ignores dependence, varying hold times
  and the calendar. Being unusual under this null does not identify a cause.
- **3 primary statistics × 2 periods, with no multiple-comparison control.** Six tail tests were run against a 0.05
  threshold. No correction was applied and none is claimed. The statistics are also not independent of each other
  (S1 and S3 measured the same P1 episode).
- **Limits of streak and window statistics.** S1 and S3 are extreme-value statistics driven by a single run or
  window; S3 is capped at 20, which P1 reached. Rolling windows overlap by 19 trades, so window counts and runs are
  autocorrelated. Streaks depend on the exit order, and trades closing on the same date are ordered by the
  `(entry_ts, symbol)` tie-break, which is a convention, not a time order.
- **No confidence interval for S1–S3.** Trades overlap (up to 10 concurrent positions) and are not independent, so
  no defensible CI exists for these statistics under the available methodology (spec §6). The only CI reported is
  the reconciled bootstrap CI of mean net R, which equals the baseline value.
- **Monte Carlo resolution.** With `N_SIM = 20000`, the smallest nonzero tail share is 1/20,000; tail shares near
  0.05 carry simulation error.
- **Contamination (spec §10).** P1 S1 = 26 and P2 S1 = 9 were public before the run, as were the approximate loss
  rates, the regime breakdown and the February–March 2020 episode. The P1 S1 hit was expected in advance.

This report makes no claim of profitability, production readiness, tradability or Sharia compliance, and contains
no trading recommendation.

## 13. Single next step

Write and freeze, before any computation, a spec for an overlap-aware null benchmark that keeps each period's
actual entry/exit timeline (and so its concurrency of open positions) fixed while resampling outcomes in calendar
blocks, and use it to re-evaluate S1–S3 on the same committed baseline artifacts.
