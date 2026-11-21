# Local-Dependence Calendar-Block Null (`loss-clustering-overlap-v1`) — report (2026-11-21)

Run `loss-clustering-overlap-v1_20261121T185443Z`
(`artifacts/loss_clustering_overlap/loss-clustering-overlap-v1_20261121T185443Z/`, 10 files). Frozen spec
`docs/loss-clustering-overlap-v1-spec-2026-11-21.md` (commit `7387af8`, LF SHA-256
`f32a92ea2a31ce21ed680126a9065a3c3b925dbc48596b8d67868acc4ff39804`, no amendments). Code commit at run time
`f71cb0c`. This was the first and only production run. Every number below is taken from the run artifacts
(`config.json`, `decision.json`, `p_values.json`, `comparison.csv`, `null_summary.json`,
`overlap_structure_P{1,2}.json`).

The experiment ID keeps "overlap" for historical reasons only. The null tested is a **local-dependence
calendar-block null**; it does not preserve the actual position-overlap graph.

## 1. Research question

> Is the observed S1–S3 loss clustering still observed under a null that preserves the observed net-R pool and
> the local outcome dependence inside a pre-specified holding-period calendar horizon, while randomizing the
> order of those local blocks?

## 2. Run identity and integrity

- HEAD at run time `f71cb0cb9cc2ca9b7b12229e69ff5821f96a659d`; created `2026-11-21T18:55:19Z`.
- Sources (LF SHA-256 equal to the pins):
  - baseline `artifacts/breakout_retest_baseline/baseline-v1_20261119T203338Z/` (`P1/NET/trades.csv`,
    `P1/NET/metrics.json`, `P2/NET/trades.csv`, `P2/NET/metrics.json`, `config.json`);
  - v1 `artifacts/loss_clustering_diagnostic/loss-clustering-v1_20261120T212809Z/` (`config.json`,
    `comparison.json`, `iid_benchmark.json`, `streaks.json`, `sequence_P1.csv`, `sequence_P2.csv`).
- `N_SIM = 20,000` for every (period, null, h). PCG64 with the frozen SHA-256 seed strings; phase drawn before the
  permutation.

| Check | Result |
|---|---|
| I1 source, v1 artifact and spec hashes | PASS |
| I2 frozen paths unchanged since `7387af8`, no untracked artifacts | PASS |
| I3 25-ticker universe, trade set equals v1 | PASS |
| I4 P1/P2 membership and exit order | PASS |
| I5 no exit after 2026-06-02 | PASS |
| I6 sockets blocked in both passes | PASS |
| I7 two passes byte-identical, equal decision | PASS |
| I8 observed S1–S3 equal v1; v1 iid recomputation equals the v1 artifacts | PASS |
| I9 slot table unchanged | PASS |
| I10 structure pinned (pairs 964/529, max open 10/8, components 3/6, median hold 17.0/18.5, h* 17/19) | PASS |
| I11 net-R multiset preserved in every N2 and N0 simulation (both passes) | PASS |
| I12 label recomputed from `p_values.json` | PASS |

`integrity_ok = true`.

## 3. Facts: observed statistics (unchanged from v1)

| Period | n | Losses (rate) | S1 | S2 | S3 | h* |
|---|---|---|---|---|---|---|
| P1 | 214 | 114 (0.533) | 26 | 7 | 20 | 17 |
| P2 | 142 | 69 (0.486) | 9 | 4 | 15 | 19 |

## 4. Statistical result: N2 at h* (primary)

p = #{sim ≥ observed} / 20,000. Null median and [2.5 %, 97.5 %] in brackets.

| Period | Statistic | Observed | N2 null median [95 %] | N2 p | p ≤ 0.05 |
|---|---|---|---|---|---|
| P1 | S1 | 26 | 22 [14, 30] | 0.15395 | no |
| P1 | S2 | 7 | 6 [3, 8] | 0.29095 | no |
| P1 | S3 | 20 | 20 [17, 20] | 0.81610 | no |
| P2 | S1 | 9 | 8 [5, 13] | 0.33785 | no |
| P2 | S2 | 4 | 3 [1, 5] | 0.35640 | no |
| P2 | S3 | 15 | 15 [13, 17] | 0.53145 | no |

- `k_P1 = 0`, `k_P2 = 0`.
- `v_P1 = 2` (S1, S3), `v_P2 = 0` (v1 iid, read from the v1 artifacts).
- No p-value is in the near-threshold band [0.0454, 0.0546].
- P1 S3 = 20 is the maximum possible value of a 20-trade window; the N2 null reaches it in most simulations.

## 5. References: v1 iid and N0 slot permutation

| Period | Statistic | v1 iid p | N0 p | N0 median [95 %] |
|---|---|---|---|---|
| P1 | S1 | <1/20,000 | <1/20,000 | 7 [5, 12] |
| P1 | S2 | 0.10950 | 0.05560 | 4 [1, 7] |
| P1 | S3 | 0.00025 | 0.00025 | 15 [14, 17] |
| P2 | S1 | 0.10155 | 0.08595 | 6 [4, 10] |
| P2 | S2 | 0.11790 | 0.06675 | 2 [0, 4] |
| P2 | S3 | 0.32975 | 0.28535 | 14 [12, 16] |

N0 (fixed loss count) agrees closely with the v1 iid benchmark, as expected: S1–S3 see only the exit-ordered loss
sequence, so a slot permutation carries no local dependence. The difference between N0 and N2 shows the
difference between their assumptions; it is not proof of a mechanism.

## 6. Sensitivity grid (descriptive only; never changes the label)

N2 p-values:

| Period | Statistic | h=1 | h=5 | h=10 | h*=17/19 | h=21 | h=42 | h=63 |
|---|---|---|---|---|---|---|---|---|
| P1 | S1 | 0.00015 | 0.00290 | 0.02860 | 0.15395 | 0.27065 | 0.59745 | 0.73455 |
| P1 | S2 | 0.19610 | 0.33190 | 0.28695 | 0.29095 | 0.37005 | 0.45550 | 0.47485 |
| P1 | S3 | 0.00515 | 0.05690 | 0.28465 | 0.81610 | 0.85455 | 0.92525 | 0.94705 |
| P2 | S1 | 0.09775 | 0.15545 | 0.25645 | 0.33785 | 0.34225 | 0.47150 | 0.61000 |
| P2 | S2 | 0.08490 | 0.16425 | 0.26895 | 0.35640 | 0.37065 | 0.48625 | 0.50000 |
| P2 | S3 | 0.31775 | 0.38570 | 0.47145 | 0.53145 | 0.51805 | 0.57715 | 0.58735 |

Grid labels (same rule with each grid h in place of h*):
- h = 1, 5, 10: `WEAK_EVIDENCE_BEYOND_LOCAL_DEPENDENCE`;
- h = 21, 42, 63: `CLUSTERING_CONSISTENT_WITH_LOCAL_DEPENDENCE_NULL`.

Qualifier: **`H_SENSITIVE`**.
- The P1 signal survives short horizons: S1 p ≤ 0.05 up to h = 10, S3 up to h = 1.
- It disappears from h = 17 onward.
- P2 has no p ≤ 0.05 at any h.

## 7. Pre-specified predictions

- **Prediction 1** (N2 h* P1 S1 p materially higher than the v1 iid `<1/20,000`): **confirmed**. It rose to 0.15395.
- **Prediction 2** (P2 remains weak / non-significant): **confirmed**. P2 has 0 hits at h* and at every grid h.

Both predictions were written before the run (spec §10). Their confirmation means the result was largely
foreseeable from the known 2020 episode length relative to h*. It adds little independent information beyond
that.

## 8. Final frozen decision

**`CLUSTERING_CONSISTENT_WITH_LOCAL_DEPENDENCE_NULL`** (qualifier `H_SENSITIVE`, descriptive only).

The rule (spec §8):
- `k_P1 = k_P2 = 0` at h*;
- `v_P1 = 2 ≥ 1`;
- integrity is literally `true`.

## 9. Interpretation (within the guardrail)

- The observed clustering is consistent with a null in which outcomes depend on each other only within about one
  holding period of exit-calendar time (17/19 sessions).
- The v1 iid signal in P1 (S1, S3) does not survive this null. It does survive nulls with shorter dependence
  horizons (h ≤ 10 sessions).
- So P1's clustering is concentrated at a scale of roughly two to four weeks, consistent with the single 2020
  episode found in v1.
- There is no evidence of clustering beyond the holding-period horizon in either period.

## 10. What this does NOT establish

- It does not establish that the actual position overlap caused the clustering. The overlap graph is not
  preserved.
- It does not establish that a common market shock caused it. Common exposure is not modelled.
- It does not establish execution causality.
- It does not establish regime causality.
- It is not evidence that clustering is absent. "Consistent with" is absence of evidence under this null, not a
  mechanism.

## 11. Limitations

1. **Small sample, low power.** P1 has 214 trades and P2 has 142. At h* there are few blocks, and the null
   distributions are discrete; S3 sits at its ceiling of 20 in P1.
2. **h sensitivity.** The label changes between h = 10 and h = 17 (`H_SENSITIVE`). h* (17/19) is close to the
   2020 episode length (about 20 sessions), as disclosed before the run.
3. **Phase effects.** Whether the 2020 episode is split across blocks depends on the random phase. This drives the
   wide P1 S1 null interval [14, 30].
4. **Duration ↔ outcome mismatch.** Stops exit faster than targets. Moving blocks onto other slots breaks this
   link.
5. **Skipped-trade selection.** Outcome-dependent selection (capital, concurrency, symbol already open) is not
   modelled.
6. **Overlap graph not preserved** in the simulated output.
7. **Multiple comparisons / grid.** There are 3 statistics × 2 periods, and no multiplicity correction was
   applied. The grid is descriptive; reading the grid's short-h hits as a finding would be post-hoc.
8. **P2 is not blind out-of-sample.** P2 was already seen in the baseline, next-open and v1 reports.

## 12. Single next research decision

The question this line of research asked is answered: under this null there is no evidence of loss clustering
beyond roughly one holding period, and P1's iid-level clustering is concentrated in one short episode.

The single decision left is a **research-direction decision**: whether to close the loss-clustering line and
record that no clustering beyond about one holding period was found. This would be a documentation step, with no
new null and no strategy change.
