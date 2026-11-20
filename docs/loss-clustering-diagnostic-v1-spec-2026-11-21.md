# Loss Clustering Diagnostic v1 — frozen spec (2026-11-21)

Status: FROZEN once committed. Written before any new clustering statistic or iid benchmark was calculated.
Any later change is a dated amendment below §12, made before the run. A post-run change makes the run INVALID.

This is an observational diagnostic of the existing V1 breakout-retest baseline trades. It is NOT a regime
experiment, a regime-filter experiment, a strategy optimization or an edge-improvement experiment. No strategy,
portfolio, execution or baseline artifact changes.

## 1. Research question

> Are the losses of the existing breakout/retest strategy temporally clustered beyond what would reasonably be
> expected from an iid sequence with the observed loss rate?

Purpose: decide whether loss clustering is a strong and reproducible enough weakness to justify designing ONE
future strategy hypothesis. This experiment does not design or test that hypothesis.

## 2. Frozen decision rule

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

## 3. Data (existing baseline outputs only)

Source run: `artifacts/breakout_retest_baseline/baseline-v1_20261119T203338Z/` (baseline spec
`docs/breakout-retest-baseline-spec-2026-11-19.md`, run commit `43ab655`).

| File | LF SHA-256 (pinned) |
|---|---|
| `P1/NET/trades.csv` | `c9b9001313ec759f6887f76ef8be78e92ef543f0762b1ed1560d613ebec950c2` |
| `P1/NET/metrics.json` | `c2f837255aff4990d3cae41ed8f03ab63a203e3e2d6e36549d948fd60f6abe61` |
| `P2/NET/trades.csv` | `3f53b87397b89b603e20abb4e0c08b1b99278708f27af9f269219f5fa1fd8b04` |
| `P2/NET/metrics.json` | `dcd74aeabf6075d1d7332f681c9062f2587a2b0b94432727a5c55cb74b35223e` |
| `config.json` | `5919e81987182c7f540f6561341e1645d88550100d2842335780fd5555a65bc9` |

- Rules:
  - The strategy is not re-run.
  - No market data is read or fetched, and no snapshots are opened.
  - No network.
  - Baseline artifacts are read-only.
- Inherited unchanged from the baseline:
  - P1 entries 2016-01-04 … 2022-12-30; P2 entries 2023-01-03 … 2026-06-02 (`backtest.baseline_data.PINS`);
  - the 25-ticker `FROZEN_DAY_UNIVERSE`;
  - NET costs of 5 bps commission + 5 bps slippage per side, already inside `net_r`;
  - all strategy parameters.
- Only NET trade files are used: `net_r` is the after-cost R, and the gross `r` column is used only for the
  reconciliation in §7.

## 4. Unit of analysis and definitions

- **Sequence.**
  - One sequence per period, in the row order of `trades.csv`. That is exit order: `(exit_ts, entry_ts, symbol)`
    with a stable sort, as written by `backtest/baseline_report.py`.
  - Losses are realized at exit, so exit order is the time order of outcomes.
  - P1 and P2 are never mixed in a primary statistic.
- **Retained per trade:**
  - `symbol`, `entry_ts`, `exit_ts`;
  - period;
  - `net_r`, gross `r`;
  - `loss`;
  - `spy_regime` (verbatim from the artifact);
  - `source_row` (0-based row index in the source `trades.csv`).
- **Loss.**
  - `loss = net_r < 0`; `win = net_r > 0`.
  - A trade with `net_r == 0` counts as a non-loss and breaks a losing streak. Its count is reported.
- **Losing streak.** A maximal run of consecutive losses in the sequence.
- **Rolling 20-trade window.**
  - Every block of 20 consecutive trades in the sequence: positions i … i+19, for n − 19 windows.
  - If n < 20 there are no windows, and S3 and the rolling statistics are undefined (reported as null).
  - 20 is the only window length used for any primary or decision statistic.
- **Calendar month.**
  - The year-month of `exit_ts` converted to America/New_York.
  - Bars are stamped 04:00/05:00 UTC, which is New York midnight.
- **Combined view.**
  - The P1 sequence followed by the P2 sequence.
  - Descriptive only: no p-value and no decision use.

## 5. IID benchmark (frozen parameters)

- **Streak statistics (S1–S3 and the descriptive streak counts):**
  - For each period, n is the observed trade count and p̂ = observed losses / n, both held fixed.
  - The benchmark generates `N_SIM = 20 000` independent Bernoulli(p̂) sequences of length n.
  - Each simulated sequence yields the same statistics as the observed one.
- **Net R iid benchmark (descriptive, not in the decision):**
  - For each period, `N_SIM = 20 000` sequences of length n are drawn with replacement from the observed `net_r`
    values of that period.
  - It is used for the worst rolling 20-trade mean net R and the rolling-window counts in §6.
- **Randomness:**
  - The generator is `numpy.random.default_rng(seed_int)`, where
    `seed_int = int.from_bytes(sha256(seed_str).digest()[:8], "big")`. This is the same scheme as
    `backtest.baseline_report.bootstrap_mean_ci`.
  - Seed strings:
    - Bernoulli: `"loss-clustering-v1:<P>:bernoulli"`;
    - net R: `"loss-clustering-v1:<P>:netr"`;
    - `<P>` is `P1` or `P2`.
- **Bernoulli draw:** `rng.random((N_SIM, n)) < p̂`, generated in a single call per period.
- **Net R draw:** `net_r_values[rng.integers(0, n, size=(N_SIM, n))]`, in a single call per period.
- **Summaries:**
  - median and the 2.5 % / 97.5 % quantiles (`numpy.quantile`, default linear method);
  - for primary statistics, the upper-tail p of §2;
  - for "worse is lower" statistics (worst rolling net R), the lower-tail share
    `#{sim ≤ observed} / N_SIM`, descriptive only.
- **Seeds and N_SIM** are not changed after results are seen. Simulated arrays are not stored, only their
  summaries.

## 6. Reported measurements

Per period (P1, P2), plus the combined view marked descriptive:

1. **Loss-streak results:**
   - trades, wins, losses, `net_r == 0` count, loss rate;
   - the complete distribution of losing-streak lengths (count of streaks per length);
   - longest, mean and median streak length;
   - counts of streaks with length ≥ 3, ≥ 5 and ≥ 10.
2. **IID benchmark:** for S1, S2, S3, and the ≥ 3 and ≥ 10 streak counts — median, 95 % interval, and the
   tail share.
3. **Observed vs iid table:**
   - The rows:
     - S1, S2, S3 (primary);
     - ≥ 3 and ≥ 10 streak counts (descriptive);
     - worst rolling 20-trade loss count (this is S3);
     - worst rolling 20-trade mean net R (descriptive, net R benchmark).
   - Each row shows the observed value, iid median, iid 95 % interval, tail share, and whether p ≤ 0.05.
4. **Rolling 20-trade:**
   - rolling win rate and rolling mean net R series (artifact CSV);
   - worst rolling mean net R;
   - number of windows with mean net R < 0;
   - longest run of consecutive windows with mean net R < 0.
5. **Calendar month:**
   - trades, losses, loss rate and net R per month;
   - the top 5 months by loss contribution (sum of `net_r` over losing trades);
   - the share of all losses, by count and by loss R, in the worst month and in the worst 3 months (ranked by
     loss R).
   - Descriptive only; months are never used to define a filter.
6. **Mean net R** with the 95 % CI from the existing `bootstrap_mean_ci` (seed and `N_BOOT` as in the
   baseline). This is a reconciliation value equal to the baseline, not a new result.
   - S1–S3 and the other streak statistics get no CI. Trades overlap (up to 10 concurrent positions) and are
     not independent, so no defensible CI exists under the available methodology. The report says so.
7. **Regime (secondary).**
   - Loss counts by the stored `spy_regime` label, labelled **PREVIOUSLY DISCLOSED BASELINE EVIDENCE**.
   - Cites `docs/breakout-retest-baseline-report-2026-11-19.md` §2 ("By SPY regime") and §3 (FACT, 26-loss
     streak).
   - No regime is recalculated, re-defined or optimized, and none is presented as new.

## 7. Integrity checks (any failure → `INVALID_METHODOLOGY_OR_DATA`)

- **I1. Provenance.** The LF SHA-256 of every §3 file equals its pinned value. The source run's `config.json`
  `run_id` and `spec` path match §3.
- **I2. Artifacts unchanged.** Baseline artifacts and frozen files are unchanged since this spec's commit:
  `git diff --quiet <spec commit> -- artifacts/breakout_retest_baseline strategy backtest/engine.py
  backtest/portfolio.py backtest/exits.py backtest/metrics.py backtest/baseline_data.py backtest/baseline_report.py
  scripts/breakout_retest_baseline.py config`. There must also be no untracked files under
  `artifacts/breakout_retest_baseline`.
- **I3. Reconciliation with the canonical baseline values** (`metrics.json`, per period):
  - row count = `trades.n_trades`;
  - `#(net_r > 0)` = `trades.n_net_wins`;
  - `mean(net_r)` = `net_r.mean_r` (abs tolerance 1e-8) and `sum(net_r)` = `net_r.total_r` (abs tolerance 1e-6);
  - `backtest.baseline_report.streaks(r)` on gross `r` = `streaks` (both keys);
  - the recomputed `bootstrap_mean_ci(net_r)` = `net_r.mean_r_ci95` (abs tolerance 1e-8).
  - Why these tolerances: the CSV stores floats with `%.10g`, so each value carries up to about 5e-10 of rounding
    error, and that error adds up over at most 214 values. Integer counts and streaks are compared exactly.
- **I4. Order.** The row order equals a stable sort by `(exit_ts, entry_ts, symbol)`.
- **I5. Periods.**
  - Every `entry_ts` (New York date) lies inside its period's entry window.
  - `exit_ts ≥ entry_ts` for every row.
  - No trade appears in both periods.
- **I6. Universe.** `config.json` `universe` equals `FROZEN_DAY_UNIVERSE`, which has 25 tickers. The number of
  tickers with trades per period is reported, not required.
- **I7. No look-ahead.**
  - The analysis uses only realized trade outcomes from the artifacts.
  - No label is computed from market data.
  - `spy_regime` is read verbatim and checked equal to the source column.
  - The runner opens no network connection: socket creation is blocked during the run, and the run must still
    succeed.
- **I8. Determinism.**
  - The full analysis runs twice in-process into two directories.
  - Every output file (excluding `config.json` field `created_utc`) must be byte-identical.
  - The decision must be equal in both runs.

`integrity_ok` is True only if every check is literally `True`.

## 8. Implementation boundary

- **New files only:**
  - `backtest/loss_clustering.py` — pure functions;
  - `scripts/loss_clustering_diagnostic.py` — runner, CLI `--out`, `--run-id`;
  - `tests/test_loss_clustering_diagnostic.py`;
  - the report `docs/loss-clustering-diagnostic-v1-report-<date>.md`.
- **Outputs** go to `artifacts/loss_clustering_diagnostic/loss-clustering-v1_<UTC>/`:
  - `sequence_P{1,2}.csv` — the trace: one row per trade with the §4 fields;
  - `rolling_P{1,2}.csv`, `monthly_P{1,2}.csv`;
  - `streaks.json`, `iid_benchmark.json`, `comparison.json`;
  - `config.json` — inputs, hashes, seeds, N_SIM, integrity results, decision;
  - `report.md`.
- **Not modified:**
  - `strategy/`, `backtest/engine.py`, `portfolio.py`, `exits.py`, `metrics.py`;
  - `backtest/baseline_data.py`, `baseline_report.py`;
  - `scripts/breakout_retest_baseline.py`;
  - the next-open experiment files;
  - `thesis/` and the frozen replay design;
  - `config/`;
  - all existing artifacts and specs.
- Existing functions are reused by import: `streaks`, `bootstrap_mean_ci`, `lf_sha256`, `PINS`,
  `FROZEN_DAY_UNIVERSE`.

## 9. Tests (focused; the full repository suite is not run)

1. deterministic chronological ordering (I4) and stable tie-breaks;
2. win/loss extraction from the artifacts matches the baseline (I3 counts);
3. losing-streak lengths, distribution, ≥ k counts, on hand-built sequences including empty, all-loss, all-win
   and `net_r == 0` breaks;
4. rolling 20-trade statistics, including n < 20 → null;
5. period separation (I5), with no cross-period streak;
6. the iid benchmark is identical across two calls with the same seed, and differs with a different seed;
7. observed-vs-benchmark tail shares on constructed cases (observed above all sims → p = 0; below all → p = 1);
8. baseline artifacts unchanged before and after a run (I1, I2);
9. final metrics reproducible across two runs (I8);
10. baseline results preserved: the I3 reconciliation passes on the real artifacts;

plus the decision function on all four labels, including the "4 of 6 but 1/3 in one period → not SUPPORTED"
case.

## 10. Known contamination (disclosed before the run)

- The following inputs are already public in earlier reports:
  - P1 longest losing streak 26 (baseline report §3), P2 longest losing streak 9 (next-open report table);
  - loss rates of ≈ 0.53 (P1) and ≈ 0.49 (P2), from the published win rates.
- A rough expectation for the iid longest streak at these sizes is about 8 (P1) and 7 (P2). So P1 S1 is very
  likely to have p ≤ 0.05, and P2 is uncertain. This is not a computed benchmark result.
- The regime breakdown and the February–March 2020 episode are prior baseline evidence, not findings of this
  experiment.

## 11. Report structure

`docs/loss-clustering-diagnostic-v1-report-<date>.md` has these sections:

1. Research question
2. Frozen decision rule
3. Data and methodology
4. Observed loss-streak results
5. IID benchmark results
6. Observed vs IID comparison
7. Rolling 20-trade analysis
8. Calendar loss concentration
9. Previously disclosed regime evidence
10. Evidence classification: FACT / OBSERVATION / INFERENCE / HYPOTHESIS / RECOMMENDATION
11. Final decision
12. Limitations
13. Single next step

The limitations section must cover at least:
- finite sample;
- P2 is not blind OOS;
- ticker-universe selection and survivorship;
- dependence between overlapping trades, which mechanically violates the iid null;
- the iid benchmark is a simplifying null model;
- 3 primary statistics × 2 periods, with no multiple-comparison control claimed;
- the limits of streak and window statistics.

The report claims no profitability, production readiness or Sharia compliance.

## 12. Amendments

None.
