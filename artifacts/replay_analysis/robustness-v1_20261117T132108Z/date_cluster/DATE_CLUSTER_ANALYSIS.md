# DATE-CLUSTERED SAMPLE-SIZE ANALYSIS — NOT STRATEGY PERFORMANCE

**Research-design statistics of fixture replay outcome shares. Not a win rate, return, edge, or any measure of strategy performance or profitability.**

- Run `robustness-v1_20261117T132108Z`; semantic_result sha256 `4b5183dab53518ac2e988d308c5c420a780bacc1eca581a4bb7068786a1add6e`; manifest `90915a1770e8e4536c36b4908d1fdf74a6a386807b09007e3ecc9e0be0d867ca`
- Report sha256 `2c845e8f4ce7a9d348bfd8dd7d385621291f40c4a71803d3962779075ca21620`; seed 20261117; reps 10000

## Sampling unit

Cluster = date. 28 dates x tickers per date [25] = 700 replays; same ticker set every date: True. uncertainty from resampling whole dates only; tickers within a date never resampled independently.

## Date-level statistics (shares in %, one value per date)

| metric | denominator | pooled | mean | sd | min | q25 | median | q75 | max |
|---|---|---|---|---|---|---|---|---|---|
| TARGET_HIT_SHARE | TARGET_HIT / all replays in the sampled dates | 26.0 | 26.0 | 18.1 | 4.0 | 15.0 | 18.0 | 37.0 | 68.0 |
| INVALIDATED_SHARE | INVALIDATED / all replays in the sampled dates | 57.4 | 57.4 | 26.5 | 8.0 | 39.0 | 62.0 | 80.0 | 96.0 |
| TARGET_VS_INVALIDATED | TARGET_HIT / (TARGET_HIT + INVALIDATED) in the sampled dates; EXPIRED, AMBIGUOUS and non-final replays excluded | 31.2 | 33.5 | 23.5 | 4.0 | 16.5 | 28.3 | 50.5 | 85.0 |

## Observed 28-date bootstrap 95% CI (date-level, percentile)

| metric | estimate | CI95 | half-width pp | boot SE pp |
|---|---|---|---|---|
| TARGET_HIT_SHARE | 26.0 | 19.7 – 32.9 | 6.6 | 3.4 |
| INVALIDATED_SHARE | 57.4 | 47.6 – 66.9 | 9.6 | 4.9 |
| TARGET_VS_INVALIDATED | 31.2 | 23.5 – 39.9 | 8.2 | 4.2 |

## Sample-size sensitivity (95% CI half-width, pp)

Rows with kind EXTRAPOLATED_SIMULATION are simulations: those dates do not exist in the dataset.

| dates | kind | TARGET_HIT_SHARE boot / normal | INVALIDATED_SHARE boot / normal | TARGET_VS_INVALIDATED boot / normal |
|---|---|---|---|---|
| 10 | SUBSAMPLE_RESAMPLED_FROM_OBSERVED | 11.0 / 11.2 | 16.2 / 16.4 | 14.0 / 14.1 |
| 15 | SUBSAMPLE_RESAMPLED_FROM_OBSERVED | 8.8 / 9.1 | 13.2 / 13.4 | 11.2 / 11.5 |
| 20 | SUBSAMPLE_RESAMPLED_FROM_OBSERVED | 7.9 / 7.9 | 11.4 / 11.6 | 9.9 / 10.0 |
| 25 | SUBSAMPLE_RESAMPLED_FROM_OBSERVED | 7.0 / 7.1 | 10.2 / 10.4 | 8.8 / 8.9 |
| 28 | OBSERVED_DATES_RESAMPLED | 6.6 / 6.7 | 9.9 / 9.8 | 8.4 / 8.4 |
| 35 | EXTRAPOLATED_SIMULATION | 5.8 / 6.0 | 8.5 / 8.8 | 7.3 / 7.6 |
| 50 | EXTRAPOLATED_SIMULATION | 4.9 / 5.0 | 7.2 / 7.4 | 6.2 / 6.3 |
| 75 | EXTRAPOLATED_SIMULATION | 4.0 / 4.1 | 5.8 / 6.0 | 5.1 / 5.2 |
| 100 | EXTRAPOLATED_SIMULATION | 3.5 / 3.5 | 5.1 / 5.2 | 4.5 / 4.5 |

## Dates needed for ±5 pp (normal approximation)

| metric | between-date sd | point | range (sd q10–q90) | range (sd q2.5–q97.5) | if iid (n replays) |
|---|---|---|---|---|---|
| TARGET_HIT_SHARE | 18.1 pp | 51 | 33–66 | 26–75 | 296 |
| INVALIDATED_SHARE | 26.5 pp | 109 | 79–131 | 66–145 | 376 |
| TARGET_VS_INVALIDATED | 22.8 pp | 80 | 52–105 | 41–119 | 330 |

## Date dependence (ICC(1), one-way ANOVA on binary outcome indicators)

| cluster | outcome | ICC | ICC boot CI95 | design effect | effective n | variance ratio | chi2 p |
|---|---|---|---|---|---|---|---|
| date | TARGET_HIT | 0.134 | 0.055 – 0.209 | 4.22 | 166 | 4.24 | 0 |
| date | INVALIDATED | 0.255 | 0.140 – 0.350 | 7.13 | 98 | 7.20 | 0 |
| date | EXPIRED | 0.253 | 0.078 – 0.406 | 7.08 | 99 | 7.15 | 0 |
| ticker | TARGET_HIT | -0.003 | — | 0.92 | 761 | 0.92 | 0.57 |
| ticker | INVALIDATED | -0.020 | — | 0.45 | 1558 | 0.45 | 0.99 |
| ticker | EXPIRED | 0.001 | — | 1.03 | 682 | 1.03 | 0.42 |
