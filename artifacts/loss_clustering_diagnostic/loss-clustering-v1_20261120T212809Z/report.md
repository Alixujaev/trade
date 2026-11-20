# Loss Clustering Diagnostic v1 run `loss-clustering-v1_20261120T212809Z`

Spec `docs/loss-clustering-diagnostic-v1-spec-2026-11-21.md` (commit `dd6cc31`). Machine summary; the interpreted report is `docs/loss-clustering-diagnostic-v1-report-<date>.md`.

**Frozen decision: `WEAK_CLUSTERING_EVIDENCE`**

| Period | Statistic | Observed | IID median | IID 95% | Tail share | p <= 0.05 |
|---|---|---|---|---|---|---|
| P1 | S1 (primary) | 26 | 7 | [5, 13] | <1/20,000 | yes |
| P1 | S2 (primary) | 7 | 4 | [1, 8] | 0.10950 | no |
| P1 | S3 (primary) | 20 | 15 | [13, 18] | 0.00025 | yes |
| P1 | n_runs_ge3 | 13 | 15 | [10, 20] | 0.81945 | — |
| P1 | n_runs_ge10 | 1 | 0 | [0, 1] | 0.16845 | — |
| P1 | worst_rolling20_mean_net_r | -1.0248917222499994 | -0.3004 | [-0.7327, 0.00513] | 0.00020 | — |
| P2 | S1 (primary) | 9 | 6 | [4, 11] | 0.10155 | no |
| P2 | S2 (primary) | 4 | 2 | [0, 5] | 0.11790 | no |
| P2 | S3 (primary) | 15 | 14 | [11, 17] | 0.32975 | no |
| P2 | n_runs_ge3 | 9 | 8 | [4, 13] | 0.45630 | — |
| P2 | n_runs_ge10 | 0 | 0 | [0, 1] | 1.00000 | — |
| P2 | worst_rolling20_mean_net_r | -0.2858261005000006 | -0.139 | [-0.5857, 0.1941] | 0.27605 | — |
