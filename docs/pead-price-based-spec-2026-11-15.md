# PEAD-P: price-based post-earnings drift. Frozen specification

| Field | Value |
|---|---|
| Date | 2026-11-15 |
| Status | **SPEC-READY**. Written before any price, return or z-score was computed for any earnings event. No backtest code exists |
| Scope | One strategy, one parameter set. No variants, no optimisation, no forward test |
| Supersedes | §3b–§10 of `docs/pead-research-design-2026-11-15.md` for this study only. SW-A is not reopened |
| Labels | **FACT** = verified in the repo. **PROPOSED** = not derivable from existing project design; fixed a priori here and needs owner sign-off **before any price is read**. A change after that point makes this a different study |

**Research question.** After an earnings release with a large positive, market-adjusted price reaction, does the
stock earn a positive abnormal return over the next 20 sessions? The abnormal return is measured net of costs and
relative to SPY and to the same stock's own non-event baseline.

This is **not** EPS-surprise PEAD. No EPS, consensus or newswire data exists in the repository, and none is used.

---

## Pinned inputs (FACT)

| Input | Identity |
|---|---|
| Raw Item 2.02 event list (1,100 rows) | `artifacts/pead_events/item202_count/events.csv`, SHA-256 `f6163efa72f71d712e5d9f33049c83cc45d3c27337af40329f07326bb455a184` |
| EDGAR snapshot (submissions, index pages, EX-99 exhibits) | `data/oos_cache/edgar/edgar_A/`, `manifest.json` SHA-256 `21b35ee421a184050c0454d019d89f3961958a52f090b6c9bcc3a94e6a08063d`, `status.json` complete, 0 failures |
| Prices: P1 | Stage R via `backtest/v2/data.py::load_stage_r`, sessions 2016-01-04..2022-12-30 |
| Prices: P2 | Stage H via `backtest/v2/data.py::load_stage_h`, sessions 2021-01-04..2026-06-02 |
| Split / dividend arrays | `MarketData.q` (split ratio at ex-date session) and `MarketData.d` (dividend at ex-date session) from the same loaders |
| Cost levels | `backtest/v2/run.py::COSTS` = 0 / 5 / 10 bps per side |

The study reads nothing else. There is no network access and no new data.

---

## 1. Universe

- The frozen 25 symbols of `config/day_universe.py::FROZEN_DAY_UNIVERSE`, unchanged. SPY is the market and benchmark
  series only; it is never traded.
- **AVGO** has no EDGAR events before 2018-06-07. The CIK of Broadcom's pre-2018 entity is not mapped, and no further
  acquisition is allowed. AVGO therefore contributes events from 2018-06 onwards only. This is disclosed and not
  repaired.

## 2. Event definition

An **event** is one row of the pinned raw list that passes the classification rule in §3. The row is an 8-K whose
`items` field contains `2.02`, with a `filingDate` in 2016-01-01..2026-06-02.

- **Event time `T_acc`:** the "Accepted" timestamp on the filing's EDGAR index page, in US Eastern time
  (`parse.parse_index(...)["accepted_et"]`).
  - It agrees with the submissions `acceptanceDateTime` (UTC) at a +4h / +5h offset for all 1,100 rows (FACT).
- **Event date `d`:** the calendar date of `T_acc` in Eastern time. `filingDate` is not used, because EDGAR moves
  filings accepted after 17:30 ET to the next business day.

## 3. Event filtering

The filters are applied in this order. Each exclusion is counted under the label shown.

| # | Filter | Label | Data needed |
|---|---|---|---|
| F1 | **Earnings classification.** Build the text of all `EX-99*` exhibits of the filing with `parse.html_to_text` and concatenate it. Keep the event iff the text matches at least one **EPS pattern** `per (diluted )?share` \| `\bEPS\b` \| `diluted` **and** at least one **results pattern** `(first\|second\|third\|fourth\|1st\|2nd\|3rd\|4th)[- ]quarter` \| `\bQ[1-4]\b` \| `fiscal (year\|quarter)` \| `results` (all case-insensitive). No EX-99 exhibit means the event is excluded | `NOT_EARNINGS` | EDGAR only |
| F2 | **Same-symbol close pairs.** Process each symbol's F1-passing events in `T_acc` order. An event whose `d` is less than 45 calendar days after the `d` of the symbol's **last retained** event is excluded. The earlier event is retained and the later one excluded | `CLOSE_PAIR` | EDGAR only |
| F3 | **Intraday acceptance.** `d` is a trading session and 09:30 ≤ `T_acc` < 16:00 ET | `INTRADAY` | EDGAR + session calendar |
| F4 | **History.** `s*` (§4) must have at least 61 prior sessions in its snapshot | `NO_HISTORY` | session calendar |
| F5 | **σ window.** Fewer than 50 valid sessions remain after §6's exclusions | `SIGMA_THIN` | prices before `s*` |
| F6 | **Window inside data.** The exit session `s*+21` must exist in the event's snapshot (§13) | `PAST_END` | session calendar |
| F7 | **Missing bar.** A missing open at entry or exit, or a missing close at `s*−1` / `s*`, for the stock or SPY | `MISSING_BAR` | prices |

**Expected counts before prices (FACT, from the 2026-11-15 inspection):**
- F1 keeps 1,045 of 1,100. It removes, for example, 43 TSLA delivery reports, 2 TSLA employee emails, 4 XOM February
  reserve releases, and NVDA / AMD preliminary-results and guidance filings.
- F2 excludes the later event of 9 pairs: AAPL 2019-01-29, AMD 2018-02-27, CRM 2018-04-02, GOOGL 2023-04-25,
  INTC 2021-01-21, JNJ 2019-10-23, JNJ 2023-08-30, JNJ 2024-05-01, XOM 2016-03-08. **1,045 → 1,036.**
- F3 drops 4 further events (COST 2016-05-26, 2017-03-03, 2022-03-04, 2022-09-23). The fifth intraday event,
  XOM 2016-03-08, was already excluded by F2. **1,036 → 1,032.**
- That leaves **1,032 events before any price is read.** The F4–F7 counts are reported by the run.
- These counts were recomputed on 2026-11-15 from the pinned EDGAR snapshot only. The figures 1,027 / 1,023 belonged
  to the superseded drop-both rule and do not apply to this rule.

**Known consequence of the retain-earlier rule (disclosed, not corrected):**
- In some pairs the earlier filing is a pre-announcement or warning, and the later one is the scheduled release.
  Examples are AAPL 2019-01-02 vs 2019-01-29 and INTC 2021-01-14 vs 2021-01-21.
- In those pairs the retained event is the pre-announcement.
- The rule uses no price information. It affects 9 of 1,036 events.

## 4. Release-time assumption (PROPOSED)

The actual release time is **not available**. EDGAR records only `T_acc`. In the inspection sample, times quoted in the
press releases were conference-call times, not release times. This study therefore assumes:

> **A1.** The earnings information became public no later than `T_acc`, and the first regular session that fully
> reflects it is the reaction session `s*` defined below.

| Case | Rule |
|---|---|
| `d` is a session and `T_acc` < 09:30 ET | `s* = d` (BMO) |
| `d` is a session and `T_acc` ≥ 16:00 ET | `s* =` the next session (AMC) |
| `d` is not a session (weekend or holiday) | `s* =` the next session |
| `d` is a session and 09:30 ≤ `T_acc` < 16:00 | excluded (F3) |

**Why A1 cannot cause look-ahead:** the entry is at `Open(s*+1)`, which is always after `T_acc`. A wrong A1 can only
put the measured reaction on the wrong day, which adds noise to z or selects the session after the reaction. It never
fills a trade before the information was filed.

**Observed support (not proof):**
- Of the 1,045 F1 events, 801 were accepted at or after 16:00 ET, 239 before 09:30, and only 5 during the session.
- In the sample, after-close acceptances clustered at 16:01–16:30.
- This is consistent with filings submitted minutes after the release.

**Known failure mode:** a release made during market hours and filed after 16:00 is classed as AMC. Its reaction then
falls partly on `d`, not on `s*`. This is unmeasurable with current data and is disclosed in §14.

## 5. Entry timing

- **Signal time:** the close of `s*`, using only data up to that close.
- **Entry:** buy at the raw **open of `s*+1`**. This is the frozen engine convention: decide at the close, fill at the
  next open.
- There is no same-session fill and no trade before `Close(s*)`.

## 6. Abnormal-return calculation

**Daily total return (signal).**
- `r_j(k) = TR_j(k)/TR_j(k−1) − 1`, where `TR` is `backtest/v2/data.py::tr_index` (series B, frozen §3.4).
- This applies to stock `i` and to SPY alike.
- A single-session ratio is not affected by the multi-session carry defect in §3.4.

**Daily abnormal return:**
`AR_i(k) = r_i(k) − r_SPY(k)` (market-adjusted, β = 1).

**Reaction z-score:**
```
σ_i(e) = sample std (ddof=1) of AR_i(k), k ∈ [s*−61, s*−2],
         excluding any k within [s'−1, s'+1] of the reaction session s' of any OTHER F1-passing event of symbol i
         (≥ 50 valid k required, else F5)
z(e)   = AR_i(s*) / σ_i(e)
```

**Holding-window return (outcome), by explicit share accounting (protocol v2 §11.2).**
Buy one share at `O(a)`, with entry `a = s*+1` and exit `b = s*+21`:
```
R_j(a,b) = [ O_j(b)·Π_{v∈(a,b]} q_j(v)  +  Σ_{u∈(a,b]} d_j(u)·Π_{v∈(a,u)} q_j(v) ] / O_j(a) − 1
```
- `O` is the raw open.
- Dividends are held as cash and not reinvested.
- The split carry uses splits **before** the dividend's ex-date. This is the correction in
  `docs/sw-a-independent-review-2026-11-03.md` §3.3.2.

**Event abnormal return, net of costs at side cost `c`:**
```
AR20(e; c) = (1 + R_i(a,b))·(1 − c)/(1 + c) − 1  −  R_SPY(a,b)
```
SPY is a benchmark and is not charged costs.

**Symbol-year baseline `P_{i,y}` (removes each stock's ordinary outperformance, i.e. the survivorship channel):**
- `P_{i,y}` is the gross mean of `R_i(t,t+20) − R_SPY(t,t+20)` over every session `t` that meets all of these:
  - `t` is in calendar year `y`;
  - `t` lies between symbol i's first and last F1-passing `s*`;
  - `t+20` lies in the same snapshot as `t`;
  - `[t−1, t+20]` does not intersect `[s'−1, s'+21]` for any F1-passing event `s'` of symbol `i`.
- If a cell has fewer than 60 windows, the symbol's pooled all-years baseline is used, and that event is counted
  `POOLED_BASELINE`.
- The baseline excludes only earnings windows (F1-passing events). Other Item 2.02 filings, such as TSLA delivery
  reports, stay in the baseline exactly as they stay inside event windows (intention-to-treat on both sides).
- The ticker-year baseline is an evaluation metric only and is not used for signal generation, entry timing, exit
  timing, or position sizing.

**Event statistic:**
`D(e; c) = AR20(e; c) − P_{i, year(a)}`

## 7. Signal threshold

- **Selected events E+:** events with `z(e) ≥ 2.0`.
- Threshold `z0 = 2.0` is **PROPOSED**. It is carried over unchanged from `docs/pead-research-design-2026-11-15.md` §3b
  (SW-A), where it was set a priori, not selected from data. No other threshold is computed or reported.
- Long only. Negative reactions are not traded and not reported.

## 8. Holding period

`H = 20` sessions, from `Open(s*+1)` to `Open(s*+21)`. **PROPOSED**:
- It is carried over from SW-A §4 (about one month, below the ≈ 63-session gap between quarterly reports).
- It is not data-derived.

## 9. Exit

- Sell the whole position at the raw **open of `s*+21`**.
- No stop, target, trailing exit, early exit or collision exit (intention-to-treat).
  - The next scheduled report is about 63 sessions away.
  - Non-earnings Item 2.02 filings inside the window are part of the treatment.

## 10. Position sizing

**Primary statistic: event level, size-free.** The decision in §16 uses equal-weighted event statistics, so sizing
does not affect PASS or FAIL.

**Portfolio simulation (diagnostic only).**
- **Sizing, PROPOSED:** each E+ event targets **w = 10% of equity** at `Open(s*+1)`, through
  `backtest/v2/engine.py::simulate_targets`.
- At each decision close, the target set is all E+ events whose holding window is open. Held names are reset to `w`
  under the engine convention.
- The engine caps buys at available cash. A buy cut by cash is recorded; it is never levered.
- Cash earns 0%.
- **Why w = 10% is PROPOSED:** it is not derivable from project design. It is set so that a typical peak earnings
  season of several overlapping E+ events stays roughly fully invested without leverage. The decision does not
  depend on it.
- No margin, short sale, options, futures or leverage.

## 11. Benchmark

| Role | Definition |
|---|---|
| **Primary (event level)** | SPY over the identical `[a, b]` window, inside `AR20`, **plus** the symbol-year baseline `P_{i,y}`, inside `D` |
| Portfolio diagnostic | B2 = SPY buy-and-hold (`backtest/v2/run.py::run_family("B2")`), as used for SW-F and RSI(2) |
| Secondary diagnostic | B1 = equal-weight 25 buy-and-hold. It shares the hindsight bias |

## 12. Transaction costs

- `c` = 5 bps per side (primary) and 10 bps (stress), from `COSTS`. The stock leg pays a round trip, about 0.10% at
  5 bps. 0 bps is reported only.
- **No spread or open-auction model exists.** Entries at the first open after an earnings reaction face wider spreads
  than normal, and the raw open is not the auction print. Both biases favour the strategy and are disclosed.

## 13. Look-ahead protection

| Risk | Control |
|---|---|
| Event table built with knowledge of returns | The event table (F1–F3, `s*`, `T_acc`) is built from EDGAR data only and written once. Its SHA-256 is recorded **before any price loader is called**. The run refuses a different hash |
| Signal using future data | `z` uses `AR ≤ s*` and `σ` uses `[s*−61, s*−2]`. Test: truncate prices at `Close(s*)` and perturb every later bar; `z`, E+ membership and entry must not change |
| Fill before information | Entry at `Open(s*+1)`, which is after `T_acc` by construction (§4) |
| Corporate actions | Raw prices plus `q`/`d` effective by date, with explicit share accounting. Unit tests cover dividend-then-split and split-then-dividend inside one window |
| Stage R/H splice (CSCO 2021-01-04 cell) | No splice. An event or baseline window uses **Stage R iff its exit session ≤ 2022-12-30**, otherwise Stage H. Stage H starts 2021-01-04, so every Stage H window has its 61-session history |
| F2 close pairs | Retaining the earlier event and excluding the later one uses only filings up to the excluded event's own `T_acc`. No later information is used. 9 events, counted |
| Baseline uses the full event table | The baseline is a measurement control, not a tradable signal |
| Researcher knowledge of 2016–2026 prices | Disclosed. At best pseudo-out-of-sample |

**Determinism:** two in-process runs must produce identical event tables, `z`, `D` and decisions.

## 14. Survivorship-bias limitation

- The 25 names were chosen in 2026 as present-day mega-caps, i.e. survivors and winners. There are no delisted or
  failed names, and no point-in-time universe exists.
- A long-only event study on these names inherits their realised outperformance versus SPY.
- `P_{i,y}` removes each symbol's average non-event outperformance in the same year. This is the main mechanical
  channel. It does **not** remove:
  - selection on the future success of the companies themselves, e.g. events of firms that later became winners;
  - momentum, because positive reactions coincide with strong trends. 12-1 momentum is reported as a diagnostic
    only (§15).
- **A PASS is never described as survivorship-free or as evidence for the broad market.**
- **Other disclosed limits:**
  - market-adjusted β = 1, so there is no factor model;
  - sector news is not removed (7 semiconductor names);
  - AVGO has no events before 2018-06;
  - release time is a proxy (§4);
  - there is no spread model;
  - no Shariah screening has been done. The research result says nothing about permissibility (see
    `docs/pead-research-design-2026-11-15.md` §9).

## 15. Statistical evaluation

**Sample:**
- All E+ events with entry from 2016 to 2026-06, after F1–F7.
- Pooled over P1 (Stage R) and P2 (Stage H) as one confirmatory test. There is no development holdout, and nothing is
  tuned.

**Estimand:**
`Δ = E[D(e; 5 bps) | e ∈ E+]`, estimated by the sample mean `Δ̂`.

**Inference (one method, frozen):**
- **Clusters:** calendar quarter of `s*`, defined from the frozen event table before prices are read. `G` is the
  number of non-empty clusters.
- **Standard error:**
  - `SE² = G/(G−1) · Σ_g (Σ_{e∈g} (D_e − Δ̂))² / n²` (CR1, cluster-robust SE of a mean);
  - `LB = Δ̂ − t_{0.95, G−1} · SE` (one-sided 95%).
- The baseline's own estimation error is ignored. Each cell averages about 150 overlapping windows. This is
  disclosed.

**Sample adequacy (gate).** The only sample requirement is **`G ≥ 20`** non-empty calendar-quarter clusters of
reaction sessions `s*` among the E+ events. `G` is counted before any outcome `D` is computed. With `G < 20`, the
result is INCONCLUSIVE. No computed `n_min` is required.

**DEFF and Δ_A are not sufficiently pre-specified by the existing project evidence and are therefore not used as
hard acceptance-gate parameters.**
- The SW-A documents use `DEFF = 1` only as an illustrative lower bound (consistency audit lines 489–492).
- They use `Δ_A = 1.5%` only as an illustrative `ASSUMPTION` (independent review line 550).
- `Δ_A` is listed as open owner decision O12 (review line 783).
- No value is assigned to either here.

**Optional diagnostic: minimum detectable effect (never affects PASS/FAIL).** After the run, report:
```
MDE_80 = 2.487 · SE        (2.487 = 1.645 + 0.842: one-sided 5% test, 80% power;  SE = the §15 CR1 cluster SE of Δ̂)
```
- `SE` is estimated from the data with clustering already included, so neither `DEFF` nor `Δ_A` is needed.
- `MDE_80` states which true effect the test could have detected. It helps read a FAIL caused by C1 (see Unresolved
  limitations 8).
- It is not a criterion.

**Diagnostics (reported, never gated):**
- `Δ̂` at 0 bps;
- mean `AR20` without the baseline;
- the per-ticker table (n, mean D, contribution);
- clusters by year;
- the slope of `D` on 12-1 momentum (`TR(s*−21)/TR(s*−252) − 1`, same CR1 clusters);
- `z`'s distribution and the E+ count;
- every exclusion count (F1–F7, `POOLED_BASELINE`, cash-cut buys);
- portfolio Sharpe and MaxDD versus B2 and B1 at 5 / 10 bps.

## 16. PASS / FAIL acceptance criteria

All criteria are at 5 bps unless stated, over the pooled E+ sample.

| # | Criterion | Threshold |
|---|---|---|
| N | Sample adequacy | `G ≥ 20` calendar-quarter clusters of E+ reaction sessions. No `n_min` |
| C1 | Significance | `LB(Δ) > 0` |
| C2 | Economic size | `Δ̂ ≥ δ_min = 0.50%` per event. **PROPOSED**, carried over from the design doc §10 (5× the 0.10% round trip) |
| C3 | Cost stress | `Δ̂` at 10 bps ≥ 0 |
| C4 | Not outlier-driven | mean `D` excluding the 5 largest `D_e` > 0 |
| C5 | Not single-name-driven | mean `D` excluding all events of the ticker with the largest total `Σ D_e` > 0 |
| C6 | Stable across snapshots | `Δ̂ > 0` in P1 (Stage R events) **and** in P2 (Stage H events) separately |

| Decision | Condition |
|---|---|
| **INCONCLUSIVE** | `G < 20` |
| **FAIL** | `G ≥ 20` and any of C1–C6 fails |
| **PASS** | `G ≥ 20` and C1–C6 all hold |

- No threshold, filter, `z0`, `H`, `w` or cost level may change after any `D` is computed.
- A PASS means only this: on these 25 hindsight-selected names, 2016–2026, events with a positive reaction of at
  least 2σ had a mean net 20-session return that beat SPY and the stock's own same-year baseline, by at least 0.50%,
  at one-sided 95%.
- It does **not** show tradability at scale, factor-adjusted alpha, persistence, Shariah status or forward validity.

---

## Implementation notes (for the later backtest task; no code now)

1. **Event-table build (EDGAR only):** apply F1–F3, compute `d` and the BMO/AMC class, write the table once and record
   its SHA-256. Every input it needs is in the pinned EDGAR snapshot.
2. **Price stage:** load Stage R/H through the existing loaders and compute `s*` → F4–F7 → `z` → E+ → `G` (logged)
   → `R`, `AR20`, `P`, `D` → criteria → `MDE_80` (diagnostic).
3. **Tests:** share accounting (two split/dividend orders), the look-ahead truncation and perturbation test,
   determinism, and the F1 regexes on 3 known cases (a TSLA delivery report, an XOM reserves release, a normal
   earnings release). Run only the new test file; never the full suite.

## PROPOSED items (owner sign-off before any price is read)

| ID | Item | Value | Why it is not derivable |
|---|---|---|---|
| P1 | Release-time assumption A1 (`T_acc` as an upper bound for release; BMO/AMC from `T_acc`) | §4 | No release-time data exists. This is the only implementable option |
| P2 | `z0` | 2.0 | Carried from SW-A (a priori), never validated |
| P3 | `H` | 20 sessions | Carried from SW-A (a priori) |
| P4 | `δ_min` | `δ_min = 0.50%` per event | Owner economic threshold (design doc §10) |
| P5 | Sample adequacy | `G ≥ 20` calendar-quarter clusters, otherwise INCONCLUSIVE. No `n_min`. `DEFF` and `Δ_A` are not used (no values assigned) | DEFF and Δ_A are not sufficiently pre-specified by the existing project evidence and are therefore not used as hard acceptance-gate parameters. `G ≥ 20` is the threshold already in the earlier draft's criterion N |
| P6 | F2 close-pair rule | `< 45` calendar days, retain earlier, exclude later | Deterministic; no information after the excluded event's `T_acc` |
| P7 | σ-window exclusion of ±1 session around other events, minimum 50 sessions | §6 | Changes SW-A's "exclude the event" rule, which would drop events with short gaps between reports |
| P8 | Baseline construction (symbol × year, at least 60 windows, otherwise pooled) | §6. The ticker-year baseline is an evaluation metric only and is not used for signal generation, entry timing, exit timing, or position sizing | Review §3.3.2 recommended symbol × year as an owner choice |
| P9 | Portfolio weight `w` (diagnostic only) | 10% | No project sizing rule exists for event strategies |
| P10 | Cluster unit | calendar quarter of `s*` | Approximates the "earnings season" clusters recommended by the review; off-cycle reporters (ORCL, ADBE, MU, COST, AVGO) are folded into calendar quarters |

## Unresolved limitations

1. True release time is unknown, so §4's failure mode is unmeasured.
2. The universe is hindsight-selected, and survivorship bias is only partly controlled.
3. There is no EPS surprise, so this measures price reaction, not information content.
4. Market-adjusted returns only: no factor or sector adjustment. Momentum is checked as a diagnostic, not gated.
5. There is no spread or auction model, so open fills after earnings are optimistic.
6. AVGO has no events before 2018-06.
7. The researcher has already seen 2016–2026 price paths for these names (other studies).
8. Few clusters (about 40), and power is limited and not pre-planned, because there is no `n_min`. With `G ≥ 20`
   almost certain, low power shows up as a **FAIL** through C1, not as INCONCLUSIVE. A FAIL therefore means "no
   effect of at least about `MDE_80` was detected". It does not prove that no drift exists.
9. Nothing has been Shariah-screened.

## Final status

**SPEC-READY.**
- Every rule and criterion is implementable with data now in the repository: the pinned EDGAR snapshot, Stage R/H
  prices, and the existing loaders, engine and costs.
- The sample gate is `G ≥ 20` quarter clusters. `DEFF` and `Δ_A` are not used and are not assigned values.
- No PROPOSED value may change after any price is read.
