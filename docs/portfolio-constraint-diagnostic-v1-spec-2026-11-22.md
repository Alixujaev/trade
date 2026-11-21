# V1 breakout-retest: portfolio-constraint diagnostic, frozen definition (2026-11-22)

> **Status: FROZEN BEFORE ANY RUN.** No part of this diagnostic has been implemented or run when this document is
> written. Its LF-normalised SHA-256 is recorded in every run's `config.json`. Any later change is a new,
> separately dated document; this one is never edited after the run. Experiment ID:
> **`portfolio-constraint-v1`**.
>
> **This is a diagnostic, not an optimization.** It measures how much the existing portfolio-capacity constraints
> changed the observed baseline result. It never selects, tunes or recommends a portfolio configuration. No
> alternative max-position, risk or capital setting is tested; any such test needs its own, separately
> pre-registered document.

## 1. Research question

> How much does the observed baseline strategy performance change because of portfolio-capacity constraints,
> compared with a reference condition where cross-symbol portfolio-capacity constraints are removed?

The baseline is `docs/breakout-retest-baseline-spec-2026-11-19.md`, run `baseline-v1_20261119T203338Z`
(`artifacts/breakout_retest_baseline/baseline-v1_20261119T203338Z/`). That spec is the authority for every
strategy, data and cost item. This document adds no strategy rule.

## 2. Decision relevance

Repository facts from the baseline NET artifacts:

| Period | Signals | Executed | `symbol_already_open` | `insufficient_capital` | `portfolio_risk_cap` | `max_concurrent` | Risk below 1 % rule |
|---|---|---|---|---|---|---|---|
| P1 | 414 | 214 | 168 | 28 | 3 | 1 | 34 |
| P2 | 278 | 142 | 100 | 36 | 0 | 0 | 28 |

There are no `degenerate_setup` or `equity<=0` skips in either period.

Capacity constraints removed 32 (P1) and 36 (P2) signals. They also shrank 34 and 28 executed trades below the
1 % risk rule (`metrics.json` → `risk.n_trades_risk_below_rule`).

The diagnostic tells us whether the baseline's executed-trade NET R distribution is mainly a property of the
generated signals or is materially shaped by which signals the capacity constraints let through. Knowing this
comes before any strategy decision. It is not itself a strategy or portfolio decision.

## 3. Repository mechanics (verified 2026-11-22 at `4015a96`)

- **Signals.**
  - `strategy.breakout_retest.generate_breakout_retest_signals` runs on each ticker's full pinned frame.
  - `backtest.baseline_data.segment_symbol_data` keeps only signals entering on or after the segment's
    `entry_start`.
  - `load_segment` verifies each snapshot manifest against its pinned SHA-256 and refuses bars after the
    2026-06-02 boundary.
- **Candidates.**
  - `backtest.portfolio.build_candidates` precomputes each signal's full exit (`_simulate_fixed_exit`, since
    `exit_mode="fixed"`). It does this independently of capital, equity and other symbols.
  - A signal with `entry_price − stop_price ≤ 0` is returned separately as `SkippedEntry(..., "degenerate_setup")`.
  - Candidates are sorted by `(entry_ts, symbol)`.
- **Simulator.** `simulate_portfolio` walks the union session timeline. On each session it processes entries
  first (in candidate order), then samples concurrency, then processes exits.
- **Entry gate.** `_plan_entry` checks, in this order:
  1. `equity<=0`;
  2. `symbol_already_open`;
  3. `max_concurrent` (10);
  4. `degenerate_setup` (sizing risk ≤ 0 or zero shares);
  5. sizing at `risk_pct × realized equity`, with an equity cap;
  6. `portfolio_risk_cap` (open risk + new risk > 10 % of equity);
  7. a cash shrink (shares cut to free cash; zero shares → `insufficient_capital`).
- **Per-symbol lock.** `PortfolioConfig.one_position_per_symbol=True`.
  - A symbol leaves `open_by_symbol` only in the exit phase of its exit session. Because entries run before exits,
    a new entry on a position's exit session is blocked.
  - The single-symbol engine applies the same rule (`backtest/engine.py`: `next_available_index_pos =
    exit_index_pos + 1`).
- **Net R.** `backtest.baseline_report.build_trade_frame` sets `net_r = pnl / (shares × (entry_price −
  stop_price))`.
  - With proportional commission and slippage, `shares` cancels, so `net_r` does not depend on position size:
    `net_r = [(exit·(1−s) − entry·(1+s)) − c·(entry·(1+s) + exit·(1−s))] / (entry − stop)`, with c = s = 0.0005
    (NET).
- **Concurrency.** `session_frame` counts a trade as open on sessions `entry_k … exit_k` inclusive. This equals the
  engine's concurrency samples (`reconcile` → `concurrency_matches_engine`).
- **Bootstrap.** `baseline_report.r_stats(..., seed=SEED)` with `SEED = "breakout-retest-baseline-v1"` and
  `N_BOOT = 10,000` gives the percentile CI of the mean.
- **Signal identity.** `(symbol, entry_ts)` is unique within each period. The union of `trades.csv` and
  `skipped.csv` has 414 (P1) and 278 (P2) keys.

No contradiction with this design was found.

## 4. Condition A — constrained (the baseline)

A is the existing baseline exactly:
- `scripts.breakout_retest_baseline.run_segment(segment, FROZEN_DAY_UNIVERSE)`, NET cost;
- `PortfolioConfig(commission_pct=0.0005, slippage_pct=0.0005)` with every other field at its default;
- the existing per-symbol lock, `max_concurrent` (10), `portfolio_risk_cap` (10 %), the cash constraint and
  cash-driven resizing, and the existing costs, universe, P1/P2 windows and pinned snapshots.

A's executed set is the baseline `trades.csv`. A's dispositions come from the baseline `trades.csv` and
`skipped.csv`.

## 5. Condition C — capacity-free reference (primary)

**Per-symbol lock decision (frozen):** the per-symbol lock is an execution/engine rule, not a cross-symbol
capacity constraint. C **keeps** it.

**Input.** C's input is exactly the candidate list `build_candidates(symbols, cfg=PortfolioConfig(0.0005, 0.0005
NET))` from the same `symbols` used by A, plus that call's degenerate list.

**Rule.** For each symbol separately, take its candidates in `(entry_ts, symbol)` order:
- accept a candidate if no previously accepted C candidate of the same symbol has `exit_index_pos ≥ entry_index_pos`;
- otherwise mark it `symbol_lock`.

This reproduces the portfolio lock exactly, including the block on the exit session. Candidates of different
symbols never interact in C.

**Removed in C** (and only these):
- `max_concurrent`;
- `portfolio_risk_cap`;
- the cash constraint (`insufficient_capital`);
- cash-driven position resizing;
- the realized-equity gate `equity<=0`.

**Unchanged in C:**
- signals and signal order;
- entry, stop, target, exit index and exit price (the precomputed candidate);
- cost formula;
- per-symbol lock.

**Evaluation is in R-space only.** Each accepted C candidate's NET R is the share-independent `net_r` formula in §3
with the NET costs, i.e. one unit of planned risk per trade.
- C has no shares, no capital, no compounding, no leverage and no changed risk percentage.
- C's input `degenerate_setup` entries are reported as `degenerate_setup`.
- A `_plan_entry`-level `degenerate_setup` cannot arise in C, because C does no sizing. It is expected to be absent
  in A as well (see §2).

**Prohibited for C:** dollar equity, CAGR, real-world return, real-world drawdown, or any conversion of C into a
dollar result. C is not a tradable capital-constrained portfolio.

**Optional condition B (descriptive only).**
- B is every non-degenerate candidate with no per-symbol lock and no capacity constraints, in R-space.
- B never enters the decision, never selects a parameter, and never supports a portfolio recommendation.
- If B is implemented, it is reported in a separately headed descriptive table.

## 6. Held constant across A and C

- Strategy code and every default parameter (the baseline `PARAMETERS` and `config.json`).
- Entry timing, stop, target and the fixed exit model.
- The 25-ticker universe (`config.day_universe.FROZEN_DAY_UNIVERSE`).
- P1 = 2016-01-04 … 2022-12-30 (snapshot `stage_r_20261007T093410Z`). P2 = 2023-01-03 … 2026-06-02 (snapshot
  `stage_h_20261008T100604Z`). Both manifest SHA-256 values are as pinned in `backtest/baseline_data.PINS`.
- NET costs (commission 0.0005, slippage 0.0005) and the `net_r` formula.
- Candidate order and the per-symbol lock rule.

No threshold, parameter or definition in this document is chosen from observed C results.

## 7. Changed between A and C

Only the removal of `max_concurrent`, `portfolio_risk_cap`, the cash constraint, cash-driven resizing and the
`equity<=0` gate, with C evaluated in R-space. Nothing else.

## 8. Signal → disposition mapping

Output: one file `dispositions_<P>.csv` per period. It has one row per generated strategy signal in the period, with
key `(symbol, entry_ts)`, sorted by `(entry_ts, symbol)`.

**The candidate universe is exactly the set of keys in A executed trades ∪ A skipped signals.** Each key appears
once. Strategy non-signals (bars where the generator emitted nothing) never appear.

| Column | Values |
|---|---|
| `A_disposition` | `executed`, `symbol_already_open`, `max_concurrent`, `portfolio_risk_cap`, `insufficient_capital`, `equity<=0`, `degenerate_setup` |
| `C_disposition` | `executed`, `symbol_lock`, `degenerate_setup` |
| `A_capacity_skip` | true iff `A_disposition` ∈ {`max_concurrent`, `portfolio_risk_cap`, `insufficient_capital`, `equity<=0`} |
| `A_size_reduced` | for A-executed rows: `risk_pct_at_entry < 0.01 − 1e-9` (the existing baseline rule); empty otherwise |
| `entry_index_pos`, `exit_index_pos`, `entry_k`, `exit_k`, `exit_reason`, `r`, `net_r` | from the candidate. `net_r` uses the §3 formula; it is empty for `degenerate_setup` |

From this table the report derives, per period:
- the full 7 × 3 cross-tabulation of `A_disposition` × `C_disposition`;
- **executed in both**, **executed only in A** and **executed only in C**, each with its count, mean and median NET
  R;
- **skipped in A only because of capacity**: `A_capacity_skip` and `C_disposition = executed`;
- **capacity-skipped in A and lock-blocked in C** (a cascade case);
- **skipped because of the per-symbol lock** in A and/or C;
- **degenerate candidates**;
- the mean and median candidate NET R of all A capacity-skipped signals, whatever their C disposition
  (descriptive).

## 9. Metrics (P1 and P2 separately; NET)

**Primary.**
- `mean_net_R(A)` and `mean_net_R(C)`: the arithmetic mean of `net_r` over each condition's executed set.
- `Δ_P = mean_net_R(C) − mean_net_R(A)`, at full float precision, with no rounding before the decision.

**Secondary (A and C).**
- median NET R;
- NET win rate (`net_r > 0` share);
- profit factor in NET R (`r_stats`: Σ positive / |Σ negative|);
- total NET R;
- number of generated signals;
- number of degenerate setups;
- executed trade count;
- skipped count by reason;
- 95 % bootstrap CI of mean NET R via `baseline_report.r_stats(net_r)` with its default seed and N_BOOT. For A this
  reproduces the baseline `metrics.json["net_r"]` block exactly.

A's existing gross-based `win_rate` is reported unchanged next to its NET win rate.

**Δ uncertainty (descriptive only).**
- Compute a 95 % percentile interval from 10,000 independent resamples. In each resample, draw A's executed `net_r`
  with replacement and C's executed `net_r` with replacement, and take the difference of the means.
- RNG: `np.random.default_rng(int.from_bytes(sha256("portfolio-constraint-v1:<P>:delta").digest()[:8], "big"))`.
  All A indices are drawn first, then all C indices.
- **Why this is descriptive only:** A and C are not paired samples.
  - Their executed sets overlap heavily but not fully.
  - Because of the cascade (§12), membership in one set depends on the other set's earlier decisions.
  - The independent-resample interval ignores the shared trades and the dependence, so it is not a valid test of
    Δ = 0.
- **The interval never enters the decision**, and there is no "CI crosses zero" criterion.

**Portfolio diagnostics.**
- Session-level open positions for A and C on the segment's union timeline: a trade is open on `entry_k … exit_k`
  inclusive (§3). The output file is `concurrency_<P>.csv`.
- Maximum and mean (over all timeline sessions) open positions for A and C.
- The number of size-reduced trades in A (`risk.n_trades_risk_below_rule`).
- **C implied gross exposure — NON-TRADABLE / DESCRIPTIVE:**
  - per session, Σ over open C trades of `(0.01 × 100,000 / (entry_price − stop_price)) × entry_price`, divided by
    100,000;
  - span `entry_k … exit_k − 1`, as in the baseline exposure;
  - priced at entry, with no mark-to-market and no compounding;
  - reported as its maximum and mean only. It is never compared with capital to claim tradability.

**A only (existing dollar metrics, copied unchanged from the baseline `metrics.json`):** `total_return_pct`,
`cagr_pct`, `max_drawdown_pct`, `n_trades_risk_below_rule`.

**No dollar metric is computed for C.**

## 10. Integrity checks (all must be literally `true`, else INVALID)

**J1 — Pinned inputs.**
- Both snapshot manifests verify against `PINS` (via `load_segment`).
- The LF SHA-256 of every file under `artifacts/breakout_retest_baseline/baseline-v1_20261119T203338Z/` equals the
  value pinned in the runner.

**J2 — Frozen code.**
- The baseline `FROZEN_FILES` LF hashes equal the baseline `config.json["frozen_files_sha256_lf"]`.
- These files are byte-identical (LF) to the commit that adds this spec and clean in the working tree:
  `FROZEN_FILES` plus `backtest/exits.py`, `backtest/types.py`, `backtest/window.py`, `strategy/scoring.py`,
  `backtest/baseline_data.py`, `backtest/baseline_report.py`, `scripts/breakout_retest_baseline.py` and
  `config/day_universe.py`.
- The `PARAMETERS` values and the universe equal the baseline `config.json`.

**J3 — A reproduces the baseline.**
- `run_segment` is re-run in the same process.
- Its `trades.csv`, `equity.csv`, `skipped.csv` and `metrics.json` for P1/P2 × GROSS/NET (16 files) are written with
  the baseline writers (`_csv`, `_json`).
- Each written file has LF SHA-256 equal to the committed artifact. This is the established LF normalisation; no
  other equivalence is accepted.

**J4 — Universe and identity.**
- Per period, the key set `(symbol, entry_ts)` of the candidates plus degenerate entries equals the key set of
  `trades.csv` ∪ `skipped.csv`.
- Keys are unique, and every key has exactly one `A_disposition` and one `C_disposition`.
- The number of keys equals `Σ provenance["n_signals"]`.

**J5 — Net R and concurrency agree with the baseline.**
- For every A-executed trade, the candidate-level `net_r` (§3 formula) equals the baseline `net_r` within **absolute
  tolerance 1e-9**.
- A's recomputed session open positions equal the baseline `equity.csv["open_positions"]`.
- A's `r_stats(net_r)` equals the baseline `metrics.json["net_r"]`.

**J6 — C follows its frozen definition.**
- C is deterministic.
- Within each symbol, no two C-executed trades satisfy `entry_index_pos ≤ exit_index_pos` of an earlier accepted
  one. This includes the exit-session block.
- Every non-degenerate candidate not marked `symbol_lock` is executed.
- No C disposition other than `executed`, `symbol_lock` and `degenerate_setup` occurs.
- Every A `symbol_already_open` row is consistent with A's own executed set under the same lock rule.

**J7 — Separation and boundary.**
- Every entry lies inside its period window.
- P1 and P2 share no key.
- No bar, entry or exit is after 2026-06-02 (loader refusal plus an explicit check).

**J8 — Network.** Sockets are blocked for the whole production run.

**J9 — Determinism.** Two independent production passes give byte-identical artifacts and the same label.

**J10 — Decision recomputation.** The label recomputed from `comparison.json` alone equals the recorded label.

## 11. Decision rule (frozen; m = 0.10 R)

`Δ_P` is computed for P ∈ {P1, P2} on NET R. A "sign flip" in P means `mean_net_R(A) × mean_net_R(C) < 0`. Zero is
never a flip.

The rules are applied in this order; the first match wins:

1. **`INVALID_CONSTRAINT_DIAGNOSTIC`**: any of J1–J10 is not literally `true`, or either condition has zero
   executed trades in a period.
2. **`EDGE_SIGN_DEPENDS_ON_CONSTRAINTS`**: a sign flip in P1 or P2.
3. **`CONSTRAINTS_MATERIALLY_SHIFT_RESULTS`**: `|Δ_P| ≥ 0.10` in P1 or P2.
4. **`CONSTRAINTS_NOT_MATERIAL`**: `|Δ_P| < 0.10` in both P1 and P2, and no sign flip.

The threshold is exactly 0.10 R. No other threshold, no CI criterion and no GROSS result enters the decision.
Secondary metrics, B and the Δ interval are descriptive only.

## 12. Interpretation guardrails

**Allowed conclusions:**
- The existing portfolio-capacity constraints did, or did not, materially shift the observed executed-trade NET R
  distribution under the frozen 0.10 R threshold.
- Descriptively, the capacity-skipped signals had a given NET R profile compared with the executed ones.

**Not allowed:**
- C is real tradable performance, or C can be converted into a dollar return, CAGR or drawdown.
- C is a better portfolio, or another max-position, risk or capital configuration should be adopted.
- The strategy has more or less "true edge" solely because C differs from A.
- Skipped signals are necessarily better or worse than executed signals beyond the measured descriptive evidence.

**The cascade problem.**
- Removing capacity constraints changes which later signals can be accepted.
- A signal capacity-skipped in A does not lock its symbol in A, but the same signal executed in C does lock it. So a
  later same-symbol signal can be executed in A and lock-blocked in C, or the reverse.
- A and C are therefore not one trade set with two labels. Their difference mixes:
  - the direct effect (capacity-skipped signals added back);
  - the indirect effect (changed lock availability).
- The §8 cross-tabulation separates these descriptively. It does not identify causal effects.

## 13. Known limitations (stated in advance)

1. A and C are not fully paired, because capacity constraints change later availability.
2. C is not tradable with the same capital assumptions.
3. The diagnostic does not establish causality for strategy edge.
4. P2 is not blind out-of-sample; it was already seen in the baseline, next-open and loss-clustering reports.
5. Capacity skips are few (32 in P1, 36 in P2), so power is limited, and a small Δ is not evidence of no effect.
6. The Δ interval is descriptive and mis-specified as a test, because the sets overlap and are dependent (§9).
7. R-space treats every C trade as one unit of risk. A's 34/28 size-reduced trades have smaller dollar weight in A's
   dollar results, so the R comparison does not describe A's dollar outcome.
8. No drawdown or path comparison is made between A and C.
9. Only NET is used in the decision; GROSS appears only in the J3 reproduction.
10. B, if implemented, is descriptive only and cannot influence the decision.

## 14. Implementation boundary (for the later implementation step; nothing exists yet)

- New pure module `backtest/portfolio_constraint.py`:
  - share-independent `net_r`;
  - the C lock rule;
  - disposition mapping;
  - concurrency and implied exposure;
  - Δ statistics;
  - `decide`.
- New runner `scripts/portfolio_constraint_diagnostic.py`:
  - imports the baseline path unchanged;
  - accepts only `--out` and `--run-id`;
  - creates the run directory with `exist_ok=False` (no overwrite);
  - blocks sockets.
- New tests `tests/test_portfolio_constraint.py`. These focused tests are run alone; the full suite is never run.
- No existing file is modified.
- Artifacts go to `artifacts/portfolio_constraint_diagnostic/portfolio-constraint-v1_<UTC>/`:
  - `config.json`;
  - `dispositions_P1.csv`, `dispositions_P2.csv`;
  - `concurrency_P1.csv`, `concurrency_P2.csv`;
  - `comparison.json`;
  - `integrity.json`;
  - `decision.json`.

**Tests required before any real-data run**, each on synthetic candidates or stubs (no real data):
- signal preservation;
- mapping completeness and uniqueness;
- skip classification;
- no lookahead (C uses only precomputed candidates and never reads the future for acceptance);
- parameters, data and costs unchanged;
- P1/P2 separation;
- A reproduces the baseline (plumbing via stubs);
- C follows §5, including the exit-session lock and the absence of capacity skips;
- the share-independence of `net_r`;
- reproducibility;
- the decision precedence, including the zero-sign and exact-threshold edges.

## 15. Report (sections fixed in advance)

1. Run identity and integrity (J1–J10).
2. Disposition cross-tabulation per period.
3. Primary table: mean NET R of A and C, Δ, and label.
4. Secondary metrics.
5. Descriptive Δ interval, with the non-pairing caveat.
6. Concurrency and C implied exposure (NON-TRADABLE).
7. A dollar metrics, copied from the baseline.
8. Optional B (descriptive).
9. Interpretation within §12.
10. Limitations (§13).
11. A single next research decision.

The production run is executed exactly once after the implementation is committed. There is no rerun loop and no
change of method after seeing results.
