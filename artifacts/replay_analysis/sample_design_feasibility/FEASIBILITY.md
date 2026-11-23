# REPLAY SAMPLE-DESIGN FEASIBILITY — NOT STRATEGY PERFORMANCE

Sample-design feasibility only. No replay was run and no data was fetched. A larger sample improves the precision of descriptive estimates; it does not improve any strategy.

- Report sha256 `a8d2b5031ebe7a40e2dc16dab0f57460f85751e9e3d22be18613dc6ddb506045`; selection seed `replay-sample-design-v1`
- Rules: full XNYS sessions from 2019-01-01; market time 17:00 America/New_York; horizon 10 sessions; next market date strictly after previous expiry session; boundary 2026-06-02 close (2026-06-02T20:00:00+00:00); >= 200 covered sessions before each date (history from 2018-01-02).

## A. Available range

- Earliest eligible date 2019-01-02; latest eligible date 2026-05-18 (expiry 2026-06-02T20:00:00+00:00); eligible dates 1839 of 1864 sessions (15 half days excluded as market dates).

## B. Non-overlapping capacity

- Maximum independent dates: **169** (greedy earliest-expiry (optimal)); upper bound sessions/(horizon+1) = 169; stratified-block algorithm maximum 169.
- Sensitivity (EMA-200 warm start 2018-10-17): maximum 174.

## C. Candidate designs

| target | feasible | selected | first | last | min gap | overlaps | boundary violations | missing ticker-dates | replays | est. exec h | spans overlapping robustness-v1 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 50 | YES | 50 | 2019-02-01 | 2026-04-20 | 17 | 0 | 0 | 0 | 1250 | 2.084 | 14 |
| 75 | YES | 75 | 2019-01-18 | 2026-05-06 | 12 | 0 | 0 | 0 | 1875 | 3.127 | 25 |
| 80 | YES | 80 | 2019-01-10 | 2026-04-30 | 12 | 0 | 0 | 0 | 2000 | 3.335 | 29 |
| 100 | YES | 100 | 2019-01-02 | 2026-05-08 | 11 | 0 | 0 | 0 | 2500 | 4.169 | 34 |
| 110 | YES | 110 | 2019-01-07 | 2026-05-14 | 11 | 0 | 0 | 0 | 2750 | 4.586 | 36 |
| 120 | YES | 120 | 2019-01-03 | 2026-05-18 | 11 | 0 | 0 | 0 | 3000 | 5.003 | 36 |
| 130 | YES | 130 | 2019-01-03 | 2026-05-15 | 11 | 0 | 0 | 0 | 3250 | 5.42 | 43 |
| 140 | YES | 140 | 2019-01-03 | 2026-05-15 | 11 | 0 | 0 | 0 | 3500 | 5.837 | 42 |
| 145 | YES | 145 | 2019-01-02 | 2026-05-14 | 11 | 0 | 0 | 0 | 3625 | 6.045 | 44 |

## Dates per year

| target | 2019 | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|---|---|
| 50 | 7 | 7 | 6 | 7 | 7 | 6 | 7 | 3 |
| 75 | 10 | 10 | 11 | 10 | 10 | 10 | 10 | 4 |
| 80 | 11 | 11 | 11 | 11 | 10 | 11 | 11 | 4 |
| 100 | 14 | 14 | 13 | 13 | 14 | 13 | 14 | 5 |
| 110 | 15 | 15 | 15 | 15 | 15 | 14 | 15 | 6 |
| 120 | 17 | 16 | 16 | 16 | 16 | 16 | 17 | 6 |
| 130 | 18 | 18 | 17 | 18 | 17 | 18 | 17 | 7 |
| 140 | 19 | 19 | 19 | 19 | 19 | 19 | 19 | 7 |
| 145 | 20 | 20 | 19 | 20 | 19 | 20 | 19 | 8 |
