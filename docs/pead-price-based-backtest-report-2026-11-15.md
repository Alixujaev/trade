# PEAD-P price-based post-earnings drift: backtest report

| Field | Value |
|---|---|
| Date | 2026-11-15 |
| Specification | `docs/pead-price-based-spec-2026-11-15.md` (frozen; LF SHA-256 `493c1015c21d50b92beea87e45a8e3c5ae05810ea470b0bf90d30dee8b34c3b4`), followed without change |
| Implementation | `backtest/pead_price.py` (SHA-256 `35992c042e494deb5dedd1ba8cd7c36a41017b8c38cb56eca8e5d0984e52b71a`), tests `tests/test_pead_price.py` |
| Command | `python -m backtest.pead_price run --out artifacts/pead_price/run` (one run; network refused) |
| Run outputs | `artifacts/pead_price/run/`: `summary.json`, `event_table.csv`, `signals.csv`, `event_results.csv`, `exclusions.csv` |
| Repository | `feature/day-trading-research` at `fc9cb7e`, uncommitted working tree |
| **Decision** | **FAIL** |

---

## 1. Dataset audit

### Pinned inputs (verified before any price loader was called)

| Input | SHA-256 | Check |
|---|---|---|
| `artifacts/pead_events/item202_count/events.csv` (1,100 rows) | `f6163efa72f71d712e5d9f33049c83cc45d3c27337af40329f07326bb455a184` | matches spec |
| `data/oos_cache/edgar/edgar_A/manifest.json` | `21b35ee421a184050c0454d019d89f3961958a52f090b6c9bcc3a94e6a08063d` | matches spec |
| Every EDGAR body read (index pages, EX-99 exhibits) | re-hashed against `requests.jsonl` on read | all matched |
| Event table built from EDGAR only (`event_table.csv`) | `7ffed4eb251b6911a183a28e2fdbea18daf4dda71fcc8f86c85fd75a4deb12f1` | logged **before** prices were loaded; built twice, identical |

### Price snapshots (via the existing verified loaders)

| Snapshot | ID | Manifest SHA-256 | Tree SHA-256 | Sessions | Missing bars |
|---|---|---|---|---|---|
| Stage R | `stage_r_20261007T093410Z` | `aefef19d48b80f842bae3c61cc439b9a2a44082189e28733d5ab25a1735006bd` | `c5d786359adef89f86156c97aab6d579e2e54f5b22fe3161ed1d4ce76dc54590` | 2016-01-04..2022-12-30 | 0 |
| Stage H | `stage_h_20261008T100604Z` | `eff959594658303c9aafeb81d18a159b742071821a4fe081e462691455be4a34` | `8a51463b335f0f4e2acf776bd4fdfb36ca07cf52eb2d5878f3f0251d328c5556` | 2021-01-04..2026-06-02 | 0 |

### Event counts and exclusions (every exclusion has a recorded reason; `exclusions.csv`, `signals.csv`)

| Stage | Reason | Excluded | Remaining |
|---|---|---|---|
| Raw Item 2.02 8-Ks | | | **1,100** |
| F1 | `NOT_EARNINGS` | 55 | **1,045** |
| F2 | `CLOSE_PAIR` (later event < 45 days after last retained) | 9 | **1,036** |
| F3 | `INTRADAY` (accepted 09:30–16:00 ET on a session) | 4 | **1,032** (qualified before prices) |
| F6 | `PAST_END` (exit session after 2026-06-02) | 7 | 1,025 |
| F4 | `NO_HISTORY` (fewer than 61 prior sessions; early 2016) | 24 | 1,001 |
| F5 | `SIGMA_THIN` (< 50 valid σ sessions) | 0 | 1,001 |
| F7 | `MISSING_BAR` | 0 | 1,001 events with a valid z |
| Signal | `BELOW_THRESHOLD` (z < 2.0) | 680 | — |
| **Qualifying signals (E+, z ≥ 2.0)** | | | **321** |

- E+ by snapshot: **212 Stage R**, **109 Stage H** (snapshot chosen by exit session ≤ 2022-12-30 → R).
- **Quarter clusters: G = 41** (calendar quarters of `s*` among E+). This was logged before any outcome was
  computed; it is ≥ 20, so the sample is adequate.
- z among the 1,001 valid events: median −0.11, p25 −2.59, p75 2.83, p95 8.21, min −18.2, max 21.2.
- 23 of 321 E+ events used the pooled per-ticker baseline because their ticker-year cell had fewer than 60 windows:
  - 12 are 2026 events, because the data end on 2026-06-02;
  - 8 are 2018 events with cells of 38–59 windows;
  - 2 are 2016 events;
  - 1 is a 2023 event (JNJ, 56 windows).

**Implementation note (no rule change).** The spec needs a reaction session `s'` for every F1-passing event, so that
it can exclude it from other events' σ windows and from the baseline. It defines `s*` only for non-intraday events.
For the 5 intraday F1 events (4 excluded by F3, 1 by F2), `s'` was taken as the filing's own session `d`.

## 2. Strategy results (event level; D = net AR20 − ticker-year baseline)

| Statistic | 0 bps (diag.) | **5 bps (primary)** | 10 bps (stress) |
|---|---|---|---|
| n | 321 | **321** | 321 |
| Mean D (Δ̂) | +0.400% | **+0.298%** | +0.195% |
| Median D | +0.093% | **−0.008%** | −0.108% |
| SD of D | 7.94% | **7.93%** | 7.92% |
| Clustered SE (CR1, G = 41) | 0.400% | **0.400%** | 0.399% |
| t₀.₉₅ with 40 df | 1.6839 | 1.6839 | 1.6839 |
| One-sided 95% lower bound | −0.274% | **−0.376%** | −0.477% |
| MDE_80 = 2.487·SE (diagnostic) | 0.996% | **0.995%** | 0.993% |

For comparison, the mean net AR20 before subtracting the baseline is +1.31% at 5 bps. The ticker-year baseline
absorbs about 1.0 percentage point: these stocks beat SPY on ordinary non-event windows too, which is the survivorship
channel the spec anticipated.

### C1–C6 (5 bps unless stated)

| # | Criterion | Value | Threshold | Result |
|---|---|---|---|---|
| N | Sample adequacy | G = 41 | ≥ 20 | **PASS** |
| C1 | `LB(Δ) > 0` | −0.376% | > 0 | **FAIL** |
| C2 | `Δ̂ ≥ δ_min` | +0.298% | ≥ 0.50% | **FAIL** |
| C3 | `Δ̂` at 10 bps ≥ 0 | +0.195% | ≥ 0 | PASS |
| C4 | Mean D without the 5 largest D | −0.199% | > 0 | **FAIL** |
| C5 | Mean D without the top-ΣD ticker (QCOM, ΣD = +0.678) | +0.090% | > 0 | PASS |
| C6 | Δ̂ > 0 in Stage R **and** Stage H | R −0.283% (n 212), H +1.427% (n 109) | both > 0 | **FAIL** |

## 3. Robustness (reported as specified; no subset search)

**Without the 5 largest D values:** mean −0.199%. The removed events are:

| Ticker | `s*` | z | D (5 bps) |
|---|---|---|---|
| INTC | 2026-04-24 | 6.24 | +37.9% |
| MU | 2025-12-18 | 2.61 | +35.6% |
| NVDA | 2017-05-10 | 8.35 | +28.7% |
| MU | 2019-06-26 | 6.71 | +28.4% |
| WMT | 2020-02-18 | 2.29 | +27.7% |

**Without QCOM** (the ticker with the largest ΣD): mean +0.090%.

**By snapshot (5 bps):**

| Subsample | n | G | Mean D | Median D | CR1 SE | LB95 |
|---|---|---|---|---|---|---|
| Stage R (exit ≤ 2022-12-30) | 212 | 27 | −0.283% | −0.470% | 0.372% | −0.917% |
| Stage H | 109 | 15 | +1.427% | +0.307% | 0.875% | −0.115% |

**Ticker-level contribution (5 bps; n, mean D, ΣD):**

| Ticker | n | mean D | ΣD | | Ticker | n | mean D | ΣD |
|---|---|---|---|---|---|---|---|---|
| QCOM | 13 | +5.21% | +0.678 | | PEP | 10 | −0.27% | −0.027 |
| AMD | 12 | +5.25% | +0.630 | | AAPL | 17 | −0.38% | −0.064 |
| TSLA | 8 | +5.14% | +0.411 | | MSFT | 18 | −0.54% | −0.097 |
| MU | 11 | +3.26% | +0.358 | | ORCL | 15 | −0.66% | −0.100 |
| INTC | 10 | +3.00% | +0.300 | | GOOGL | 18 | −0.71% | −0.128 |
| CSCO | 18 | +1.35% | +0.243 | | AMZN | 14 | −0.95% | −0.133 |
| ADBE | 11 | +1.54% | +0.170 | | META | 18 | −1.10% | −0.198 |
| KO | 10 | +1.50% | +0.150 | | NFLX | 15 | −1.64% | −0.246 |
| JPM | 9 | +1.23% | +0.110 | | AVGO | 13 | −2.14% | −0.278 |
| JNJ | 11 | +0.56% | +0.062 | | COST | 12 | −2.33% | −0.280 |
| XOM | 4 | +1.30% | +0.052 | | CRM | 15 | −1.96% | −0.295 |
| NVDA | 13 | +0.25% | +0.033 | | AMAT | 8 | −4.79% | −0.383 |
| WMT | 18 | −0.08% | −0.014 | | | | | |

12 tickers have a positive mean D and 13 a negative one.

**Quarter-level distribution:**
- 41 quarters, with 2–13 events each.
- The quarter mean D is positive in 23 and ≤ 0 in 18.
- Worst quarters: 2026Q1 −4.17% (n 7), 2025Q3 −4.05% (n 6), 2021Q4 −3.80% (n 10).
- Best quarters: 2026Q2 +11.97% (n 5), 2025Q4 +5.82% (n 7), 2020Q2 +4.44% (n 2).

**By year (mean D, n):**

| Year | 2016 | 2017 | 2018 | 2019 | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Mean D | +0.75% | −0.60% | +0.04% | −1.00% | +1.29% | −1.61% | −0.28% | +0.48% | +1.61% | +2.25% | +2.55% |
| n | 27 | 33 | 31 | 36 | 25 | 29 | 33 | 39 | 34 | 22 | 12 |

**Momentum diagnostic (not gated):**
- D was regressed on 12-1 momentum (n = 294 events with 252 sessions of history, G = 38).
- Slope −0.0051, CR1 SE 0.0145, t −0.35.
- No relationship is detectable.

## 4. Trading diagnostics (never replace C1–C6)

**Event level (5 bps):**

| Measure | Win rate | Avg winner | Avg loser |
|---|---|---|---|
| D > 0 | 49.5% (159 / 321) | +5.74% | −5.04% |
| Net AR20 vs SPY > 0 | 52.6% | +6.16% | −4.08% |
| Net stock return > 0 | 59.5% | +7.49% | −5.14% |

**Portfolio** (spec §10: w = 10% per open E+ window, engine fills, cash 0%; Stage R and Stage H simulated
separately and not chained):

| | Stage R 2016-04-14..2022-12-19 (212 events) | Stage H 2022-12-12..2026-06-02 (109 events) |
|---|---|---|
| Total return / CAGR (5 bps) | +33.2% / 4.38% | +56.9% / 13.95% |
| Sharpe (5 bps) | 0.60 | 1.83 |
| Max drawdown (5 bps) | 12.8% | 5.0% |
| Same at 10 bps (TR / Sharpe / MDD) | +30.3% / 0.56 / 12.8% | +55.2% / 1.79 / 5.1% |
| B2 SPY buy-and-hold, same segment (TR / Sharpe / MDD) | +99.5% / 0.67 / 32.1% | +98.8% / 1.42 / 18.3% |
| B1 EW-25 buy-and-hold, same segment (TR / Sharpe / MDD) | +339.3% / 0.89 / 50.4% | +305.8% / 1.88 / 24.8% |
| Concurrent positions (mean / max) | 2.5 / 9 | 2.5 / 8 |
| Exposure (mean / max) | 25.2% / 90.1% | 25.2% / 80.6% |
| Buys cut by cash (λ < 1) | 0 | 0 |
| Engine trades | 1,268 | 662 |

The portfolio is invested about 25% of the time on average.
- Its returns and drawdowns are not comparable one-for-one with fully invested benchmarks.
- Per the spec, sizing does not enter the decision.

## 5. Decision

### **FAIL**

Sample adequacy passes (G = 41 ≥ 20). C1, C2, C4 and C6 fail; C3 and C5 pass.

- **C1:** the mean event abnormal return of +0.30% at 5 bps is not distinguishable from zero. The lower bound is
  −0.38%, against a minimum detectable effect of about 1.0%.
- **C2:** the point estimate is below the 0.50% economic threshold.
- **C4:** the effect depends on a handful of very large winners.
- **C6:** it is not stable across snapshots: negative in 2016–2022 (Stage R), positive in 2023–2026 (Stage H).

The positive Stage H result and the Stage H portfolio Sharpe do not change the decision.

### Validation evidence

**Pre-price checks:**
- Pin checks passed.
- The count chain 1,100 → 1,045 → 1,036 → 1,032 was asserted before prices.
- The event table was built twice from EDGAR only (identical) and hashed before loading prices.

**Gate and determinism:**
- G was logged before any outcome was computed.
- The full price stage, including the portfolio, ran twice in process with identical results (canonical SHA-256
  `fd42e43107df0e72ef6271cd3ca82fcecc876713f0df6fde0bc993ab96961a8c`).

**Output file hashes (from `summary.json`):**
- `event_results.csv` `b675f473…`
- `signals.csv` `39354ec7…`
- `exclusions.csv` `0b3e12dc…`

**Tests:**
- `tests/test_pead_price.py`: 29 passed, on synthetic data only.
- Coverage: the timing rules, CLOSE_PAIR, the σ window and the 50-observation minimum, the z threshold, next-open
  entry and 20-session exit, both split/dividend orders and the ex-date boundaries, the R/H boundary, look-ahead
  invariance under truncation and perturbation, the t quantile, the CR1 SE, the decision table, the portfolio
  diagnostic and determinism.

### Limitations
- **Release time:** EDGAR acceptance time is used as the release time. A release during market hours that was filed
  after 16:00 is treated as after-close.
- **Universe:** the 25 names were picked with hindsight. The ticker-year baseline removes about 1 percentage point of
  ordinary outperformance but cannot remove selection on later success.
- **Signal:** there is no EPS surprise, and returns are adjusted only for the market (β = 1, no sector adjustment).
- **Fills:** there is no spread or opening-auction model, so open fills after earnings are optimistic. This favours
  the strategy, and it still failed.
- **Data gaps and selection:**
  - AVGO has no events before 2018-06.
  - CLOSE_PAIR keeps pre-announcements in 9 pairs.
  - 24 early-2016 events lack σ history.
- **Prior exposure:** the 2016–2026 price paths were already known from other studies, so this is pseudo-out-of-sample.
- **Power:** a FAIL on C1 means no effect of about 1.0% or more per event was detected. It does not prove that no
  drift exists.
- **Shariah:** nothing has been screened.
