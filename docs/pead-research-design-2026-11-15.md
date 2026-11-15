# PEAD (post-earnings announcement drift): pre-backtest research design

| Field | Value |
|---|---|
| Date | 2026-11-15 |
| Status | **DESIGN ONLY — NO-GO** (§11). No backtest code, no data acquisition, no API call, no forward data |
| Repository state | `feature/day-trading-research` at `fc9cb7e`, working tree clean before this file |
| Relation to earlier work | PEAD is the hypothesis already designed as **SW-A** ("earnings-reaction drift"): `docs/strategy-discovery-report-2026-11-02.md` §5/§10, `docs/sw-a-research-design-2026-11-02.md`, and four reviews dated 2026-11-03 (`docs/sw-a-decision-gap-audit-…`, `…-p0-resolution-proposal-…`, `…-p0-consistency-audit-…`, `…-independent-review-…`). This document re-checks feasibility against the current repository and does not duplicate those designs |
| Labels | **FACT** = verified in a repository file in this task. **INF** = inference. **LIT [UNVERIFIED]** = literature from memory, not repository evidence. **PROPOSED** = needs owner approval |

---

## 1. Research question

Using only data the project holds or can obtain in a point-in-time form, do stocks with a large positive,
market-adjusted price reaction to a quarterly earnings release outperform SPY, net of the project's costs, over a
fixed holding period that starts after the reaction is fully observed?

## 2. Economic hypothesis

- **Mechanism (LIT [UNVERIFIED]):** investors underreact to earnings news, through limited attention and anchoring,
  so prices continue to drift in the direction of the news for weeks. Classic sources are Ball & Brown (1968) and
  Bernard & Thomas (1989, 1990). The price-based variant measures the news by the announcement-window return
  (Chan, Jegadeesh & Lakonishok 1996).
- **Observable event:** a quarterly results release, identified by an SEC 8-K Item 2.02 filing with a verified
  public release time, and the first regular session that can react to it.
- **Prior expectation (LIT [UNVERIFIED]; `docs/sw-a-research-design-2026-11-02.md` §1.3):** later studies report
  that the drift has largely disappeared, especially in large caps. For a 25-name mega-cap universe the null is the
  default belief.
- **Distinctness:** this is an information-event signal, not a trend rank (V2-MOM), a time-series trend (SW-F) or a
  short-horizon reversal (V2-STR, RSI(2)). Some overlap with momentum is expected and must be measured (§10, C5).

## 3. Candidate signal

### 3a. EPS-surprise PEAD (classic SUE): **NOT SPECIFIABLE WITH CURRENT DATA**

- It needs actual EPS and a point-in-time consensus estimate (or a seasonal-random-walk EPS history) for every
  event.
- **FACT:** no EPS, estimate, consensus or surprise field exists anywhere in the repository's code, config or data. A
  search for `eps_actual|eps_estimate|eps_surprise|consensus|surprise` in `*.py`, `*.csv` and `*.json` outside
  `artifacts/` and `docs/` returned nothing.
- **Missing dependency:** a licensed, point-in-time estimates provider. No such provider is integrated, assessed or
  named in the repository.

### 3b. Price-based reaction PEAD: **specifiable in form; not executable with current data**

This follows the SW-A definitions; it is not a new design.

**Notation:**
- `s*(e)` is the first reaction session of event e (§4).
- `r_i(k)` is the point-in-time total return from raw close, split `q` and dividend `d`, as in protocol v2 §3.4 and
  `backtest/v2/data.py::tr_index`.
- `r_m(k)` is SPY's return on the same basis.

**Definitions:**
```
AR_i(k) = r_i(k) − r_m(k)
σ_i(e)  = sample standard deviation of AR_i(k), k ∈ [s*−61, s*−2]     (60 sessions; excludes s*−1)
z(e)    = AR_i(s*) / σ_i(e)
Eligible for a trade:  z(e) ≥ z0
```

**Constraints:**
- `σ_i(e)` requires 60 valid sessions with no other results event of the same symbol in the window; otherwise the
  event is excluded and counted.
- `z0` = 2 (PROPOSED, a priori). It is not selected from data.

**What is missing:** the event table itself. There are no historical `s*` values, because there are no historical
release timestamps (§5).

## 4. Execution model

| Step | Definition |
|---|---|
| Event known | The public release time `T_rel`, verified from the press release or the IR archive. EDGAR acceptance `T_acc` is used only as a consistency bound, never as `T_rel` (SW-A §2.3, U1) |
| Session class | **BMO**: `T_rel < Open(d)` → `s* = d`. **AMC**: `T_rel ≥ Close(d)` → `s* = next session`. **NON_SESSION** → next session. **INTRA** (during the session) → excluded and counted |
| Signal computed | At `Close(s*)`, using data ≤ `Close(s*)` only |
| Entry | Market-on-open at `Open(s*+1)`, raw open price, through the frozen engine convention: decision at the close, fill at the next open (`backtest/v2/engine.py::simulate_targets`) |
| Holding period | Fixed H = 20 sessions (PROPOSED; about one month, below the ≈ 63-session gap between reports) |
| Exit | `Open(s*+1+H)`. Earlier exit at the first open after the `T_acc` of any new Item 2.02 filing for that symbol (`EVENT_COLLISION`, counted) |
| Position sizing | Fixed fraction per event, cash-only, capped by available cash. The sizing and portfolio open-risk cap are **OPEN** owner decisions (SW-A §5 and reviews R1/R2; the stop-based variant has documented defects X1–X3) |
| No look-ahead | Signal ≤ `Close(s*)` < fill at `Open(s*+1)`. No same-bar fill |

## 5. Data availability (FACT unless marked)

| Field | Available? | Source in repo | Coverage | Problem |
|---|---|---|---|---|
| Earnings dates | **Partial** | `config/earnings_calendar.csv` (25 rows, read by `data/earnings.py`, fail-closed) | **2026-07-02 → 2026-09-25 only** (one coverage window for all 25 symbols) | One quarter. It starts **after** the last usable price session (2026-06-02). One symbol has no date in the window |
| Announcement timing (BMO/AMC) | **Partial** | `config/earnings_calendar_sources.csv` (26 rows; `timing_class`: 18 AMC, 6 BMO, 1 UNVERIFIED, 1 empty) | Same 2026-07..09 window | The meaning of `VERIFIED` is not documented (SW-A U2). One `announcement_date` cell holds the text "UNVERIFIED" |
| EDGAR acceptance time `T_acc`, accession | **Partial** | `config/earnings_calendar_sources.csv` columns `accepted_et`, `accession`, `index_url`, `exhibit_url` | Same window | `T_acc ≠ T_rel` (PEP case). No EDGAR client code exists |
| Historical earnings events (2016–2026-06) | **NOT AVAILABLE** | — | — | Requires an EDGAR 8-K Item 2.02 acquisition and verification project (SW-A §2) |
| EPS actual / consensus / surprise | **NOT AVAILABLE** | — | — | No provider |
| Daily raw OHLC (25 + SPY) | **AVAILABLE** | Stage R `stage_r_20261007T093410Z` (2016-01-04..2022-12-30), Stage H `stage_h_20261008T100604Z` (2021-01-04..2026-06-02), via `backtest/v2/data.py::load_stage_r` / `load_stage_h` | 2016-01-04 → 2026-06-02 | Hindsight-selected universe. The two snapshots differ in one overlap cell (CSCO dividend 2021-01-04; `artifacts/swf/predeclaration.md` Addendum A) |
| Splits / dividends (PIT) | **AVAILABLE** | Same loaders (`q`, `d` arrays) | Same | — |
| Benchmark SPY | **AVAILABLE** | Same loaders | Same | Not Shariah-screened |
| Point-in-time universe / delisted names | **NOT AVAILABLE** | `config/day_universe.py` is a frozen, present-day list of 25 | — | Survivorship bias cannot be removed |
| Sector classification | **NOT AVAILABLE** | — | — | Sector news is left in AR |
| Intraday bars around the release | **NOT AVAILABLE** in a usable PIT form | — | — | INTRA events cannot be measured |
| Bid/ask spread | **NOT AVAILABLE** | — | — | No spread model in the project |
| Historical Shariah screening | **NOT AVAILABLE** | `config/sharia_eligibility.csv` is header-only (1 line); `acquisition/akinda/client.py` calls `/compliance/{TICKER}` only, which gives current verdicts | — | Research results are unscreened |
| Price data after 2026-06-02 | **Not usable** | `data/oos_cache/protocol_v2/` holds `stage_r/`, `stage_h/`, `evidence/` only | — | Forward data is out of scope (no forward test) |

**Consequence (FACT plus arithmetic):** the only dated events (2026-07..09) fall entirely after the last usable price
session (2026-06-02). The usable event sample with current data is therefore **zero events**.

## 6. Look-ahead audit plan

| Leakage point | Risk | Control |
|---|---|---|
| Announcement timestamp | Using `T_acc` (filing) as the release time, or misclassifying BMO/AMC, puts part of the reaction before or after `s*` | `T_rel` only from recorded evidence (URL, retrieval date, SHA-256). Bound with `T_rel ≤ T_acc ≤ T_rel + Δ_max`. UNRESOLVED events are excluded and counted |
| Earnings date | Calendars built later can be backfilled or corrected | Build the event table from filings dated at the time. Freeze and hash it **before any price is read** |
| Future revised data | Restated EPS, revised consensus | Not used. The price-based signal avoids fundamentals |
| Restated fundamentals | Same | Not used |
| Amendments (`8-K/A`) | A later amendment changes the time or class | Never a new event. A change makes the event UNRESOLVED |
| Corporate actions | `adjustment=all` embeds future splits and dividends | PIT TR from raw closes plus `q`, `d` effective by date (protocol v2 §3.4) |
| σ window | Including `s*−1` or `s*` | Window `[s*−61, s*−2]` only |
| Universe construction | Present-day mega caps were chosen knowing they survived and grew | Disclosed as unavoidable. Results are never called survivorship-safe |
| Delisted stocks | None in the universe by construction | Same disclosure. Upward bias likely (INF) |
| Signal-to-fill timing | Same-bar fill | Fill at `Open(s*+1)`. Future-mutation test: changing any bar after `Close(s*)` must not change `z`, eligibility or size |
| Collisions | Exit timing from knowledge of the next release date | Exit only after an observed `T_acc` |
| Researcher knowledge | 2016–2026 price paths and per-symbol V2 results are known | Pseudo-OOS at best. Disclosed |

**Survivorship assessment (INF):** with 25 present-day winners, any long-only event strategy inherits their
realised outperformance. B2 (SPY) does not share that bias. A positive result would therefore be partly mechanical.
B1 (EW 25) shares the bias and is reported as a secondary control.

## 7. Benchmark

- **Primary:** an event-matched SPY return over the identical holding window (`AR` already nets SPY). At portfolio
  level, B2 = SPY buy-and-hold (`backtest/v2/run.py::run_family("B2")`), the comparator used for SW-F and RSI(2).
- **Secondary:** B1 (EW 25 buy-and-hold) and a **placebo**: the same symbols' mean 20-session AR over non-event
  windows. The placebo separates "these stocks always beat SPY" (survivorship) from an event effect. Its design has
  known defects to fix first (independent review: asymmetric filters, conditioning on future filings).

## 8. Cost model

- **Project convention (FACT):** 0 / 5 / 10 bps per side (`backtest/v2/run.py::COSTS`), 5 primary and 10 stress.
  No new cost assumption is made.
- **Limitation:** there is no spread model.
  - Entry at the open right after an earnings reaction is the moment when spreads and open-auction dislocation are
    largest (INF).
  - The raw daily open is not the auction print (`artifacts/day17/day17-data-blockers.md`, cited in SW-A).
  - This bias favours the strategy and is disclosed.

## 9. Shariah review (not a fatwa)

| Component | Status | Reason | Issue |
|---|---|---|---|
| Long-only purchase of common shares held over weeks | **UNCERTAIN** | Ownership of real shares in a cash account is the intended structure, but each stock needs screening. The registry is empty and historical screening is impossible (D13; `config/sharia_eligibility.csv` header-only) | Ownership |
| No short sale, leverage, margin or derivatives | **HALAL** as mechanics | No borrowing and no sale of what is not owned | Riba, Gharar |
| Cash while flat | **UNCERTAIN** | 0% in simulation. A broker's interest-bearing sweep would introduce riba (D15 broker checklist) | Riba |
| Trading on a public earnings release | **UNCERTAIN** | Uses public information after release; no non-public information. The adviser should confirm that event-driven entry raises no issue (SW-A §8 OPEN-SH) | Gharar, Maysir |
| Very short holding around the event (entry at the first open after the reaction, collision exits) | **UNCERTAIN** | Entering right after a large price jump and exiting on the next announcement resembles speculation on short-term price moves. Holds of 1–2 sessions (collision exits) come close to day-trading questions (D12, ADVISER_REQUIRED) and T+1 settlement / possession | Maysir, Ownership (qabd) |
| Dividends received while holding | **UNCERTAIN** | Purification ruling needed (D10, ADVISER_REQUIRED) | Riba (purification) |
| Status change during a holding | **UNCERTAIN** | D2 exit logic for multi-day positions does not exist yet | Ownership / compliance |
| SPY as benchmark | Not traded; measurement only | SPY holds non-compliant issuers and is never the traded instrument | — |

**No component is labelled halal as a whole strategy.**

## 10. Predeclared acceptance criteria (PROPOSED; to be frozen before any event table or price is read)

These follow the independent review's recommended design (`docs/sw-a-independent-review-2026-11-03.md` §3.3.7).
Every threshold is set before data and is never changed after a result.

**Primary estimand:**
- `Δ₂` = the mean, over eligible events (`z ≥ z0`), of the net 20-session open-to-open SPY-relative return minus the
  same symbols' mean non-event (placebo) return.
- Return accounting is the corrected `R^oo`, with splits and dividends applied per protocol v2 §11.2 share
  accounting.

| # | Criterion (5 bps unless stated) | Threshold |
|---|---|---|
| C1 | Lower bound of the one-sided 95% interval of `Δ₂` | > 0 |
| C2 | Point estimate `Δ̂₂` | ≥ δ_min. PROPOSED δ_min = 0.50% per event (5× the 0.10% round-trip cost; owner decision) |
| C3 | `Δ̂₂` at 10 bps | ≥ 0 |
| C4 | Slope β₁ of the 20-session AR on z, over all events | lower bound > 0 |
| C5 | β₁ with prior 12-1 momentum as a control | lower bound > 0 (otherwise a momentum relabel → REJECT) |
| C6 | Mean simulated trade P&L at portfolio level | > 0 |
| C7 | Sample sufficiency | n eligible events ≥ n_min. n_min comes from a power calculation on development data only. **If n < n_min the result is INCONCLUSIVE, never PASS** |

**Inference:**
- Standard errors are clustered by earnings season, with seasons defined from the event table before prices are
  read. A small-cluster correction is applied (t with G−1 degrees of freedom); G ≈ 24 seasons for 2020–2025.
- A circular block bootstrap is a diagnostic only.

**Segments:** development 2016-04..2019-12 (descriptive only); one confirmatory historical segment 2020-01..2025-12.
There is no forward segment, per the project rule.

**Decision:** PASS iff C1–C7 all hold. REJECT if C1 or C5 fails with n ≥ n_min. INCONCLUSIVE otherwise.

**Known power problem (`docs/sw-a-independent-review-2026-11-03.md` §3.3.3–3.3.4, DERIVATION there):**
- About 100 events a year on 25 names, of which perhaps 10–40% have `z ≥ 2`.
- A true effect of exactly δ_min passes C1 and C2 with probability ≤ 0.5.
- **An INCONCLUSIVE result is the likely outcome even if the drift exists.** This must be accepted before any data
  work starts.

## 11. Go / No-Go decision

### **NO-GO — current data/specification is insufficient**

| # | Blocker | Evidence | Dependency |
|---|---|---|---|
| B1 | **No historical earnings events.** Dated events exist only for 2026-07..09, after the last usable price session (2026-06-02). Usable sample = 0 | `config/earnings_calendar.csv`, `config/earnings_calendar_sources.csv`, `acquisition/v2/contract.py` (`STAGE_H_LAST_SESSION`) | An EDGAR 8-K Item 2.02 historical calendar for 2016-01..2026-06 for the 25 symbols, with a written `T_rel` verification method, an event-classification rule set, a PIT symbol→CIK map, and EDGAR terms checked (SW-A §2; review O18, O20) |
| B2 | **No surprise metric.** Classic PEAD (3a) is not specifiable | Repository search (§3a) | Licensed PIT estimates provider (not identified), **or** owner acceptance of the price-based variant (3b) only |
| B3 | **SW-A design not frozen.** 11 freeze blockers (B0–B11) remain open in the independent review, including the `R^oo` accounting error, placebo defects, an ambiguous inference method and the stop/sizing guards | `docs/sw-a-independent-review-2026-11-03.md` §7 | Owner decisions O1, O7–O19. O2–O6 (forward boundary, `fwd-gate2`) are moot now that V2-MOM is closed and forward tests are out of scope |
| B4 | **No PIT universe.** Survivorship bias cannot be removed | `config/day_universe.py` | A PIT constituent source (not identified), or owner acceptance of the 25 with disclosure |
| B5 | **Power.** INCONCLUSIVE is likely even with complete data | Review §3.3.3–3.3.4 | Owner acceptance before data work |

---

## Final report

### What was checked
- **Earnings files:**
  - `config/earnings_calendar.csv`: row count, coverage and dates;
  - `config/earnings_calendar_sources.csv`: columns and the `timing_class` / `timing_status` counts;
  - `data/earnings.py`: fail-closed coverage loader.
- **Repository-wide searches:** for EPS, consensus and surprise fields, and for EDGAR / 8-K code.
- **Akinda:** `acquisition/akinda/client.py` (compliance endpoint only).
- **Shariah registry:** `config/sharia_eligibility.csv`.
- **Price data:**
  - `acquisition/v2/contract.py` Stage R/H session bounds;
  - `data/oos_cache/protocol_v2/` contents;
  - `backtest/v2/data.py` loaders.
- **Conventions:** `backtest/v2/run.py` (costs, B1/B2) and `backtest/v2/engine.py` (execution).
- **Prior designs:** the SW-A design and the four reviews, and the Shariah decision IDs in
  `docs/shariah/AAOIFI_MVP_DECISIONS.md` (D2, D10–D13, D15).

### Evidence
- **Events vs. prices:** event coverage is 2026-07-02..2026-09-25 (`config/earnings_calendar.csv`), and the last usable
  price session is 2026-06-02 (`STAGE_H_LAST_SESSION`). There is no overlap, so 0 usable events.
- **No surprise data:** the search returned nothing.
- **No EDGAR client:** no `*.py` matches `edgar|8-K|item 2.02`.
- **No historical screening:** the registry is 1 line (header). Akinda serves `/compliance/{TICKER}` only.
- **Hindsight universe:** `config/day_universe.py` is a frozen present-day list.

### Acceptance criteria

| # | Criterion | Status |
|---|---|---|
| 1 | Repo state inspected | PASS |
| 2 | Required data availability checked with facts | PASS (§5) |
| 3 | Signal-to-execution information timing explicit | PASS (§4) |
| 4 | Look-ahead risks documented | PASS (§6) |
| 5 | Survivorship bias assessed | PASS (§6) |
| 6 | Shariah concerns flagged separately | PASS (§9) |
| 7 | Backtest not implemented | PASS (no code written) |
| 8 | Acceptance criteria in pre-result form | PASS (§10; thresholds PROPOSED, need owner freeze) |
| 9 | GO / NO-GO explicit | PASS: NO-GO |
| 10 | No invented file, API or data source | PASS (every path cited exists; missing sources are labelled NOT AVAILABLE) |

### Limitations
- **Literature:** literature claims are unverified, and mega-cap decay is the expected outcome.
- **Timestamps:** `VERIFIED` semantics in the 2026 file are undocumented.
- **Survivorship:** survivorship bias is unremovable with current data.
- **Spreads:** spread at post-earnings opens is unmodelled.
- **Shariah:** most Shariah items need adviser rulings (D2, D10, D12, D13, D15).
- **Power:** even with full data, power is likely insufficient for a PASS.

### Decision
**NO-GO.**

### Next most important step
Owner decision on B1: authorize (or decline) one data project to build the historical EDGAR 8-K Item 2.02 earnings
event table (2016-01..2026-06, 25 symbols) under a written `T_rel` verification method. EDGAR terms must be checked
first, and the table must be frozen before any price is read. Without it, PEAD cannot be tested in any form.
