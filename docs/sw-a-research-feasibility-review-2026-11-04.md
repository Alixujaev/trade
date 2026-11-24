# SW-A: Research feasibility review (2026-11-04)

FEASIBILITY REVIEW — ASSUMPTION-BASED — NOT APPROVED FOR EXECUTION

> - **Question:** can the proposed 25-mega-cap design produce a sufficiently informative test of the
>   earnings-reaction drift hypothesis within a reasonable research horizon?
> - **Every number below is arithmetic on ASSUMPTION inputs.** No market data, event count, price or filing was
>   used. Nothing was acquired, counted, backtested, simulated or optimized.
> - The formulas are closed-form, using normal approximations. They were evaluated with a calculator script in
>   the session scratchpad: no random numbers, no data, nothing written to the repository.
> - **No claim is made that SW-A is, or is not, profitable.**
> - This review recommends a path. **It decides nothing.** Every entry in
>   `docs/sw-a-owner-decision-register-2026-11-04.md` stays OPEN.
> - **Nothing here approves data access, execution, paper trading or live trading.**
> - **V2-MOM `fwd-gate2` is unaffected.**
> - **Operational:** this file is untracked when created. It adds to register entry DR-B0. The owner must commit or
>   remove it before the `fwd-gate2` capture (earliest 2026-12-09 16:15 ET).

**Labels:**

| Label | Meaning |
|---|---|
| **FACT** | read in a cited SW-A document. Facts those documents quote from other files are marked "per DRAFT", "per GAP" and so on, and were not re-verified here |
| **ASSUMPTION** | an illustrative input, not data |
| **DERIVATION** | arithmetic on the assumptions |
| **INF** | an inference |
| **JUDGMENT** | the reviewer's opinion |
| **LIT [UNVERIFIED]** | general or literature knowledge from memory, not checked |

**Sources:**

| Short name | File |
|---|---|
| DRAFT | `docs/sw-a-research-design-2026-11-02.md` |
| GAP | `docs/sw-a-decision-gap-audit-2026-11-03.md` |
| PROP | `docs/sw-a-p0-resolution-proposal-2026-11-03.md` |
| SELF | `docs/sw-a-p0-consistency-audit-2026-11-03.md` |
| REV | `docs/sw-a-independent-review-2026-11-03.md` |
| REG | `docs/sw-a-owner-decision-register-2026-11-04.md` |

Line references are written `:n`.

---

## 1. Key findings

1. **Under the proposed design (path A), the test is informative only if the true effect is large.** Central
   assumptions are `σ_D = 6%`, `π·ρ = 0.15`, `ρ̄ = 0.05` and `δ = 0.5%` (§3). Under them, the chance that the
   historical sequence (validation, then historical test) passes is:

   | True net drift per event `Δ₂` | P(PASS), historical sequence |
   |---|---|
   | 1% | about 0.04 |
   | 2% | about 0.28 |
   | 3% | about 0.68 |

   Adding a 5-year forward gate lowers these to about 0.01, 0.23 and 0.67 (§4.4).
2. **When the true effect equals `δ`, P(PASS) is at most 0.5 in every segment, whatever the sample size.**
   - It is below 0.5 whenever `1.645·SE` (or `t·SE`) exceeds `δ`, which is the case in every central scenario here.
   - At central assumptions, P(PASS | `Δ₂ = δ = 0.5%`) is:
     - 0.07 in validation;
     - 0.12 in the historical test;
     - 0.008 for the two together (§4.3).
3. **The design controls false positives far more tightly than its nominal 5%.**
   - At `Δ₂ = 0`, the sequence passes with probability about 0.001 (§4.4).
   - The cost of that strictness is power.
4. **The binding constraint is the number of events, not the acceptance thresholds.**
   - For 80% P(PASS) at a design effect `Δ_A = 1%`, the single pooled segment needs 235–627 effective `E+` events
     (`σ_D` 6–8%).
   - The 2020–2025 data can supply about 36–216 under the assumption grid (central 90).
   - At `Δ_A = 2%` it needs 26–157, which is reachable in central-to-optimistic scenarios (§4.5).
   - In the pooled central regime, `t·SE ≈ 1.2% > δ`, so relaxing the `δ` rule would gain almost nothing (§4.3).
5. **Cross-sectional dependence caps what more names can buy.**
   - With about 24 earnings seasons in 2020–2025, the standard error of `Δ₂` cannot fall below about
     `σ_D·√(ρ̄·1.1/24)`. That is 0.20–0.41% for `ρ̄` = 0.025–0.10, however large the universe (§4.7).
6. **Forward confirmation takes years.**
   - At the central forward rate of about 15 `E+` events a year, it takes:
     - about 4.7 years to accumulate 70 events (enough at `Δ_A ≈ 2%`);
     - about 18.7 years to accumulate 280 events (enough at `Δ_A ≈ 1%`).
   - The forward sample cannot start before the first session after 2027-01-07 16:15 ET at the earliest
     (REG DR-U6e) (§4.5).
7. **Economic usefulness and statistical detectability point to different effect sizes (§5).**
   - Under the approved 0.5% risk rule and the proposed abnormal-reaction stop, central assumptions put the
     annual account-level contribution at about 0.8% for `Δ₂ = 0.5%` and about 1.7% for `Δ₂ = 1%`. This is gross
     of the stop path and caps, with about 14% average capital invested.
   - So effects of about 0.5–1.5% may be economically worth having.
   - **That is the range the 25-name design cannot resolve.** A non-PASS would not distinguish "no effect" from "a
     useful 1% effect".
8. **Operational cost is high relative to the information expected (§6).**
   - 86 decisions are open (REG).
   - Up to about 975 events need per-event manual timing evidence. Under ASSUMPTION review times that is about
     80–325 hours.
   - No data access is authorized, a research hold is pending, and the forward sample is years away.
9. **Recommendation (§8): path E.** Stop SW-A as a confirmatory trading-strategy project now, and do not spend time
   resolving the remaining register decisions.
   - Fallback: if the owner judges that only large effects (`Δ_A ≥ about 2%`) matter, and accepts that a non-PASS
     leaves smaller effects untested, then **path C** (one pooled confirmatory segment) is the better way to
     continue. Path A is not.
   - **This is a recommendation, not a decision.**

---

## 2. The current design, reconstructed (unchanged)

| Element | Current content | Source |
|---|---|---|
| Universe | `FROZEN_DAY_UNIVERSE`, 25 symbols, hindsight-selected, not point-in-time; SPY benchmark | DRAFT `:343`, `:360-361`, `:201-206` |
| Universe clustering | GAP lists 7 names commonly classed as semiconductors (INF, general knowledge; no sector data in the repository) | GAP `:802-804` |
| Event | 8-K Item 2.02, class RESULTS. Timing `SWA_VERIFIED` (PROP) or `VERIFIED` (DRAFT); session class BMO / AMC / NON_SESSION | DRAFT `:123-175`; PROP `:556-570` |
| Exclusions | PRELIM, OTHER_2_02, UNCLASSIFIABLE, UNRESOLVED timing, INTRA, insufficient σ window or a prior event inside it, missing bars, collisions (`E+` filter), segment-boundary drops | DRAFT `:131-136`, `:149`, `:164`, `:224-225`; PROP `:216`; REV-C5 `:728-729` |
| Reaction | `z(e) = AR(s*)/σ(e)`; σ over 60 sessions `[s*−61, s*−2]` | DRAFT `:219-221` |
| Eligibility | `z ≥ z0`, with `z0 = 2` (PROPOSED) | DRAFT `:228` |
| Holding | `H = 20` sessions; entry `O(s*+1)`, exit `O(s*+1+H)` | DRAFT `:248-259` |
| Expected event counts | **upper bound** 25 × 4 = 100 a year: ≤ 200 in validation and ≤ 400 in the historical test, before exclusions. The `z ≥ z0` fraction is unknown | DRAFT `:402`; GAP `:481-483` |
| H1 | slope `β₁` of drift on `z`. PROP: drift = `AR^oo(e, x)`, the open-to-open traded window, stop-free | DRAFT `:409-411`; PROP `:182-189` |
| H2 | PROP: `Δ₂` = mean net `AR^oo` of `E+` events minus a symbol-matched non-event placebo mean, stop-free, at 5 bps per side | PROP `:213-225` |
| Development | `s*` 2016-04 → 2019-12-31; descriptive; estimates `σ_D`, `DEFF`, `n_min` | DRAFT `:368`; PROP `:386` |
| Validation | `s*` 2020-01-02 → 2021-12-31; first gate | DRAFT `:369` |
| Historical test | `s*` 2022-01-03 → 2025-12-31; one-shot; **pseudo-OOS, not blind** | DRAFT `:370` |
| Excluded | 2026-01-02 → hold-lift | DRAFT `:373` |
| Forward | `s*` after max(freeze, 2027-01-07 16:15 ET, hold-lift, `fwd-gate2` terminal record), as recommended in REG DR-U6e. Acquired once after a predeclared length (no length proposed). "The only path to 'confirmed'" | REG DR-U6e, DR-U6h; PROP `:675-677`; DRAFT `:443` |
| Acceptance (PROP ladder) | (1) methodological fail → (2) power check before outcomes → (3) sign → (4) momentum relabel → (5) 10 bps → (6) `LB(β₁) > 0` and `LB(Δ₂) > 0` → (6b) `Δ̂₂ ≥ δ` → (7) mean TE1 > 0 → PASS. Any non-PASS stops the sequence. RESEARCH-PASSED requires PASS in **both** validation and the historical test | PROP `:357-393` |
| Inference | proposed: circular block bootstrap, `L = 42`. Disputed; REV prefers earnings-season clusters | PROP `:286-292`; REV `:639-644`; REG D-09 |
| Risk | 0.5% of capital per trade (approved). `N = floor(0.005·K/(E_plan − S))`. Proposed stop `S = C(s*) − (C(s*−1)/q)·AR(s*)`, so notional ≈ `0.5%/AR` of capital | DRAFT `:307-313`; PROP `:513-519` |
| Open items | 86 register entries, all OPEN | REG §2 |

---

## 3. Model and assumptions

### 3.1 Formulas (DERIVATION)

**Event counts:**
- **All eligible events:** `n_all = U · Y · ρ`. `U` is the event upper bound per year (100), `Y` the years in the
  segment and `ρ` the retention after exclusions.
- **H2 events:** `n_E+ = n_all · π`, where `π = P(z ≥ z0)`.

**Dependence:**
- `DEFF = 1 + (m − 1)·ρ̄`.
- `m = n / G` is the number of events per earnings season, with `G = 4·Y` seasons.
- `ρ̄` is the average pairwise correlation of drift-window returns within a season.
- Seasons are assumed independent of each other.

**Placebo:** subtracting the placebo mean inflates the variance by a factor `PL`.

**Standard error of `Δ̂₂`:** `SE = σ_D · √(DEFF · PL / n_E+)`.

**Few-cluster critical value:** `c = t_{0.95, G−1}`.
- 1.895 for `G = 8` (2 years);
- 1.753 for `G = 16`;
- 1.714 for `G = 24`.

Power uses a normal approximation around `c`. This is slightly optimistic for small `G`.

**PASS probability for H2:**
```
P(PASS_H2 | Δ₂) = 1 − Φ( (max(δ, c·SE) − Δ₂) / SE )
```
This applies "`LB > 0` and point ≥ `δ`" (PROP step 6/6b). The other ladder conditions (H1, momentum, 10 bps,
TE1) can only lower it, so this is an **upper bound** on the PASS probability of a segment.

### 3.2 Assumptions (none of them is data)

| # | Quantity | Grid | Central | Basis |
|---|---|---|---|---|
| A1 | `U`, events per year | 100 | 100 | DRAFT `:402` upper bound (25 × 4). Already optimistic: it assumes four Item 2.02 RESULTS filings per symbol per year, all captured |
| A2 | `ρ`, retention after all exclusions | 0.6, 0.75, 0.9 | 0.75 | ASSUMPTION. Exclusion types are listed in §2; there are no counts |
| A3 | `π = P(z ≥ 2)` | 0.10–0.40 | 0.20 | ASSUMPTION, REV's range (`REV :567-568`). Consistency check below: if event-day AR has `k` times the normal-day σ (normal shape, ASSUMPTION), then `π = 1 − Φ(2/k)`: k = 1.5 → 0.09; 2 → 0.16; 2.5 → 0.21; 3 → 0.25; 4 → 0.31. That earnings-day volatility is several times normal is LIT [UNVERIFIED]. If `k = 1`, `π` would be only 0.023 |
| A4 | `σ_D`, the 20-session dispersion of `D_net` | 4%, 6%, 8% | 6% | ASSUMPTION. Roughly a daily abnormal σ of 0.9–1.8% × √20. The same grid as GAP `:474-478` and PROP `:321-325`. Post-event volatility may be higher (`REV :655-656`) |
| A5 | `ρ̄`, within-season pairwise correlation | 0.025, 0.05, 0.10 | 0.05 | DERIVATION × ASSUMPTION: `ρ̄ ≈` mean window overlap × daily abnormal-return correlation `r`. If entries in a season are uniform over W = 20 / 30 / 40 sessions, with H = 20, the mean overlap of two 20-session windows is 0.67 / 0.52 / 0.42 (computed). With `r` = 0.05–0.20 (ASSUMPTION; same-sector pairs higher), `ρ̄ ≈ 0.02–0.13` |
| A6 | `PL`, the placebo variance factor | 1.0–1.2 | 1.10 | DERIVATION, INF. The placebo rule excludes `2H + 3 = 43` start sessions around each event. With events about 63 sessions apart, that leaves about 20 eligible starts per symbol-quarter, which is several times the `E+` count. So the placebo adds roughly 5–20% to the variance |
| A7 | `G`, earnings seasons | 4 a year | — | INF from quarterly reporting; GAP `:445` |
| A8 | `δ` | 0.5% (illustration) | 0.5% | owner value; none proposed (REG DR-S7b). Must exceed 0.10% (`PROP :338-340`) |
| A9 | H1: drift linear in `z`, zero at `z = 0`; mean `z` of `E+` = 3; sd of `z` = `k` ∈ {2, 3} | — | — | ASSUMPTION, used only in §4.6 |

**How the effects are treated:**
- The true effect `Δ₂` is varied over {0, 0.5%, 1%, 1.5%, 2%, 3%} per event, net of costs and baseline-differenced.
- **No value is claimed to be plausible from data.** The draft's own prior is H0 for a mega-cap universe
  (`DRAFT :108-110`). LIT [UNVERIFIED]: later studies report the drift largely vanished (`DRAFT :108`).

---

## 4. Statistical feasibility

### 4.1 Event counts after exclusions (DERIVATION, `n_E+ = 100·Y·ρ·π`)

| Segment (Y) | ρ = 0.6: π .1 / .2 / .3 / .4 | ρ = 0.75: π .1 / .2 / .3 / .4 | ρ = 0.9: π .1 / .2 / .3 / .4 |
|---|---|---|---|
| Validation (2) | 12 / 24 / 36 / 48 | 15 / **30** / 45 / 60 | 18 / 36 / 54 / 72 |
| Historical test (4) | 24 / 48 / 72 / 96 | 30 / **60** / 90 / 120 | 36 / 72 / 108 / 144 |
| Pooled 2020–2025 (6) | 36 / 72 / 108 / 144 | 45 / **90** / 135 / 180 | 54 / 108 / 162 / 216 |
| Forward, per year | 6 / 12 / 18 / 24 | 8 / **15** / 22 / 30 | 9 / 18 / 27 / 36 |

- All eligible events (H1): `n_all = 100·Y·ρ`. Central values are 150 in validation and 450 pooled.
- **These are not counts. No events were counted.**

### 4.2 H2 per segment: SE and P(PASS) (`δ = 0.5%`, `ρ̄ = 0.05`, `PL = 1.10`)

| Segment | `n_E+` | `σ_D` | SE | `c·SE` | P(Δ=0) | P(0.5%) | P(1%) | P(2%) | P(3%) |
|---|---|---|---|---|---|---|---|---|---|
| Validation | 30 | 4% | 0.82% | 1.55% | 0.029 | 0.100 | 0.251 | 0.710 | 0.962 |
| Validation | 30 | 6% | 1.23% | 2.32% | 0.029 | 0.069 | 0.140 | 0.396 | 0.710 |
| Validation | 30 | 8% | 1.63% | 3.10% | 0.029 | 0.056 | 0.100 | 0.251 | 0.477 |
| Historical test | 60 | 6% | 0.87% | 1.52% | 0.040 | 0.120 | 0.275 | 0.711 | 0.956 |
| Pooled | 36 | 6% | 1.06% | 1.82% | 0.043 | 0.107 | 0.220 | 0.567 | 0.867 |
| Pooled | 90 | 4% | 0.47% | 0.81% | 0.043 | 0.257 | 0.658 | 0.994 | 1.000 |
| **Pooled** | **90** | **6%** | **0.71%** | **1.21%** | **0.043** | **0.157** | **0.382** | **0.867** | **0.994** |
| Pooled | 90 | 8% | 0.94% | 1.62% | 0.043 | 0.118 | 0.257 | 0.658 | 0.929 |
| Pooled | 216 | 4% | 0.34% | 0.58% | 0.043 | 0.408 | 0.894 | 1.000 | 1.000 |
| Pooled | 216 | 6% | 0.51% | 0.87% | 0.043 | 0.234 | 0.603 | 0.987 | 1.000 |

- P(Δ=0) is the false-PASS rate of the H2 part. It is below 0.05 because `c` is a `t` critical value and the
  normal approximation is used.
- Full grid: validation and historical test at `n` ∈ {12, 30, 72} and {24, 60, 144} gave the same pattern (not all
  rows are reproduced here).

### 4.3 Why P(PASS) is at most 0.5 when the true effect equals `δ`

- PASS needs the point estimate `Δ̂₂ ≥ δ`. If the true `Δ₂ = δ`, the estimate falls above or below `δ` with equal
  probability (symmetric sampling error), so P(PASS) ≤ 0.5, **whatever the sample size**.
- PASS also needs `LB > 0`, that is `Δ̂₂ ≥ c·SE`. When `c·SE > δ`, that condition binds and P(PASS) is below 0.5.
- In every central row above, `c·SE` (1.2–3.1%) exceeds `δ = 0.5%`. So P(PASS | `Δ₂ = δ`) is:
  - 0.07 in validation;
  - 0.12 in the historical test;
  - 0.16 pooled.
- **Consequence:** in this regime the `δ` rule is not what limits the test; the sample size is.
  - Dropping step 6b, or replacing it with "`LB > δ`", changes little at `δ = 0.5%`. (`LB > δ` would lower power
    further.)
  - `δ` becomes binding only when `SE < δ/c ≈ 0.29%`. Under these assumptions, no 25-name segment reaches that.
- REV's figures ("P = 0.5 at `n_min`", "≤ 0.25 over two segments", `REV :535-545`) apply when `n` already equals the
  `n_min` of the power formula. The figures here are for the `n` that the data can plausibly supply, which is lower.

### 4.4 Multiple gates and forward confirmation (central: `π·ρ = 0.15`, `σ_D = 6%`, `ρ̄ = 0.05`, `δ = 0.5%`)

Segments are treated as independent samples (ASSUMPTION). The forward gate is 5 years at 15 `E+` a year, so
`n = 75`.

| True `Δ₂` | Validation | Historical test | **Val × test (A)** | **Pooled (C)** | Forward 5 years alone | A + forward | C + forward |
|---|---|---|---|---|---|---|---|
| 0 | 0.029 | 0.040 | **0.001** | **0.043** | 0.050 | 0.0001 | 0.002 |
| 0.5% | 0.069 | 0.120 | **0.008** | **0.157** | 0.159 | 0.001 | 0.025 |
| 1.0% | 0.140 | 0.275 | **0.039** | **0.382** | 0.361 | 0.014 | 0.138 |
| 1.5% | 0.251 | 0.491 | **0.123** | **0.658** | 0.614 | 0.076 | 0.404 |
| 2.0% | 0.396 | 0.711 | **0.282** | **0.867** | 0.825 | 0.232 | 0.716 |
| 3.0% | 0.710 | 0.956 | **0.679** | **0.994** | 0.987 | 0.670 | 0.981 |

- **False-positive control.**
  - Path A's historical false-PASS rate is about 0.001, against a nominal 0.05.
  - Pooling (C) restores about 0.043. That is still at or below the nominal level.
  - Both figures are **nominal**. The 2020–2025 period is pseudo-OOS: the authors know the market history, and
    V2-MOM work used the same 25 symbols (per GAP `:730-733`). Few clusters can also undercover (`REV :594`). The
    real false-positive protection of any historical PASS is therefore weaker than nominal.
- **Power.** Requiring two historical PASSes multiplies two small probabilities. Pooling the same 6 years into one
  gate gives about 10× the P(PASS) at 1%, and about 3× at 2%.

### 4.5 Sample size needed, and the forward horizon

Required effective `n_E+` for P(PASS) = 0.80 at a design effect `Δ_A` (`δ = 0.5%`, `c = 1.714`):

| `Δ_A` | σ_D 4%: F 1.0 / 1.25 / 1.5 | σ_D 6%: F 1.0 / 1.25 / 1.5 | σ_D 8%: F 1.0 / 1.25 / 1.5 |
|---|---|---|---|
| 0.5% (= δ) | impossible (P ≤ 0.5) | impossible | impossible |
| 0.75% | 186 / 232 / 279 | 418 / 522 / 627 | 743 / 929 / 1,115 |
| 1.0% | 104 / 131 / 157 | **235 / 294 / 353** | 418 / 522 / 627 |
| 1.5% | 46 / 58 / 70 | 104 / 131 / 157 | 186 / 232 / 279 |
| 2.0% | 26 / 33 / 39 | **59 / 73 / 88** | 104 / 131 / 157 |
| 3.0% | 12 / 15 / 17 | 26 / 33 / 39 | 46 / 58 / 70 |

`F = DEFF × PL`.

**Compared with what the data can supply (§4.1):**
- pooled 2020–2025: 36–216 (central 90);
- validation alone: 12–72.

| Can 80% P(PASS) be reached? | In the pooled segment | In the validation segment |
|---|---|---|
| `Δ_A = 2%` | yes, except in pessimistic corners | only in optimistic corners |
| `Δ_A = 1%` | only if `σ_D ≈ 4%` **and** `π·ρ` is near the top of the grid | no |
| `Δ_A ≤ 0.75%` | no | no |

**Forward horizon.** Years to accumulate the required `n` (DERIVATION, `n / (100·ρ·π)`):

| Required `n` | 6 a year | 15 a year (central) | 36 a year |
|---|---|---|---|
| 70 (≈ `Δ_A` 2%) | 11.7 | 4.7 | 1.9 |
| 100 | 16.7 | 6.7 | 2.8 |
| 150 (≈ `Δ_A` 1.5%) | 25.0 | 10.0 | 4.2 |
| 280 (≈ `Δ_A` 1%) | 46.7 | 18.7 | 7.8 |
| 500 | 83.3 | 33.3 | 13.9 |

- Calendar timing: the forward sample cannot start before the first session after 2027-01-07 16:15 ET at the
  earliest (REG DR-U6e). It is acquired once, after the predeclared length (PROP R-U6-4).
- So even a `Δ_A = 2%` design would give its first forward verdict around 2031–2032 under central assumptions
  (INF).
- This is consistent with REV's 2.5 to more than 20 years (`REV :569-571`), on a wider grid.

### 4.6 H1 (the slope), for completeness (ASSUMPTION A9: linear drift; `b = Δ/3` per unit `z`)

H1 uses **all** eligible events, so it has more events than H2. But its cluster size `m` is larger:

| `ρ̄` | DEFF, pooled (`n_all = 450`) |
|---|---|
| 0.025 | 1.44 |
| 0.05 | 1.89 |
| 0.10 | 2.78 |

| Segment, `n_all` | `σ_D` | `ρ̄` | sd(z) | P(`LB(β₁) > 0`) at Δ = 0.5% / 1% / 2% |
|---|---|---|---|---|
| Validation, 150 | 6% | 0.05 | 2 | 0.08 / 0.18 / 0.53 |
| Validation, 150 | 6% | 0.05 | 3 | 0.12 / 0.34 / 0.86 |
| Pooled, 450 | 6% | 0.05 | 2 | 0.20 / 0.50 / 0.96 |
| Pooled, 450 | 6% | 0.05 | 3 | 0.33 / 0.80 / 1.00 |
| Pooled, 450 | 8% | 0.10 | 2 | 0.12 / 0.26 / 0.66 |

- H1 can be more powerful than H2, but only under the strong linearity assumption.
- H1 is not the trading claim: it includes negative reactions (REG DR-S3).
- Under the current rule, PASS needs H1 **and** H2 **and** the momentum test, so H2 remains the binding part.

### 4.7 Dependence: what overlapping windows and shared seasons do

- **Own-symbol overlap is negligible.** Same-symbol events are about 63 sessions apart, against `H + 1 = 21` (DRAFT
  `:389`).
- **Cross-symbol overlap inside a season** is what drives `DEFF`.
  - Two windows in the same season share about 0.42–0.67 of their sessions (A5).
  - Shared market-residual and sector shocks then correlate them.
- **Weekly clustering would understate the variance.** Windows of adjacent weeks overlap (GAP `:443-444`). The
  season is the natural unit, giving only `G` ≈ 8 (2 years) or 24 (6 years) units, hence the `t` critical values
  above.
- **The standard error has a floor.** As `n → ∞` within fixed seasons:

  ```
  SE → σ_D · √(ρ̄ · PL / G)
  ```

  For `G = 24` and `σ_D = 6%`, that is 0.20%, 0.29% or 0.41% for `ρ̄` = 0.025, 0.05 or 0.10. **Adding names
  cannot push the standard error below this.** Only more seasons (more years) can. This limits path B (§7).

### 4.8 Sensitivity: where the conclusion would flip

| Conclusion | Holds over | Fails in |
|---|---|---|
| "Path A is unlikely to PASS at `Δ₂ ≤ 1%`" | the whole grid. The best corner (`n` = 72 / 144, `σ_D` 4%) gives about 0.43 × 0.75 ≈ 0.32 | — |
| "Pooled (C) cannot reliably detect 1%" | most of the grid | `σ_D ≈ 4%` with `π·ρ ≥ 0.36`: pooled P(1%) ≈ 0.89 |
| "Pooled (C) can detect 2%" | central to optimistic | `σ_D = 8%` with `π·ρ = 0.06`: P(2%) ≈ 0.38 |
| "The forward gate takes years" | the whole grid at `Δ_A ≤ 1.5%` | only `Δ_A ≥ 2%` with ≥ 30 `E+` a year gives under about 3 years |
| "`π` is 0.1–0.4" | requires event-day σ to be 1.5–4× normal (A3) | if `k ≈ 1`, then `π ≈ 0.02`, and every count above falls about 8× |

**The unknowns that decide feasibility are `π`, `ρ`, `σ_D` and `ρ̄`.** None can be estimated without data access,
which is not authorized (REG DR-GV1b).

---

## 5. Economic feasibility (kept separate from statistical significance)

**Translation (DERIVATION, under the proposed X3 stop):**
- notional per trade ≈ `0.5% / AR(s*)` of capital (`PROP :517-519`);
- annual account contribution ≈ `T × (0.5%/ĀR) × Δ₂`, with `T` = trades a year = `100·ρ·π`;
- average invested fraction ≈ `T × (0.5%/ĀR) × 21/252`.

`ĀR` is the mean reaction of `E+` events (ASSUMPTION 3–6%; `AR ≥ z0·σ`). `T` and `ĀR` move against each other: a
higher `π` means a lower average reaction among `E+` events, so the top-right corner is optimistic.

| T a year | `ĀR` | Notional per trade | Average invested | Δ₂ = 0.5% | Δ₂ = 1% | Δ₂ = 2% |
|---|---|---|---|---|---|---|
| 6 | 4.5% | 11.1% | 5.6% | 0.33%/yr | 0.67%/yr | 1.33%/yr |
| **15** | **4.5%** | **11.1%** | **13.9%** | **0.83%/yr** | **1.67%/yr** | **3.33%/yr** |
| 15 | 3.0% | 16.7% | 20.8% | 1.25%/yr | 2.50%/yr | 5.00%/yr |
| 15 | 6.0% | 8.3% | 10.4% | 0.63%/yr | 1.25%/yr | 2.50%/yr |
| 36 | 4.5% | 11.1% | 33.3% | 2.00%/yr | 4.00%/yr | 8.00%/yr |

**Caveats (all lower or blur these figures):**
- `Δ₂` is stop-free. Stops, gap exits, collisions and caps change realized returns (TE1–TE3), in an unknown
  direction.
- The notional cap `c_max` is not set (REG DR-R3), and seasonal concentration means cash can bind at peaks.
- `Δ₂` is measured relative to SPY and to the same symbols' non-event drift. The long-only account also carries the
  market exposure and any survivor drift. Survivor drift is not reliable going forward (DRAFT `:361`).
- Idle cash is assumed to earn nothing (per GAP, D15 PROVISIONAL `:861-866`).
- The figures depend on the X3 stop proposal (REG DR-X3a, OPEN). Under the draft's raw stop, sizing differs.

**Distinction:**

| | Statistically significant but not useful | Useful but not significant |
|---|---|---|
| What it means | a 0.3% net drift could reach `LB > 0` in a very large broad sample (path B), and fail `δ` | a 1% drift (about 1.7%/yr at the account level, central) has P(PASS) of about 0.04 under A, and about 0.38 under C |
| Who decides | — | the owner's `δ` (REG DR-S7b) is the economic threshold; only the owner can set it |

**Economically relevant range.** At central assumptions, about 0.5–1.5% per event is plausibly worth having
(JUDGMENT, under the approved 0.5% rule). §4 shows that this is **the range the 25-name design cannot resolve.**

---

## 6. Operational feasibility

| Item | Status | Source |
|---|---|---|
| Open decisions | 86, all OPEN, 14 of them governance gates | REG §2 |
| Data access | none authorized; research hold unrecorded; V2 isolation rules unresolved | REG DR-GV1a, DR-GV1b, DR-U6a–f |
| Per-event timing evidence | every event needs URL, retrieval time, SHA-256, a quote, a tier and a reviewer, plus a second-pass sample | PROP V6 `:566-567`; GAP T6 `:244-253` |
| Volume of events to verify | ≤ about 975 RESULTS events, 2016-04 → 2025-12 (9.75 years × 100), plus the other Item 2.02 filings to classify | DERIVATION from A1 |
| Review effort | 5 / 10 / 20 min per event (ASSUMPTION, no source) gives about 81 / 162 / 325 hours | DERIVATION |
| Earliest forward start | after 2027-01-07 16:15 ET (or later) | REG DR-U6e |
| Paper / live | blocked by D2, D10, D12, D15 and screening rows, regardless of research results | DRAFT `:460`; REG §8 |

**JUDGMENT.** The draft justified SW-A as "cheap, distinct from earlier work, and decisive" (`DRAFT :109-110`).
Under these assumptions:
- it is **not decisive** in the economically relevant range (§4–§5);
- it is **not cheap**: a large open-decision set, manual evidence work, and a multi-year forward gate.

Only "distinct" survives.

---

## 7. Research paths compared

### Path A: keep 25 mega-caps and the current sequence; accept the risk of INCONCLUSIVE

| Aspect | Assessment |
|---|---|
| Benefits | the design as drafted; two historical replications plus forward; very strict false-PASS control (about 0.001 historical) |
| Risks | P(PASS) of about 0.04 at Δ₂ = 1% and about 0.28 at 2% (central). A REJECT or INCONCLUSIVE cannot separate "no effect" from "a useful small effect". All the costs of §6 are incurred for that outcome |
| New data | EDGAR 2016–2025; a fresh SIP daily snapshot; corporate actions (all pending authorization) |
| Bias | hindsight universe; survivorship only partly controlled by the placebo; pseudo-OOS historical test; β = 1 |
| Sharia | research is unscreened (no historical point-in-time screen). Paper/live stays blocked by §8 of REG |
| Preserves the question | yes |

### Path B: expand the universe

| Aspect | Assessment |
|---|---|
| Benefits | more events. Pooled 6 years, central `π·ρ`, `σ_D = 6%`, `ρ̄ = 0.05`: P(PASS at 1%) ≈ 0.73 with 100 names, 0.87 with 250, 0.92 with 500 (DERIVATION). Point-in-time membership would reduce hindsight selection |
| Limits | the SE floor (§4.7). At `ρ̄ = 0.10`, even an unlimited universe gives P(1%) ≈ 0.77. More names cannot replace more seasons |
| New data required | (1) **point-in-time index membership**: NOT AVAILABLE in the repository (DRAFT `:343`); provider, cost and licence UNVERIFIED. (2) SIP bars for the additional names, **including delisted ones**: the endpoint was probed only for the current 26 symbols (per DRAFT `:350`), so coverage of others is UNVERIFIED. (3) Corporate actions for every name. (4) A CIK/CUSIP map at scale. (5) EDGAR filings for every issuer |
| Operational | timing-evidence work scales with names: about 325–1,300 hours at 100 names, 812–3,250 at 250, 1,625–6,500 at 500 (5–20 min per event, ASSUMPTION) |
| Bias | less hindsight if membership is truly point-in-time; delisting gaps would reintroduce survivorship. Smaller names likely have higher `σ_D` and costs (ASSUMPTION); the 5 bps cost convention may not hold |
| **Sharia** | **no historical Sharia screen exists for any universe.** Akinda gives current verdicts only, and the registry is header-only (per DRAFT `:352`, `:454`). An expanded universe would be researched **unscreened**. Screening with current verdicts is hindsight screening, and must be labelled so (GAP U3). The Akinda quota of 10 calls a day (per GAP `:711`) means one pass over N names takes about N/10 days (for example 50 days for 500); the licence must be checked before rows are committed (REG DR-SH5). A screened tradable subset may differ systematically from the research universe, so results may not transfer (INF). **Whether unscreened research is acceptable is an adviser question; this review does not assume it is.** **No historical Sharia eligibility is assumed for any added name** |
| Preserves the question | **partly.** It changes the population from "these 25 mega-caps" to a broader large-cap set. LIT [UNVERIFIED]: the drift has historically been stronger in smaller stocks, so a PASS would not establish the effect for the current universe |

### Path C: fewer statistical claims or gates, with false-positive control kept

| Aspect | Assessment |
|---|---|
| Form | (C1) one confirmatory historical segment, 2020-01 → 2025-12 (REG DR-S6 option (b)); (C2) H2 as the single primary trading claim, with H1 kept as the momentum-control vehicle (see risks); (C3) forward gate kept for "confirmed" and required before paper/live, but not required for the historical research label |
| Benefits | central P(PASS) of about 0.38 at 1%, 0.66 at 1.5% and 0.87 at 2% (against 0.04 / 0.12 / 0.28 under A). Nominal false-PASS rate about 0.043 ≤ 0.05. Same data and the same cost as A |
| Risks | one replication fewer. The historical PASS is still pseudo-OOS (nominal control only). Still underpowered below about 1.5% unless `σ_D` is small. **Dropping H1 from gating would remove the momentum-relabel test**, which is built on the H1 slope (REG DR-S7c). That would weaken a falsification condition, so C should **keep** the momentum condition rather than drop it. Relaxing `δ` gains little here (§4.3) |
| New data | as for A |
| Bias | as for A; a pooled segment mixes regimes, so report by year descriptively |
| Sharia | as for A |
| Preserves the question | yes. Same universe and hypothesis; fewer gates |

### Path D: SW-A as exploratory research, not a confirmatory trading strategy

| Aspect | Assessment |
|---|---|
| Benefits | an honest label: descriptive drift paths and intervals, no PASS claim. It would estimate the unknowns `π`, `ρ`, `σ_D` and `ρ̄`, which would make any later confirmatory design realistic |
| Risks | **it uses up 2016–2025 as a confirmatory sample**, so any later confirmation must be forward-only, which takes years (§4.5). Results may be misread as evidence. Almost all the cost of A remains: the event-timing evidence work is the same, so D is not cheap |
| New data | as for A (still needs authorization) |
| Bias | as for A, but without a gate there is more room for forking paths unless the analyses are predeclared |
| Sharia | as for A; no trading implication |
| Preserves the question | **no.** It changes the claim from a confirmatory test to a description |

### Path E: stop SW-A as a confirmatory trading-strategy project

| Aspect | Assessment |
|---|---|
| Benefits | no further design, data or verification cost. No risk to V2-MOM isolation. Consistent with the pending research hold. Owner attention is freed for other priorities (for example S1, or the `fwd-gate2` outcome). The existing documents and REG stay as a reusable record |
| Risks | a large effect (≥ about 2%), if it exists, goes untested. The design work already done is not used now |
| New data | none |
| Bias | none |
| Sharia | none |
| Preserves the question | **no.** The question stays unanswered, explicitly rather than by default |

### Summary

| Path | P(PASS) at 1% / 2% (central, historical) | Nominal false-PASS rate | Main cost | Blocked by | Preserves the question |
|---|---|---|---|---|---|
| A | 0.04 / 0.28 | ≈ 0.001 | full (§6) | authorization; 86 decisions | yes |
| B | ≈ 0.73–0.92 / ≈ 1.0 (100–500 names) | ≈ 0.05 | full × 4–20 | **point-in-time membership NA; historical Sharia screen NA**; new providers | partly |
| C | 0.38 / 0.87 | ≈ 0.043 | full (§6) | authorization; most decisions | yes |
| D | no PASS label | — | almost full | authorization | no (descriptive) |
| E | — | — | none | — | no |

**Ranking among the paths that continue:**
- **C weakly dominates A** on the 5% false-positive standard: much higher power at the same or lower nominal level.
  A is better only if the owner deliberately wants false-PASS control far below 5%.
- **D costs almost as much as C** and gives up confirmation.
- **B is blocked** by data that does not exist in the repository and by the absence of historical Sharia screening.

---

## 8. Recommendation to the owner (not a decision)

**Recommended path: E.** Stop SW-A as a confirmatory trading-strategy project now, and do not spend time resolving
the remaining register decisions.

**Reasoning (JUDGMENT, on the assumptions above):**
1. Under the design as proposed (A), even an economically useful effect of about 1% per event passes with
   probability of about 0.04. A non-PASS would therefore be uninformative about the effects that matter.
2. The best continuation on the same data (C) still detects only large effects (≥ about 1.5–2%) with reasonable
   probability. The draft itself treats such effects as unlikely for mega-caps (`DRAFT :108-110`).
3. Forward confirmation, the draft's only route to "confirmed", needs about 5 years at 2%, and about 19 years at 1%,
   at the central rate. It cannot start before 2027.
4. The cost is large and front-loaded: 86 decisions, roughly 80–325 hours of evidence work, and data authorizations.
5. The way to more power (B) is blocked by point-in-time membership and historical Sharia screening that do not
   exist. It would also change the question.

**Conditions under which the reviewer would recommend C instead.** Either:
- the owner states that the minimum effect worth detecting is `Δ_A ≥ about 2%` per event, and explicitly accepts
  that a non-PASS leaves effects of 0.5–1.5% untested; **or**
- the owner has a reason, from outside this review, to expect `σ_D ≤ about 4%` and `π·ρ ≥ about 0.3`.

Then C (one pooled 2020–2025 confirmatory segment, H2 primary, momentum condition kept, forward required before any
paper or live use) is the better way to continue. A is not.

**Reopening conditions for SW-A after E** (for the record):
- a point-in-time universe source and an adviser-accepted approach to historical screening, which would make a
  redesigned B possible; **or**
- new information that makes large effects plausible for this universe.

**Insufficient-evidence note.** The recommendation is robust across most of the assumption grid, but not in its
optimistic corner (§4.8). The deciding unknowns (`π`, `ρ`, `σ_D`, `ρ̄`) cannot be estimated without data access,
which is not authorized and is not recommended here.

**Not implied by this recommendation:**
- any change to REG entries, which all stay OPEN;
- any data access, execution or paper/live approval;
- any Sharia ruling;
- any effect on V2-MOM or `fwd-gate2`.

E maps onto REG DR-GV2 options (d) or (e). C maps onto DR-S6 (b), DR-S7a, DR-S7c and DR-S7d. The owner records the
choice.

---

## 9. Limitations of this review

- **Normal approximations** with `t` critical values; slightly optimistic for few clusters. P(PASS) for H2 is an
  upper bound, because the other ladder conditions are ignored.
- **Independence across seasons and segments** is assumed. Persistent regimes would make things worse.
- **`π`, `ρ`, `σ_D`, `ρ̄` and `PL` are assumptions.** The grid was chosen to bracket the sources' own illustrations;
  it is not an estimate.
- **The economic translation** relies on the X3 stop proposal, ignores stops, caps and costs beyond 5 bps, and treats
  `T` and `ĀR` as independent.
- **Per-event review minutes** have no source.
- **Same model family as the reviewed documents.** A human check of §4.3–§4.5 is advisable (cf. REG DR-QA1).

---

## 10. Acceptance criteria

| # | Criterion | Status | Evidence |
|---|---|---|---|
| 1 | Every calculation is explicitly assumption-based | PASS | §3.2 lists A1–A9. Every table is labelled DERIVATION on those assumptions; no data used |
| 2 | No empirical claims invented | PASS | no event counts, prices or estimates. Counts are upper-bound arithmetic (§4.1, "not counts"). Literature points are LIT [UNVERIFIED] |
| 3 | Statistical and economic feasibility distinguished | PASS | §4 (statistical) and §5 (economic), with the significant-but-useless / useful-but-insignificant contrast |
| 4 | Universe expansion does not silently assume historical Sharia eligibility | PASS | path B, Sharia row: no historical screen exists; unscreened research is flagged as an adviser question; no eligibility assumed |
| 5 | No data-access or execution approval implied | PASS | header box and §8 "Not implied" |
| 6 | All options keep their stated limitations | PASS | §7: each path lists risks, data, bias, Sharia and question-preservation. C's momentum caveat, D's sample-burning and E's forgone detection are stated |

---

## 11. Restrictions confirmation

- **Created:** `docs/sw-a-research-feasibility-review-2026-11-04.md` only. A calculator script was written to the
  session scratchpad, outside the repository.
- **Not modified:** any code, config, existing document, protocol or test.
- **Not run:** any API or network call, data acquisition, empirical event count, backtest, simulation (the script
  uses no random numbers and no data) or optimization.
- **Not opened:** Stage R, H or F data, `paper_state/`, P001, `fwd-gate2` results or DAY-26C. The preflight and
  forward-test commands were not run.
- **Read:** the five SW-A documents and REG, plus `git status`.
- **Not done:** nothing was staged, committed or pushed.
- **Operational:** `docs/sw-a-owner-decision-register-2026-11-04.md` and this file are untracked. Under REG DR-B0,
  both must be committed or removed before 2026-12-09 16:15 ET.
