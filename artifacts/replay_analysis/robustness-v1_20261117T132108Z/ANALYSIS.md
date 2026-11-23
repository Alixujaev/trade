# PIPELINE VALIDATION ANALYSIS — NOT STRATEGY PERFORMANCE

**Fixture outcome mechanics of the replay pipeline. Not a win rate, return, Sharpe, edge or any measure of strategy performance.**

Descriptive statistics of fixture outcome mechanics. TARGET_HIT share is NOT a win rate; ticker or regime differences are NOT an edge.

- Run: `robustness-v1_20261117T132108Z`; experiment `a79f82cb-e6bd-5f01-80a1-55536ae8b048`; manifest schema `replay-batch-manifest/1.1`; adjustment basis `split_adjusted_as_of_market_time`
- Report SHA-256: `ffd40737ab7f6f6ab13b8c6e9885ab4d1bf3b2491e36bff24d9e1c8ee2fa05be`; inner analyze() SHA-256: `d31720cba101cacf8cd2f20ef4cad2294e87e8bcdebcfecdc973547140536ec9`
- Journal: 1400 events, head `5cacf137f00a83cdc613be161f89e58fc0b0a11159e37fd60c2089daa95ba7bc`

## Input files (SHA-256, read-only)

- `manifest.json`: `90915a1770e8e4536c36b4908d1fdf74a6a386807b09007e3ecc9e0be0d867ca`
- `batch/semantic_result.json`: `4b5183dab53518ac2e988d308c5c420a780bacc1eca581a4bb7068786a1add6e`
- `batch/execution_metadata.json`: `180066c8539beea932b2b9aa5184015c270c9d3eeb334c72a9e2d0f4dffb675b`
- `batch/journal.jsonl`: `4478d13c6808d219459338367f89ca01be0f2c0e77f9820a4eff88dedd8be0f2`

## Overall outcome distribution

Denominator: n = 700 replays (all requested).

| classification | count | % of n |
|---|---|---|
| ERROR | 0 | 0.0 |
| INSUFFICIENT_DATA | 0 | 0.0 |
| MISSING_DATA | 0 | 0.0 |
| AMBIGUOUS | 2 | 0.3 |
| EXPIRED | 114 | 16.3 |
| INVALIDATED | 402 | 57.4 |
| TARGET_HIT | 182 | 26.0 |

Gap-open share of FINAL: 15.7 %; Case F (outcome-window split) replays: 1.

## Ticker breakdown

Denominator per row: that ticker's replays (n). Small-n flag: n < 10.

| ticker | n | AMBIGUOUS | EXPIRED | INVALIDATED | TARGET_HIT | % TARGET_HIT (of n) | % INVALIDATED (of n) | % EXPIRED (of n) |
|---|---|---|---|---|---|---|---|---|
| AAPL | 28 | 0 | 3 | 15 | 10 | 35.7 | 53.6 | 10.7 |
| ADBE | 28 | 0 | 6 | 18 | 4 | 14.3 | 64.3 | 21.4 |
| AMAT | 28 | 0 | 4 | 17 | 7 | 25.0 | 60.7 | 14.3 |
| AMD | 28 | 0 | 1 | 18 | 9 | 32.1 | 64.3 | 3.6 |
| AMZN | 28 | 0 | 5 | 16 | 7 | 25.0 | 57.1 | 17.9 |
| AVGO | 28 | 0 | 5 | 17 | 6 | 21.4 | 60.7 | 17.9 |
| COST | 28 | 0 | 9 | 13 | 6 | 21.4 | 46.4 | 32.1 |
| CRM | 28 | 0 | 5 | 19 | 4 | 14.3 | 67.9 | 17.9 |
| CSCO | 28 | 0 | 6 | 17 | 5 | 17.9 | 60.7 | 21.4 |
| GOOGL | 28 | 0 | 4 | 15 | 9 | 32.1 | 53.6 | 14.3 |
| INTC | 28 | 0 | 6 | 17 | 5 | 17.9 | 60.7 | 21.4 |
| JNJ | 28 | 0 | 1 | 16 | 11 | 39.3 | 57.1 | 3.6 |
| JPM | 28 | 0 | 4 | 12 | 12 | 42.9 | 42.9 | 14.3 |
| KO | 28 | 0 | 4 | 16 | 8 | 28.6 | 57.1 | 14.3 |
| META | 28 | 1 | 6 | 13 | 8 | 28.6 | 46.4 | 21.4 |
| MSFT | 28 | 0 | 5 | 17 | 6 | 21.4 | 60.7 | 17.9 |
| MU | 28 | 0 | 5 | 14 | 9 | 32.1 | 50.0 | 17.9 |
| NFLX | 28 | 0 | 6 | 17 | 5 | 17.9 | 60.7 | 21.4 |
| NVDA | 28 | 0 | 4 | 18 | 6 | 21.4 | 64.3 | 14.3 |
| ORCL | 28 | 0 | 8 | 16 | 4 | 14.3 | 57.1 | 28.6 |
| PEP | 28 | 1 | 6 | 15 | 6 | 21.4 | 53.6 | 21.4 |
| QCOM | 28 | 0 | 4 | 16 | 8 | 28.6 | 57.1 | 14.3 |
| TSLA | 28 | 0 | 2 | 17 | 9 | 32.1 | 60.7 | 7.1 |
| WMT | 28 | 0 | 1 | 18 | 9 | 32.1 | 64.3 | 3.6 |
| XOM | 28 | 0 | 4 | 15 | 9 | 32.1 | 53.6 | 14.3 |

### Ticker dispersion (descriptive)

| outcome | min % (tickers) | max % (tickers) | range pp | sd pp across tickers | binomial sd pp at pooled rate |
|---|---|---|---|---|---|
| TARGET_HIT | 14.3 (ADBE, CRM, ORCL) | 42.9 (JPM) | 28.6 | 7.8 | 8.3 |
| INVALIDATED | 42.9 (JPM) | 67.9 (CRM) | 25.0 | 6.1 | 9.3 |
| EXPIRED | 3.6 (AMD, JNJ, WMT) | 32.1 (COST) | 28.6 | 6.9 | 7.0 |

## Year breakdown

| year | n | AMBIGUOUS | EXPIRED | INVALIDATED | TARGET_HIT | % TARGET_HIT (of n) | % INVALIDATED (of n) | % EXPIRED (of n) |
|---|---|---|---|---|---|---|---|---|
| 2019 | 100 | 0 | 20 | 51 | 29 | 29.0 | 51.0 | 20.0 |
| 2020 | 100 | 0 | 43 | 31 | 26 | 26.0 | 31.0 | 43.0 |
| 2021 | 100 | 0 | 13 | 67 | 20 | 20.0 | 67.0 | 13.0 |
| 2022 | 100 | 0 | 15 | 68 | 17 | 17.0 | 68.0 | 15.0 |
| 2023 | 100 | 0 | 9 | 52 | 39 | 39.0 | 52.0 | 9.0 |
| 2024 | 100 | 0 | 10 | 57 | 33 | 33.0 | 57.0 | 10.0 |
| 2025 | 100 | 2 | 4 | 76 | 18 | 18.0 | 76.0 | 4.0 |

## Quarter breakdown

One session per quarter in this design: each quarter = one date x 25 tickers.

| quarter | n | AMBIGUOUS | EXPIRED | INVALIDATED | TARGET_HIT | % TARGET_HIT (of n) | % INVALIDATED (of n) | % EXPIRED (of n) |
|---|---|---|---|---|---|---|---|---|
| 2019Q1 | 25 | 0 | 11 | 10 | 4 | 16.0 | 40.0 | 44.0 |
| 2019Q2 | 25 | 0 | 2 | 11 | 12 | 48.0 | 44.0 | 8.0 |
| 2019Q3 | 25 | 0 | 1 | 22 | 2 | 8.0 | 88.0 | 4.0 |
| 2019Q4 | 25 | 0 | 6 | 8 | 11 | 44.0 | 32.0 | 24.0 |
| 2020Q1 | 25 | 0 | 21 | 2 | 2 | 8.0 | 8.0 | 84.0 |
| 2020Q2 | 25 | 0 | 5 | 9 | 11 | 44.0 | 36.0 | 20.0 |
| 2020Q3 | 25 | 0 | 5 | 16 | 4 | 16.0 | 64.0 | 20.0 |
| 2020Q4 | 25 | 0 | 12 | 4 | 9 | 36.0 | 16.0 | 48.0 |
| 2021Q1 | 25 | 0 | 0 | 18 | 7 | 28.0 | 72.0 | 0.0 |
| 2021Q2 | 25 | 0 | 0 | 21 | 4 | 16.0 | 84.0 | 0.0 |
| 2021Q3 | 25 | 0 | 13 | 4 | 8 | 32.0 | 16.0 | 52.0 |
| 2021Q4 | 25 | 0 | 0 | 24 | 1 | 4.0 | 96.0 | 0.0 |
| 2022Q1 | 25 | 0 | 5 | 15 | 5 | 20.0 | 60.0 | 20.0 |
| 2022Q2 | 25 | 0 | 1 | 15 | 9 | 36.0 | 60.0 | 4.0 |
| 2022Q3 | 25 | 0 | 1 | 22 | 2 | 8.0 | 88.0 | 4.0 |
| 2022Q4 | 25 | 0 | 8 | 16 | 1 | 4.0 | 64.0 | 32.0 |
| 2023Q1 | 25 | 0 | 1 | 17 | 7 | 28.0 | 68.0 | 4.0 |
| 2023Q2 | 25 | 0 | 5 | 3 | 17 | 68.0 | 12.0 | 20.0 |
| 2023Q3 | 25 | 0 | 2 | 12 | 11 | 44.0 | 48.0 | 8.0 |
| 2023Q4 | 25 | 0 | 1 | 20 | 4 | 16.0 | 80.0 | 4.0 |
| 2024Q1 | 25 | 0 | 3 | 14 | 8 | 32.0 | 56.0 | 12.0 |
| 2024Q2 | 25 | 0 | 3 | 18 | 4 | 16.0 | 72.0 | 12.0 |
| 2024Q3 | 25 | 0 | 3 | 5 | 17 | 68.0 | 20.0 | 12.0 |
| 2024Q4 | 25 | 0 | 1 | 20 | 4 | 16.0 | 80.0 | 4.0 |
| 2025Q1 | 25 | 0 | 1 | 21 | 3 | 12.0 | 84.0 | 4.0 |
| 2025Q2 | 25 | 1 | 0 | 23 | 1 | 4.0 | 92.0 | 0.0 |
| 2025Q3 | 25 | 0 | 2 | 13 | 10 | 40.0 | 52.0 | 8.0 |
| 2025Q4 | 25 | 1 | 1 | 19 | 4 | 16.0 | 76.0 | 4.0 |

## SPY regime breakdown

Regime = SPY TREND_REGIME in each verified snapshot (date-level label).

| regime | n | AMBIGUOUS | EXPIRED | INVALIDATED | TARGET_HIT | % TARGET_HIT (of n) | % INVALIDATED (of n) | % EXPIRED (of n) |
|---|---|---|---|---|---|---|---|---|
| BEARISH | 75 | 0 | 33 | 34 | 8 | 10.7 | 45.3 | 44.0 |
| BULLISH | 400 | 1 | 52 | 231 | 116 | 29.0 | 57.8 | 13.0 |
| NEUTRAL | 225 | 1 | 29 | 137 | 58 | 25.8 | 60.9 | 12.9 |

Dates per regime: BEARISH: 3; BULLISH: 16; NEUTRAL: 9

## Ticker x regime

Every cell is small (n = sessions with that regime); shown for completeness only.

| ticker | BEARISH n / TH / INV / EXP / AMB | BULLISH n / TH / INV / EXP / AMB | NEUTRAL n / TH / INV / EXP / AMB |
|---|---|---|---|
| AAPL | 3 / 1 / 1 / 1 / 0 | 16 / 5 / 9 / 2 / 0 | 9 / 4 / 5 / 0 / 0 |
| ADBE | 3 / 0 / 1 / 2 / 0 | 16 / 1 / 12 / 3 / 0 | 9 / 3 / 5 / 1 / 0 |
| AMAT | 3 / 1 / 1 / 1 / 0 | 16 / 4 / 10 / 2 / 0 | 9 / 2 / 6 / 1 / 0 |
| AMD | 3 / 0 / 2 / 1 / 0 | 16 / 5 / 11 / 0 / 0 | 9 / 4 / 5 / 0 / 0 |
| AMZN | 3 / 0 / 2 / 1 / 0 | 16 / 4 / 9 / 3 / 0 | 9 / 3 / 5 / 1 / 0 |
| AVGO | 3 / 0 / 1 / 2 / 0 | 16 / 5 / 10 / 1 / 0 | 9 / 1 / 6 / 2 / 0 |
| COST | 3 / 0 / 1 / 2 / 0 | 16 / 6 / 7 / 3 / 0 | 9 / 0 / 5 / 4 / 0 |
| CRM | 3 / 0 / 2 / 1 / 0 | 16 / 2 / 11 / 3 / 0 | 9 / 2 / 6 / 1 / 0 |
| CSCO | 3 / 1 / 1 / 1 / 0 | 16 / 3 / 10 / 3 / 0 | 9 / 1 / 6 / 2 / 0 |
| GOOGL | 3 / 0 / 1 / 2 / 0 | 16 / 3 / 11 / 2 / 0 | 9 / 6 / 3 / 0 / 0 |
| INTC | 3 / 0 / 2 / 1 / 0 | 16 / 4 / 9 / 3 / 0 | 9 / 1 / 6 / 2 / 0 |
| JNJ | 3 / 2 / 1 / 0 / 0 | 16 / 7 / 8 / 1 / 0 | 9 / 2 / 7 / 0 / 0 |
| JPM | 3 / 0 / 1 / 2 / 0 | 16 / 9 / 7 / 0 / 0 | 9 / 3 / 4 / 2 / 0 |
| KO | 3 / 0 / 1 / 2 / 0 | 16 / 5 / 10 / 1 / 0 | 9 / 3 / 5 / 1 / 0 |
| META | 3 / 0 / 2 / 1 / 0 | 16 / 4 / 8 / 3 / 1 | 9 / 4 / 3 / 2 / 0 |
| MSFT | 3 / 0 / 1 / 2 / 0 | 16 / 4 / 10 / 2 / 0 | 9 / 2 / 6 / 1 / 0 |
| MU | 3 / 1 / 1 / 1 / 0 | 16 / 5 / 7 / 4 / 0 | 9 / 3 / 6 / 0 / 0 |
| NFLX | 3 / 1 / 1 / 1 / 0 | 16 / 3 / 8 / 5 / 0 | 9 / 1 / 8 / 0 / 0 |
| NVDA | 3 / 0 / 2 / 1 / 0 | 16 / 2 / 12 / 2 / 0 | 9 / 4 / 4 / 1 / 0 |
| ORCL | 3 / 0 / 1 / 2 / 0 | 16 / 4 / 9 / 3 / 0 | 9 / 0 / 6 / 3 / 0 |
| PEP | 3 / 1 / 0 / 2 / 0 | 16 / 5 / 9 / 2 / 0 | 9 / 0 / 6 / 2 / 1 |
| QCOM | 3 / 0 / 2 / 1 / 0 | 16 / 7 / 7 / 2 / 0 | 9 / 1 / 7 / 1 / 0 |
| TSLA | 3 / 0 / 3 / 0 / 0 | 16 / 6 / 9 / 1 / 0 | 9 / 3 / 5 / 1 / 0 |
| WMT | 3 / 0 / 2 / 1 / 0 | 16 / 7 / 9 / 0 / 0 | 9 / 2 / 7 / 0 / 0 |
| XOM | 3 / 0 / 1 / 2 / 0 | 16 / 6 / 9 / 1 / 0 | 9 / 3 / 5 / 1 / 0 |

## AMBIGUOUS cases

### PEP — market time 2025-04-02T21:00:00.000000Z

- thesis_id `ecee11c4-00ce-5453-9680-9cce78170c4a`; direction LONG; expiry 2025-04-16T20:00:00.000000Z
- entry 149.1200; invalidation 146.5786; target 154.2029
- resolving session 2025-04-04: O 152.99 H 154.92 L 146.44 C 146.61
- target touched: True; invalidation touched: True; open beyond a level: False; earlier bar touched a level: False; consistent with rule: True
- resolver reason: target and invalidation both traded in one daily bar; order unknown

### META — market time 2025-12-09T22:00:00.000000Z

- thesis_id `bd1239f5-f55e-5459-995b-201c02ea12ac`; direction LONG; expiry 2025-12-23T21:00:00.000000Z
- entry 656.9600; invalidation 640.5504; target 689.7793
- resolving session 2025-12-12: O 649.8 H 711.0 L 638.61 C 644.23
- target touched: True; invalidation touched: True; open beyond a level: False; earlier bar touched a level: False; consistent with rule: True
- resolver reason: target and invalidation both traded in one daily bar; order unknown

## Mechanics / integrity audit

Overall: **PASS**; records 700 / expected 700; split guards PASS 1400 / 1400.

| check | count | status |
|---|---|---|
| duplicate_replay_ids | 0 | PASS |
| duplicate_ticker_market_time_keys | 0 | PASS |
| duplicate_ticker_date_keys | 0 | PASS |
| expected_keys_missing | 0 | PASS |
| unexpected_keys | 0 | PASS |
| missing_required_metadata | 0 | PASS |
| regime_missing_or_unknown | 0 | PASS |
| inconsistent_regime_dates | 0 | PASS |
| verification_failures | 0 | PASS |
| reference_or_hash_mismatches | 0 | PASS |
| split_normalization_anomalies | 0 | PASS |
| outcome_basis_anomalies | 0 | PASS |
| run_level_reference_errors | 0 | PASS |
