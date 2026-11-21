# Local-Dependence Calendar-Block Null (`loss-clustering-overlap-v1`) — frozen design (2026-11-21)

Status: DESIGN FROZEN once committed. Written before any statistic under the new null (N2) or the reference
slot permutation (N0) was calculated. Any later change is a dated amendment in §14, made before the run. A
post-run change makes the run INVALID.

The experiment ID keeps the word "overlap" for historical reasons only: the work was motivated by the
trade-overlap structure of the baseline. The null tested here is a **local-dependence calendar-block null**. It
does NOT preserve the actual position-overlap graph, and no result of this experiment may be described as
"overlap explains the clustering" (§3).

This is an observational follow-up to Loss Clustering Diagnostic v1 (spec `dd6cc31`,
`docs/loss-clustering-diagnostic-v1-spec-2026-11-21.md`; report
`docs/loss-clustering-diagnostic-v1-report-2026-11-21.md`). No strategy, portfolio, execution, baseline,
next-open or v1 code/artifact changes.

## 1. Research question

> Is the observed S1–S3 loss clustering still observed under a null that preserves the observed net-R pool and
> the local outcome dependence inside a pre-specified holding-period calendar horizon, while randomizing the
> order of those local blocks?

The null:
- preserves the net-R multiset of each period;
- therefore preserves the loss count, the loss rate and the zero count;
- preserves local outcome dependence inside the pre-specified horizon h;
- randomizes outcome ordering dependence on scales longer than h.

The null does NOT:
- preserve the actual position-overlap graph in its simulated output;
- preserve the duration ↔ outcome relationship;
- model outcome-dependent trade selection (skipped trades, capital and concurrency caps).

## 2. Motivation (facts known before this freeze)

All values below come from the pinned baseline run
`artifacts/breakout_retest_baseline/baseline-v1_20261119T203338Z` and the v1 diagnostic. They are disclosed as
contamination in §10.

| Fact | P1 | P2 |
|---|---|---|
| trades (n) | 214 | 142 |
| max open positions at an entry (incl. itself) | 10 | 8 |
| overlapping trade pairs | 964 | 529 |
| interval-graph connected components | 3 | 6 |
| median `hold_sessions` | 17.0 | 18.5 |
| median `hold_sessions`, losses / wins | 10.5 / 29.5 | 12.0 / 26.0 |
| skipped signals (reasons) | 200 (`symbol_already_open` 168, `insufficient_capital` 28, `portfolio_risk_cap` 3, `max_concurrent` 1) | 136 (`symbol_already_open` 100, `insufficient_capital` 36) |
| `net_r == 0` trades | 0 | 0 |

- Losses are exactly the `stop` exits; wins are the `target` exits; `end_of_data` exits are split (P1 2/2, P2 0/3).
- `config/settings.py`: `MAX_CONCURRENT_POSITIONS = 10`, `MAX_PORTFOLIO_RISK_PCT = 0.10`.
- The iid null of v1 treats trades as independent. Concurrent positions share market exposure, so a null with no
  local dependence is a weak reference.
- A plain permutation of `net_r` over the fixed trade slots (N0) does not help. S1–S3 depend only on the
  exit-ordered loss sequence, so N0 equals a fixed-loss-count iid null: it preserves nothing of the overlap
  structure that S1–S3 can see. N0 is kept as a reference only.

## 3. Interpretation guardrail

N2 tests:

> Does the loss clustering extend beyond local, holding-period-scale calendar dependence?

N2 does NOT test whether:
- the actual position-overlap graph fully explains the clustering;
- the common market-shock exposure of simultaneous positions is fully modelled;
- the duration ↔ outcome relationship is preserved;
- the skipped-trade / trade-selection mechanism is preserved.

Therefore:
- `CLUSTERING_CONSISTENT_WITH_LOCAL_DEPENDENCE_NULL` means: *the observed clustering is consistent with the
  local-dependence null.* It does NOT mean that overlap was proven to cause the clustering, and it is not
  evidence that clustering is absent.
- `CLUSTERING_EXCEEDS_LOCAL_DEPENDENCE_NULL` means: *the clustering is not explained by the local-dependence
  null.* It is not yet a causal explanation by market regime, a common factor, execution or any other cause.
- `WEAK_EVIDENCE_BEYOND_LOCAL_DEPENDENCE` is inconclusive.
- The report, the decision text and any later document must use these meanings. The phrases "overlap explains",
  "explained by overlap" and "caused by overlap" are not used for any label.

## 4. Data and sequence

- **Source:** the v1 sources, unchanged and hash-pinned:
  - `artifacts/breakout_retest_baseline/baseline-v1_20261119T203338Z/{P1,P2}/NET/trades.csv`
  - `artifacts/breakout_retest_baseline/baseline-v1_20261119T203338Z/{P1,P2}/NET/metrics.json`
  - `artifacts/breakout_retest_baseline/baseline-v1_20261119T203338Z/config.json`
  - LF sha256 pins exactly as in v1 (`scripts/loss_clustering_diagnostic.py::PINNED_SHA256`).
- **v1 results used:** `artifacts/loss_clustering_diagnostic/loss-clustering-v1_20261120T212809Z/`
  (`config.json`, `comparison.json`, `iid_benchmark.json`, `streaks.json`, `sequence_P1.csv`,
  `sequence_P2.csv`); LF sha256 pinned in the implementation before the run.
- **Sequence:**
  - It is the v1 sequence: per period, row order of `trades.csv`, i.e. exit order `(exit_ts, entry_ts, symbol)`.
  - Loading reuses `backtest.loss_clustering.load_sequence`.
  - P1 and P2 are never mixed.
- **Loss:** `net_r < 0`. `net_r == 0` is neither a win nor a loss and breaks a streak (v1 §4).
- **Exit position on the timeline:**
  - `exit_k` from `trades.csv`: the exit bar's position on the baseline engine's global daily timeline (integer).
  - Calendar blocks use `exit_k`.

## 5. Null models

### 5.1 N2 — local-dependence calendar-block permutation (PRIMARY)

For each period P independently, with horizon h ≥ 1 (an integer number of timeline sessions):

1. Each trade i has `exit_i = exit_k` of that trade.
2. Random phase: `u ~ Uniform{0, …, h−1}`.
3. Block: `block_i = floor((exit_i + u) / h)`.
4. Non-empty blocks:
   - they are ordered by block id;
   - trades inside a block keep their v1 sequence order;
   - each block carries the `net_r` vector of its trades.
5. The non-empty blocks are permuted uniformly at random and concatenated in the permuted order. The result is a
   `net_r` sequence of length n.
6. S1–S3 (§6) are computed on that sequence.

Properties, which hold for every simulation:
- n slots;
- the same net-R multiset;
- the same loss count and zero count;
- the trade order inside each block, i.e. local structure within h;
- outcome ordering beyond h is randomized.

Explicit limitation: N2 does not recreate the actual trade timestamps or the overlap graph in its simulated
output. The fixed slots are only positions in the exit-ordered sequence. A block's outcomes may land on slots
whose durations, symbols and overlaps differ from those of the original trades.

Edge cases:
- h = 1: blocks are same-exit-session cohorts.
- If all trades fall into one block, every simulation equals the observed sequence (p = 1).

### 5.2 N0 — slot permutation (REFERENCE, not in the decision)

Per simulation, a uniform permutation of the period's `net_r` vector over the n fixed slots.

### 5.3 v1 iid Bernoulli (REFERENCE, not in the decision except as §8 input)

- Re-read from the v1 artifacts.
- Recomputed with the v1 seeds and code. The recomputation must equal the v1 artifacts exactly (I8).

## 6. Statistics (unchanged from v1)

Reused without modification from `backtest/loss_clustering.py`:

| ID | Statistic |
|---|---|
| S1 | longest maximal consecutive losing streak |
| S2 | number of maximal losing runs with length ≥ 5 |
| S3 | maximum number of losses in any rolling 20-trade window |

- p for each period, null and statistic: `p = #{simulations with statistic ≥ observed} / N_SIM`.
  - Upper tail; ties count toward p (conservative).
- p = 0 is written exactly `<1/20,000`.
- A metric is **significant** when p ≤ 0.05.
- p in [0.0454, 0.0546] is flagged "near threshold" (about ±3 Monte Carlo SE) as a descriptive flag only. The
  decision uses p ≤ 0.05 literally.

## 7. Horizon h and Monte Carlo (frozen)

### 7.1 Horizon h

- **Primary horizon:** `h*_P = ceil(median(hold_sessions of period P))`.
  - The frozen values are **P1 h* = 17**, **P2 h* = 19**.
  - The implementation recomputes them and requires equality (integrity I10).
- **Sensitivity grid:** `h ∈ {1, 5, 10, 21, 42, 63}`, for both periods.
  - The grid is descriptive only.
  - The decision uses h* only.
  - No grid result may change the decision rule, h*, or the label.

### 7.2 Monte Carlo

- **Simulations:** `N_SIM = 20,000` for every (period, null, h).
- **RNG:**
  - generator: `numpy.random.default_rng(seed_int)` (PCG64);
  - seed: `seed_int = int.from_bytes(sha256(seed_str.encode()).digest()[:8], "big")`, the v1 scheme
    (`backtest.loss_clustering.seed_int`).
- **Seed strings** (`<P>` ∈ {`P1`, `P2`}; `<h>` is the decimal integer, e.g. `h17`):
  - N2 phase: `loss-clustering-overlap-v1:<P>:block:h<h>:phase`;
  - N2 permutation: `loss-clustering-overlap-v1:<P>:block:h<h>:perm`;
  - N0: `loss-clustering-overlap-v1:<P>:slotperm`.
- **Draw order:** for each (P, h) a separate phase stream and a separate permutation stream. For each
  simulation s = 0 … N_SIM−1 in order:
  1. `u = phase_rng.integers(0, h)`;
  2. compute the blocks for that u;
  3. `perm = perm_rng.permutation(n_nonempty_blocks)`;
  4. concatenate.
  The phase is drawn first, then the permutation.
- **N0 draw:** `rng.permutation(n)` per simulation, in order s = 0 … N_SIM−1.
- **Stored output:** simulated arrays are not stored, only summaries (median, 2.5 %/97.5 % via
  `numpy.quantile` default method) and p.
- **Reproducibility:** two independent runs at the same commit and environment produce byte-identical
  artifacts.

## 8. Frozen decision rule

Inputs:
- `k_P` = number of S1–S3 significant under **N2 at h*_P** in period P;
- `v_P` = number of S1–S3 significant under the **v1 iid** benchmark in period P, read from the v1 artifacts.
  At this freeze v1 gives v_P1 = 2 (S1, S3) and v_P2 = 0.

Evaluated in this order, exactly one label:

1. **`INVALID_OVERLAP_NULL`**: any integrity check in §9 is not literally `True`.
2. **`CLUSTERING_EXCEEDS_LOCAL_DEPENDENCE_NULL`**: `k_P1 ≥ 2` AND `k_P2 ≥ 2`.
3. **`WEAK_EVIDENCE_BEYOND_LOCAL_DEPENDENCE`**: not (2), and `k_P1 ≥ 1` OR `k_P2 ≥ 1`.
4. **`CLUSTERING_CONSISTENT_WITH_LOCAL_DEPENDENCE_NULL`**: `k_P1 = k_P2 = 0` AND (`v_P1 ≥ 1` OR `v_P2 ≥ 1`).
5. **`NO_CLUSTERING_UNDER_EITHER_NULL`**: `k_P1 = k_P2 = 0` AND `v_P1 = v_P2 = 0`.

- Label 1 keeps the "overlap" in its name as the experiment-ID prefix. It states an integrity failure, not a
  finding.
- Labels are interpreted only as §3 states.
- No multiple-comparison claim is made.
- A descriptive qualifier is reported next to the label but never changes it:
  - `H_ROBUST`: the same rule, applied with each grid h in place of h*, gives the same label for every grid h;
  - `H_SENSITIVE` otherwise.

## 9. Integrity checks (any failure → `INVALID_OVERLAP_NULL`)

| ID | Check |
|---|---|
| I1 | Baseline source LF sha256 equal the v1 pins; v1 artifact LF sha256 equal the pins written in the implementation |
| I2 | `git diff --quiet <this spec's commit> --` on the v1 frozen paths, `backtest/loss_clustering.py`, `scripts/loss_clustering_diagnostic.py`, the v1 spec, the v1 plan, `artifacts/loss_clustering_diagnostic`, and this spec. No untracked files (including ignored ones) under the artifact paths |
| I3 | Universe = the frozen 25 tickers. The (symbol, `entry_ts`) set per period equals the v1 `sequence_P*.csv` |
| I4 | P1/P2 membership: entries inside the period windows, no trade in both periods (v1 I5) |
| I5 | No future data: every `exit_ts` ≤ 2026-06-02. Local files only |
| I6 | No network: socket creation, `connect`, `connect_ex`, `create_connection` and `getaddrinfo` blocked for the whole run (v1 I7) |
| I7 | Two in-process passes produce byte-identical artifact bytes (v1 I8) |
| I8 | Observed S1–S3 equal v1 exactly (P1 26/7/20, P2 9/4/15). The v1 iid recomputation equals v1 `iid_benchmark.json` and its p-values |
| I9 | Slot table (`symbol`, `entry_ts`, `exit_ts`, `exit_k`, `hold_sessions`) hash identical at run start and end |
| I10 | Recomputed structure equals §2: n, overlapping pairs (964/529), max open at entry (10/8), components (3/6), median `hold_sessions` (17.0/18.5) and h* (17/19) |
| I11 | Every N2 and N0 simulation preserves the net-R multiset (`sorted(sim) == sorted(observed)`), and therefore the loss count and the zero count |
| I12 | Recomputing the label from `p_values.json` and the v1 inputs alone gives the stored label |

## 10. Known contamination (disclosed before the run)

Known before this freeze, and not pretended unknown:
- v1 S1/S2/S3 values and iid p-values;
- the v1 decision `WEAK_CLUSTERING_EVIDENCE`;
- the 2020 loss episode (P1 rows 100–125, 2020-02-24 → 2020-03-23, about 20 sessions);
- monthly concentration;
- concurrency statistics, overlapping pair counts and interval-graph component counts;
- median holding periods, overall and by outcome;
- skipped-trade reasons;
- the loss ↔ stop-exit relationship.

Rules:
- N2 was designed because of these diagnostics.
- The N2 mechanics, h* rule and values, grid, N_SIM, RNG scheme, seed strings and decision rule are frozen here,
  before any N2 or N0 statistic is computed.
- h* is close to the 2020 episode length. This is a known risk (§13), not a tuning target.

**Pre-specified predictions** (hypotheses, not results; not altered after the run):
- **Prediction 1:** the N2 h* P1 S1 p-value is expected to be materially higher than the v1 iid result
  (`<1/20,000`), because the 2020 episode is roughly one holding-period-scale cluster.
- **Prediction 2:** P2 is expected to remain weak / non-significant.

## 11. Implementation boundary and tests

- **New files only:**
  - `backtest/loss_clustering_overlap.py` (pure functions);
  - `scripts/loss_clustering_overlap.py` (runner);
  - `tests/test_loss_clustering_overlap.py`;
  - `artifacts/loss_clustering_overlap/<run_id>/`;
  - a report under `docs/`.
- **Reused, not modified:** `backtest/loss_clustering.py`.
- **Tests (focused; the full repository suite is not run):**
  - block assignment and phase;
  - block order preserved inside blocks;
  - multiset, loss count and zero count preserved;
  - h = 1 cohorts;
  - single-block edge case (p = 1);
  - seed-string formats;
  - draw order (phase before permutation);
  - determinism;
  - p formatting (`<1/20,000`);
  - the decision rule across all five labels, plus the qualifier;
  - integrity failure forcing INVALID.
- **Synthetic calibration** (tests only, no real data):
  - on iid sequences the N2 rejection rate at 0.05 stays within 0.05 plus Monte Carlo slack;
  - planted dependence shorter than h is not over-rejected;
  - planted clustering longer than h is detected.
- **Run:** exactly one real-data run after the tests pass.

## 12. Artifacts and report

`artifacts/loss_clustering_overlap/loss-clustering-overlap-v1_<UTC>/` contains:

| File | Content |
|---|---|
| `config.json` | spec commit, source pins, h*, grid, N_SIM, seeds, environment, contamination, predictions, integrity, label, qualifier |
| `overlap_structure_P1.json`, `overlap_structure_P2.json` | §2 structure values |
| `blocks_P1_h17.csv`, `blocks_P2_h19.csv` | block membership at u = 0, for audit |
| `null_summary.json` | per (period, null, h): median, 2.5 %, 97.5 % for S1–S3 |
| `comparison.csv` | per period and statistic: observed, v1 iid, N0, N2 h*, N2 grid p-values |
| `p_values.json` | p-values used by the decision |
| `decision.json` | `k_P`, `v_P`, label, qualifier |
| `report.md` | run summary |

The written report:
- states the §3 guardrail verbatim;
- evaluates Predictions 1 and 2;
- uses the label wording of §3 only.

## 13. Limitations (frozen, reported with the result)

1. **No actual overlap-graph preservation.** Simulated sequences do not carry the real timestamps, overlaps or
   common-shock exposure.
2. **Duration ↔ outcome mismatch.** Losses exit faster (stops). Moving outcome blocks onto other slots breaks this
   link, and exit order itself is outcome-dependent.
3. **Outcome-dependent trade selection** (skips caused by capital, concurrency and an already-open symbol) is not
   modelled.
4. **Small sample and low power.** About n/blocks trades per block; few blocks at large h; the null distributions
   are discrete.
5. **h sensitivity.** h* (17/19) is near the 2020 episode length (about 20 sessions). The grid is descriptive
   only.
6. **Phase effects.** The random phase averages over block boundaries, but the S1 null distribution can be
   multimodal depending on whether the episode is split.
7. **"Consistent with" ≠ "explained by".** Zero significant metrics is absence of evidence under this null, not
   proof of a mechanism.

## 14. Amendments

None.
