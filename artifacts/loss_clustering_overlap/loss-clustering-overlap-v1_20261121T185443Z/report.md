# Local-dependence calendar-block null run `loss-clustering-overlap-v1_20261121T185443Z`

Spec `docs/loss-clustering-overlap-v1-spec-2026-11-21.md` (commit `7387af8`). Machine summary; the interpreted report goes to `docs/`.

**Frozen decision: `CLUSTERING_CONSISTENT_WITH_LOCAL_DEPENDENCE_NULL`** (qualifier `H_SENSITIVE`, descriptive only)

Interpretation guardrail: N2 tests whether loss clustering extends beyond local, holding-period-scale calendar dependence. It does not preserve the actual position-overlap graph, the common market-shock exposure of simultaneous positions, the duration-outcome relationship or the trade-selection mechanism. CLUSTERING_CONSISTENT_WITH_LOCAL_DEPENDENCE_NULL means the observed clustering is consistent with the local-dependence null; it does not mean overlap was proven to cause the clustering. CLUSTERING_EXCEEDS_LOCAL_DEPENDENCE_NULL means the clustering is not explained by the local-dependence null; it is not a causal explanation.

| Period | Statistic | Observed | v1 iid p | N0 p | N2 h* | N2 h* p | p <= 0.05 |
|---|---|---|---|---|---|---|---|
| P1 | S1 | 26 | <1/20,000 | <1/20,000 | 17 | 0.15395 | no |
| P1 | S2 | 7 | 0.10950 | 0.05560 | 17 | 0.29095 | no |
| P1 | S3 | 20 | 0.00025 | 0.00025 | 17 | 0.81610 | no |
| P2 | S1 | 9 | 0.10155 | 0.08595 | 19 | 0.33785 | no |
| P2 | S2 | 4 | 0.11790 | 0.06675 | 19 | 0.35640 | no |
| P2 | S3 | 15 | 0.32975 | 0.28535 | 19 | 0.53145 | no |

Sensitivity grid (descriptive only, never changes the label):

| Period | Statistic | h=1 | h=5 | h=10 | h=21 | h=42 | h=63 |
|---|---|---|---|---|---|---|---|
| P1 | S1 | 0.00015 | 0.00290 | 0.02860 | 0.27065 | 0.59745 | 0.73455 |
| P1 | S2 | 0.19610 | 0.33190 | 0.28695 | 0.37005 | 0.45550 | 0.47485 |
| P1 | S3 | 0.00515 | 0.05690 | 0.28465 | 0.85455 | 0.92525 | 0.94705 |
| P2 | S1 | 0.09775 | 0.15545 | 0.25645 | 0.34225 | 0.47150 | 0.61000 |
| P2 | S2 | 0.08490 | 0.16425 | 0.26895 | 0.37065 | 0.48625 | 0.50000 |
| P2 | S3 | 0.31775 | 0.38570 | 0.47145 | 0.51805 | 0.57715 | 0.58735 |

Pre-specified predictions (evaluated in the written report): Prediction 1: the N2 h* P1 S1 p-value is expected to be materially higher than the v1 iid result (<1/20,000), because the 2020 episode is roughly one holding-period-scale cluster. Prediction 2: P2 is expected to remain weak / non-significant.
