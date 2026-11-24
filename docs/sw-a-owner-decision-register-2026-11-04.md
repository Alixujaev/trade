# SW-A: Owner decision register (2026-11-04)

OWNER DECISION REGISTER — NOT APPROVED FOR EXECUTION

> - This register collects every unresolved SW-A decision found in the five documents listed in §0. **It decides
>   none of them.** Every entry has status **OPEN**.
> - A "Recommended" option is a proposal. It is not an approval, an authorization or a ruling. The owner may accept,
>   change or reject it.
> - **Approving a design decision never authorizes data access, runs or trading.** §1.3 defines the four approval
>   layers.
> - Sharia questions are kept apart from statistical and trading design. They are listed in §8. This register gives
>   no ruling and labels nothing halal.
> - Where the sources disagree, the disagreement is recorded (§4). No disagreement is settled silently.
> - **V2-MOM `fwd-gate2` continues unchanged.** Nothing here touches it.
> - No code, config, protocol, test or existing document was changed. No network or API call, data acquisition,
>   backtest or optimization was run. `fwd-gate2` and its preflight were not run. Stage R, H and F data,
>   `paper_state/`, P001, `fwd-gate2` results and the DAY-26C incident records were not opened.
> - **This file is untracked when created.** It therefore adds to DR-B0.

---

## 0. Sources

| Short name | File | Status line in the file | Commit |
|---|---|---|---|
| DRAFT | `docs/sw-a-research-design-2026-11-02.md` | DRAFT — NOT APPROVED FOR EXECUTION | `80e94ad` |
| GAP | `docs/sw-a-decision-gap-audit-2026-11-03.md` | AUDIT — NOT APPROVED FOR EXECUTION | `8e7d777` |
| PROP | `docs/sw-a-p0-resolution-proposal-2026-11-03.md` | PROPOSAL — OWNER DECISIONS REQUIRED — NOT APPROVED FOR EXECUTION | `8e7d777` |
| SELF | `docs/sw-a-p0-consistency-audit-2026-11-03.md` | "INDEPENDENT AUDIT" (a self-review: see D-23) | `8e7d777` |
| REV | `docs/sw-a-independent-review-2026-11-03.md` | INDEPENDENT REVIEW — NOT APPROVED FOR EXECUTION | `8e7d777` |

**Citations:**
- `GAP :384-400` means lines 384–400 of that file.
- The five sources cite many other files: protocol amendments, D1/S1, the discovery report, the evidence inventory,
  the AAOIFI documents and code. **Those files were not re-read for this register.** A fact taken from them is
  attributed to the source document that quotes it, for example "per REV". This register did not verify it again.

**ID collisions (read carefully):**
- REV's recommended corrections C1–C15 are written **REV-C1 … REV-C15**.
- GAP's classification items C1–C7 are written **GAP C1 … GAP C7**, and their register entries are DR-C1 … DR-C7.
- REV's owner decisions are O1–O22, and its design-freeze blockers are B0–B11.
- SELF's findings keep their own IDs (U6-1 … S7-7).

**Repository state at the start of this task (FACT, `git status` and `git log`):**
- branch `feature/day-trading-research`;
- the working tree was clean;
- all five sources are tracked, committed in `80e94ad` and `8e7d777`.

---

## 1. How to read this register

### 1.1 Fields of each entry

| Field | Meaning |
|---|---|
| **Issue** | the exact open question, with source references |
| **Why** | what goes wrong if it stays open, or is decided badly |
| **Options** | the alternatives found in the sources. An option added by this register is marked *(register)* |
| **Recommended** | the register's proposal and its reasoning. It is **not approved** |
| **Disagreement** | a pointer to §4, when the sources disagree |
| **Approval** | who must decide, and at which layer (§1.3) |
| **Depends on / Blocks** | dependencies, made explicit |
| **Timing** | whether the decision can be made now, or must wait (§1.4) |

### 1.2 Priority

These follow GAP's scale (`GAP :940-945`), with one extra level for governance gates.

| Level | Meaning |
|---|---|
| **P0-G** | governance gate: it must be settled before design decisions mean anything, or before any data request |
| **P0** | a defect, or a decision that changes what is tested |
| **P1** | required to finish the design (freeze) |
| **P2** | required before data acquisition |
| **P3** | required before a backtest |
| **P4** | required before paper or live trading |

Where a later source re-rated a GAP item, the entry says so (for example, X8 (i) moved from P2 to P1; see D-16).

### 1.3 Approval layers (kept separate)

| Layer | Code | Approval at this layer permits | It does **not** permit |
|---|---|---|---|
| Research design | **DES** | deciding and freezing the SW-A protocol text | any EDGAR, price or corporate-action request; any run |
| Data access | **DATA** | the acquisitions named in a committed authorization, inside stated date bounds and paths | any computation of results; any run; trading |
| Execution | **EXEC** | running the frozen event study or simulation on authorized, frozen snapshots | paper or live trading |
| Paper / live | **PL** | paper or live trading | — |

- Basis: GAP's gates DC / DA / BT / PL (`GAP :33-40`); REV "No document reviewed authorizes any data acquisition"
  (`REV :70-71`); SELF R-U6-0 (`SELF :185-187`).
- **A decision at one layer never implies a decision at a later layer.** In particular, GV2 option (a), "design
  completion only", authorizes no data.

**Approval types:**

| Code | Meaning |
|---|---|
| OWN-C | owner choice between genuine options |
| OWN-V | owner sets a numeric value |
| OWN-F | owner approves corrected or freeze text; there is no real alternative |
| PROT | a record by the protocol owner. The sources use both "owner" and "protocol owner". This register does not assume they are the same person |
| ADV | a qualified Shari'ah adviser |
| BRK | broker confirmation |
| none | no approval needed |

### 1.4 Timing codes

| Code | Meaning |
|---|---|
| **NOW** | can be decided now from the design documents; needs no data and nothing from `fwd-gate2` |
| **NOW-SEQ** | can be decided now, but only after the listed upstream decisions |
| **AFTER-FWD2** | cannot be decided, recorded or acted on until `fwd-gate2` has a committed terminal status (§9) |
| **AFTER-AUTH** | needs information that can only be obtained after a data-access authorization (DR-GV1b) |
| **ADV-WAIT** | needs an adviser ruling. The question itself can be sent now |
| **LATER** | could be decided now, but is not needed until backtest or paper/live |

---

## 2. Summary

- **Entries:** 86. **Status:** 86 OPEN, 0 approved.
- **By priority:** P0-G 14 · P0 20 · P1 33 · P2 5 · P3 4 · P4 8 · no gate 2.
- **By timing (primary code in §5):** NOW 11 · NOW-SEQ 60 · AFTER-FWD2 2 · AFTER-AUTH 1 · ADV-WAIT 5 · LATER 7.
  Eight entries also have a secondary or conditional AFTER-FWD2 / AFTER-AUTH part: DR-U6a, U6b, U6c, U6d, T4, T7,
  GV4, X8. See §9.
- **Approval:**
  - 84 entries need owner or protocol-owner approval;
  - 1 is covered by another decision (DR-U2, via DR-S4);
  - 1 needs no approval (DR-GV5).
  - Adviser input is needed in 6 entries: DR-SH1, SH2, SH3, SH4, SH6, plus DR-X2 through DR-SH4.
  - Broker confirmation is needed in 2: DR-R6, DR-SH3.

**Highest-priority blockers:**
1. **DR-B0 (REV B0). Time-bound, and the only item here that can affect V2-MOM.** The `fwd-gate2` capture refuses
   untracked or modified tracked files (per REV `:14-15`, `:711`). The earliest capture is 2026-12-09 16:15 ET (per
   REV `:243`). This register is a new untracked file.
2. **DR-GV1a and DR-GV2 (B1).** The research hold has no committed record. Its scope (design / acquisition / runs)
   is disputed (D-05). SW-A itself is not approved at any scope.
3. **DR-U6a … DR-U6f (B2).** These are open:
   - whether V2 blind-period rules bind other families;
   - whether the v2.1 2027-01-07 rows lapsed;
   - what record ends `fwd-gate2`'s PENDING status;
   - the C17 attestation.

   **No rule authorizes any SW-A data request.**
4. **DR-S6b and DR-S7a (B6).** Per REV (DERIVATION on ASSUMPTION inputs), the proposed rule has these properties:
   - it passes a true effect of exactly `δ` with probability ≤ 0.5 per segment;
   - ≤ 0.25 over the two historical segments;
   - ≤ 0.125 with the forward gate;
   - forward confirmation may take about 2.5 to more than 20 years.

   **The owner should see this before deciding DR-GV2.**
5. **DR-S2b (B4).** The proposed `R^oo` credits dividends incorrectly when a split and a dividend fall in the same
   window (per REV).
6. **DR-GV3 and DR-GV3b (B3).** The protocol home is open. Inheriting protocol v2 §3.9 unchanged would require
   reading Stage R and Stage H files, which the draft forbids.

---

## 3. Coverage map: REV blockers B0–B11 → register entries

| Blocker (`REV :797-817`) | Register entries |
|---|---|
| B0: untracked files at the `fwd-gate2` capture | DR-B0 |
| B1: O1 (GV2), O2 (OPEN-G2) | DR-GV2, DR-GV1a |
| B2: O3–O6 with REV-C1 to REV-C5 | DR-U6a, DR-U6b, DR-U6c, DR-U6d, DR-U6e, DR-U6f, DR-U6g; DR-S9 (REV-C5) |
| B3: GV3 with the corrected inheritance list (REV-C14) | DR-GV3, DR-GV3b |
| B4: S2/S4 estimands, `R^oo` (REV-C6), placebo (REV-C7) | DR-S2, DR-S2b, DR-S4, DR-S4b |
| B5: S5, one executable inference method (REV-C8) | DR-S5 |
| B6: S6/S7 acceptance, power, segments, forward feasibility (REV-C9, O11–O14) | DR-S6, DR-S6b, DR-S7a, DR-S7b, DR-S7d, DR-S7e, DR-U6h |
| B7: momentum-relabel rule (REV-C10) | DR-S7c |
| B8: X1/X2 text, pre-open collision, live order sequence (REV-C11, O15) | DR-X1, DR-X1b, DR-X2 |
| B9: X3 guards, rounding, dividend rule, cap, risk-at-fill, metrics (REV-C12, O16, O17) | DR-X3a, DR-X3b, DR-X3c, DR-X3d, DR-X3e, DR-R3, DR-R5, DR-S1 |
| B10: T1/T2 with `T_pub` and tier-C handling (REV-C13, O18) | DR-T1, DR-T1b, DR-T2, DR-T3, DR-T6 |
| B11: every P1 item that the proposal leaves open | all 30 GAP P1 rows: §6.4, plus DR-SH2L in §8 |

**GAP §10 coverage (57 rows, `GAP :947-1005`):**

| GAP rows | Register entries |
|---|---|
| P0 (11) | GV2 → DR-GV2; S2 → DR-S2, S2b; S4 → DR-S4, S4b; S7 → DR-S7a–e; X1 → DR-X1, X1b; X2 → DR-X2; X3 → DR-X3a–e; T1 → DR-T1, T1b; T2 → DR-T2; U6 → DR-U6a–h; GV3 → DR-GV3, GV3b |
| P1 (30) | T3, T4, T5, T6, C1–C7, S1, S3, S5, S6, S8, S9, S10, X4, X5, X6, X7, X9, R3, R5, U1, U2, U3, GV4 → same-named DR entries in §6.4; SH2-L → DR-SH2L (§8) |
| P2 (5) | T7, U4, U5, X8 → same-named DR entries; GV1 → DR-GV1a (hold; re-rated, D-06) and DR-GV1b (authorization) |
| P3 (3) | R1, R2, R4 |
| P4 (7) | R6; SH1–SH6 (§8) |
| — (1) | GV5 |

**Other source items:**
- REV O1–O22: see the "Approval" and "Issue" lines of each entry; O21 → DR-B0; O22 → §8.
- SELF's 17 consolidated corrections (`SELF :500-518`) → DR-U6b, U6f, S9, U6d, TXT, X3b, X3c, X3e, R3, X3d, R5, S5,
  S7a, S7b, S7e.
- One draft decision has no GAP row: **SW4** (`z0`, `H`) → DR-SW4.

---

## 4. Recorded disagreements between sources

None of these is settled here. Each entry's "Recommended" line states which side the register leans to and why.
That lean is not a resolution.

| # | Topic | Position A | Position B (and C) | Entry |
|---|---|---|---|---|
| D-01 | Fail-closed forward default | GAP: treat DAY-22's 252-session rule (to 2027-10-08) as binding until decided (`GAP :767-768`) | PROP: DAY-22's window was replaced by the adopted v2.1, so the default is 2027-01-07 (`PROP :63-66`, `:111-115`). REV: GAP's claim is CONTRADICTED (`REV :253-255`, `:673`) | DR-U6e |
| D-02 | Forward boundary for non-V2 families | PROP: first session after max(freeze, 2027-01-07, hold-lift) (`PROP :666`) | DRAFT: after the hold ends, "not earlier than after the `fwd-gate2` evaluation" (`DRAFT :371`). D1/S1 (per REV `:307`): no data ≥ 2026-10-08 before the `fwd-gate2` evaluation | DR-U6a, DR-U6e |
| D-03 | End of the SW-A isolation obligation | PROP R-U6-1: when the segment's capture time has passed (`PROP :656-658`) | SELF: when the final evaluation is recorded (`SELF :140-141`). REV: at a committed terminal status, milestone 4 (`REV :326-329`) | DR-U6c, DR-U6f |
| D-04 | Zone X2 acquisition after 2026-12-09 | PROP: "After that, formation history only" (`PROP :665`) | SELF U6-3(ii) and REV-C1: delete it (`SELF :136-137`; `REV :721-723`) | DR-U6f |
| D-05 | Scope of the research hold | Evidence inventory: hold "all new strategy research and experiments" (per REV `:94-95`) | D1/S1: the hold covers acquisitions and runs only (per REV `:95-96`) | DR-GV1a |
| D-06 | Priority of the hold decision | GAP: GV1 is P2, blocking data acquisition only (`GAP :994`) | REV: O2 is part of B1, blocking the design freeze (`REV :803`) | DR-GV1a |
| D-07 | H1 window | GAP default (a): close-based `D(e)`, labelled an information estimand (`GAP :398-399`) | PROP (b): H1 on the traded open-to-open window (`PROP :182-193`). REV: defensible, but the owner should choose knowingly (`REV :107-109`) | DR-S2 |
| D-08 | H2 gated quantity | GAP: per-trade traded-window return (with stops) minus SPY, as a difference from a non-event baseline (`GAP :434-437`) | PROP: stop-free `Δ₂` with a symbol-matched placebo (`PROP :213-246`). REV: intention-to-treat primary, symmetric filters (`REV :516-517`, `:732-736`) | DR-S4, DR-S4b |
| D-09 | Primary inference method | GAP: calendar-time HAC (H2) plus moving-block bootstrap (H1) (`GAP :456-459`) | PROP: circular block bootstrap, `L = 2(H+1)` (`PROP :286-292`). SELF: `L = 42`, `63` or wild cluster (`SELF :381-385`). REV: earnings-season clusters with a small-cluster correction (`REV :639-644`) | DR-S5 |
| D-10 | Segment structure | DRAFT and PROP: separate validation (2020–21) and historical test (2022–25) (`DRAFT :369-370`; `PROP :385-393`) | REV: one pooled confirmatory segment, 2020-01 → 2025-12 (`REV :629-633`). GAP lists it as option (b) (`GAP :488-489`) | DR-S6 |
| D-11 | Acceptance semantics for `δ` | GAP: "`LB > δ`, or `LB > 0` with point ≥ `δ`" (owner chooses) (`GAP :513-514`). PROP: `LB > 0` and point ≥ `δ` (`PROP :379-381`) | SELF: options (a) `Δ_A`, (b) `LB > δ`, (c) drop step 6b (`SELF :467-474`). REV: declare `Δ_A`; state power for the whole rule (`REV :548-551`, `:645-656`) | DR-S7a |
| D-12 | Momentum-relabel rule | GAP: REJECT if `LB(β₁ᴹ) ≤ 0` and the `β₂` CI excludes 0 (`GAP :515-516`) | PROP: additionally requires `LB(β₁) > 0` (`PROP :348-351`). REV: require `LB(β₁ᴹ) > 0` for PASS (`REV :626`, `:746`) | DR-S7c |
| D-13 | REJECT vs INCONCLUSIVE precedence | DRAFT ordering implies REJECT first (per `PROP :377-378`) | GAP and PROP: power check before sign (`GAP :512`; `PROP :371-376`). PROP: "identical in consequence" | DR-S7d |
| D-14 | Entry-session breach | GAP (b): ignore the entry-day low; first stop check at `e+1` (`GAP :589`) | PROP (c): breach on `e` → exit at `O(e+1)` (`PROP :467`). REV O15: (c) or (d) (`REV :786`) | DR-X2 |
| D-15 | Stop basis and notional cap | GAP: raw `S = C(s*−1)` plus a notional cap (`GAP :607`) | PROP (c): abnormal-reaction stop, cap "remains useful" (`PROP :512`, `:527-528`). SELF and REV: formula correct, **cap mandatory** (`SELF :325-327`; `REV :438-441`, `:685`) | DR-X3a, DR-R3 |
| D-16 | Priority of the dividend rule for `S` | GAP: X8 (i) is P2 (`GAP :993`) | SELF X3-2 and REV: re-rate to P1 (`SELF :258-259`; `REV :467`) | DR-X3b |
| D-17 | Consistency of release and acceptance times | DRAFT: `T_rel ≤ T_acc`, and "`T_acc` alone never sets `T_rel`" (`DRAFT :148`, `:153`). PROP V4: `T_acc ≥ T_rel` (`PROP :564`) | REV: classify by `T_pub = min(T_rel, T_acc)` (`REV :170-175`). This partly relaxes the draft's "`T_acc` alone never" principle | DR-T1b |
| D-18 | β baseline status | GAP S1: β = 1 baseline, "Yes (freeze)" (`GAP :379-382`) | SELF X3-5 and REV O17: a genuine owner choice (`SELF :318-319`; `REV :788`) | DR-S1 |
| D-19 | Inheriting protocol v2 §3.9 overlap control | PROP: inherit it (`PROP :728`) | REV: CONTRADICTED by the draft's no-read rule (`REV :212-216`, `:710`) | DR-GV3b |
| D-20 | `R^oo` dividend term | PROP: "as in protocol v2 §3.4" (`PROP :134`) | REV: wrong over multi-event windows; use §11.2 share accounting (`REV :485-500`) | DR-S2b, DR-EXT1 |
| D-21 | Segment-boundary leakage scope | GAP S9: development only (`GAP :547`) | SELF U6-4: also the end of 2025 (`SELF :162-167`). REV-C5: every boundary (`REV :356-358`, `:728-729`) | DR-S9 |
| D-22 | GV3 rationale | PROP: amending v2 "could interfere" with the preflight (`PROP :711-713`) | REV: true for edits, not for a new file; the main reason is DAY-16 `:11` and §14 (`REV :204-210`) | DR-GV3 |
| D-23 | SELF's status | SELF `:3`: "INDEPENDENT AUDIT" | SELF `:13-16` and REV `:68-69`: same author; a self-review | DR-TXT |
| D-24 | Power claim | PROP: the power check certifies 80% (`PROP :311`, `:362`) | SELF S7-6 and REV: P(PASS \| `Δ₂ = δ`) ≤ 0.5 per segment; REV adds compounding (`SELF :458-466`; `REV :525-546`) | DR-S7a |
| D-25 | Cost of the 2027-01-07 boundary | PROP: "expected cost is small" (`PROP :114`, `:681-683`) | REV: UNVERIFIABLE (`REV :713`) | DR-U6e |
| D-26 | Does D12 apply? | DRAFT: D12 "does not apply" (`DRAFT :455`) | GAP X2 and REV: contradicted for entry-session stops (`GAP :577-591`; `REV :141-142`) | DR-X2, DR-SH4, DR-TXT |
| D-27 | Status of the bootstrap specification | SELF S7-2: UNSUPPORTED, ambiguous (`SELF :396`) | REV: PARTIALLY SUPPORTED, ambiguous but not contradictory (`REV :598-600`) | DR-S5 |
| D-28 | `δ_β = δ/z0` | SELF S7-5(iii): ignores the intercept (`SELF :447-449`) | REV: the formula is defensible; fix the wording (`REV :552-558`) | DR-S7e |
| D-29 | SW-A approval scope | PROP: approve for design completion only (`PROP :153`) | REV: sound framing, but consistent with the hold only if design is stated to be outside it (`REV :97-99`) | DR-GV2, DR-GV1a |

---

## 5. Master index

Columns: priority (Pri) · REV blocker (B) · approval type · layer · timing (§1.4) · main dependencies.

| ID | Decision | Pri | B | Approval | Layer | Timing | Depends on |
|---|---|---|---|---|---|---|---|
| DR-B0 | Untracked files at the `fwd-gate2` capture | P0-G | B0 | owner action | ops | NOW (deadline) | — |
| DR-GV1a | Research hold (OPEN-G2): existence, scope, lift | P0-G | B1 | OWN-C | gov | NOW | — |
| DR-GV2 | SW-A approval and scope | P0-G | B1 | OWN-C | DES | NOW-SEQ | GV1a; informed by S6b |
| DR-U6a | Do V2 blind rules bind other families; one project rule | P0-G | B2 | PROT / OWN-C | gov | NOW | GV1a |
| DR-U6b | Lapse of v2.1 §6 rows `:118-119` and C15 | P0-G | B2 | PROT | gov | NOW (if no V2 file edit) | — |
| DR-U6c | Record that ends `fwd-gate2` PENDING | P0-G | B2 | PROT | gov | NOW (define); commit AFTER-FWD2 | — |
| DR-U6d | C17 attestation, or defer the freeze | P0-G | B2 | OWN-C | gov | NOW (a) / AFTER-FWD2 (b) | — |
| DR-U6e | SW-A forward-sample start | P0-G | B2 | OWN-C / PROT | gov | NOW-SEQ | U6a, U6b, U6c, GV1a |
| DR-U6f | Isolation rule text (R-U6-0 to R-U6-4) | P0-G | B2 | OWN-F | DES | NOW-SEQ | U6a, U6c, U6e |
| DR-U6g | Ban on `paper_state/` and P001 data | P0-G | B2 | OWN-C | DES | NOW | U6a |
| DR-U6h | Forward-period length (U6-L) | P0-G | B6 | OWN-V | DES | NOW-SEQ | U6e, S6b, SW4 |
| DR-GV3 | Protocol home (standalone `SWA-1.0`) | P0-G | B3 | OWN-C | DES | NOW-SEQ | GV2 |
| DR-GV3b | Inheritance-list corrections | P0-G | B3 | OWN-F | DES | NOW-SEQ | GV3, S2b |
| DR-QA1 | Human review of `R^oo` and P(PASS) before approval | P0-G | — | OWN-C | DES | NOW | — |
| DR-S2 | H1 window | P0 | B4 | OWN-C | DES | NOW-SEQ | GV2 |
| DR-S2b | `R^oo` share accounting | P0 | B4 | OWN-F | DES | NOW-SEQ | S2, QA1 |
| DR-S4 | H2 estimand and baseline | P0 | B4 | OWN-C | DES | NOW-SEQ | S2, S2b, S1 |
| DR-S4b | Placebo specifics (matching, ITT, symmetry) | P0 | B4 | OWN-C / OWN-F | DES | NOW-SEQ | S4, X1b, SW4 |
| DR-S7a | Acceptance semantics and power alignment | P0 | B6 | OWN-C | DES | NOW-SEQ | S5, S6, S7b, QA1 |
| DR-S7b | `δ`, `δ_min`, `Δ_A` values | P0 | B6 | OWN-V | DES | NOW-SEQ (before any price) | GV2 |
| DR-S7c | Momentum-relabel rule | P0 | B7 | OWN-C | DES | NOW-SEQ | S2, S3, S10, S5 |
| DR-S7d | Decision ladder, precedence, sequencing | P0 | B6 | OWN-C | DES | NOW-SEQ | S7a, S7c, S6 |
| DR-S7e | `δ` on H1 / `δ_β` | P0 | B6 | OWN-C | DES | NOW-SEQ | S7b, SW4 |
| DR-T1 | SW-A timing vocabulary (V1–V6) | P0 | B10 | OWN-C | DES | NOW-SEQ | T2, T3, T4, T6, C1 |
| DR-T1b | `T_pub` rule vs V4 | P0 | B10 | OWN-C | DES | NOW-SEQ | T1 |
| DR-T2 | Evidence tiers; tier-C handling | P0 | B10 | OWN-C | DES | NOW-SEQ | T4 |
| DR-X1 | Exit-order correction; `E ≤ S` skip | P0 | B8 | OWN-F / OWN-C | DES | NOW-SEQ | X2, X3a |
| DR-X1b | Pre-open collision: cancel the entry | P0 | B8 | OWN-C | DES | NOW-SEQ | C6 |
| DR-X2 | Entry-session handling; live order sequence | P0 | B8 | OWN-C (+ADV via SH4) | DES | NOW-SEQ | X3a, X1b; SH4 informs |
| DR-X3a | Stop basis | P0 | B9 | OWN-C | DES | NOW-SEQ | S1, SW4 |
| DR-X3b | Dividend treatment of `S` | P0 | B9 | OWN-C | DES | NOW-SEQ | X3a |
| DR-X3c | Stop guards and tick rounding | P0 | B9 | OWN-F | DES | NOW-SEQ | X3a |
| DR-X3d | Risk-at-fill rule | P0 | B9 | OWN-C (+V) | DES | NOW-SEQ | X3a, R3 |
| DR-X3e | Market-direction claim; β diagnostics | P0 | B9 | OWN-F | DES | NOW-SEQ | X3a, S1 |
| DR-SW4 | `z0` and `H` values | P1 | — | OWN-V | DES | NOW-SEQ (before any price) | GV2 |
| DR-T3 | Session intervals; `Δ_max` | P1 | B10 | OWN-F / OWN-V | DES | NOW-SEQ | T1b |
| DR-T4 | Time-zone normalization | P1 | B11 | OWN-F | DES | NOW-SEQ; field check AFTER-AUTH | GV2 |
| DR-T5 | Exclusion threshold | P1 | B11 | OWN-C / OWN-V | DES | NOW-SEQ | T1 |
| DR-T6 | Audit trail, storage, licensing | P1 | B10 | OWN-C | DES | NOW-SEQ | GV3 |
| DR-C1 | Classification rule set | P1 | B11 | OWN-C | DES | NOW-SEQ | GV2 |
| DR-C2 | Non-2.02 results; missing quarters | P1 | B11 | OWN-C | DES | NOW-SEQ | C1 |
| DR-C3 | Fiscal period; PRELIM-then-RESULTS | P1 | B11 | OWN-C | DES | NOW-SEQ | C1 |
| DR-C4 | `8-K/A` information date | P1 | B11 | OWN-C | DES | NOW-SEQ | T1 |
| DR-C5 | BMO/AMC boundary cases | P1 | B11 | OWN-F | DES | NOW-SEQ | T1 |
| DR-C6 | INTRA and collisions timed by `T_acc` | P1 | B11 | OWN-C | DES | NOW-SEQ | T1, T1b |
| DR-C7 | σ-window exclusion | P1 | B11 | OWN-C / OWN-V | DES | NOW-SEQ | SW4 |
| DR-S1 | AR and σ details; β baseline | P1 | B9 | OWN-F / OWN-C | DES | NOW-SEQ | GV2 |
| DR-S3 | H1 sample | P1 | B11 | OWN-C | DES | NOW-SEQ | S2 |
| DR-S5 | Primary inference method | P1 | B5 | OWN-C | DES | NOW-SEQ | S4b, SW4; joint with S6 |
| DR-S6 | Segment structure; `n_min` method | P1 | B6 | OWN-C | DES | NOW-SEQ | S7b, SW4; joint with S5, S7a |
| DR-S6b | Accept a multi-year forward confirmation | P1 | B6 | OWN-C | DES | NOW | — |
| DR-S8 | Project-level multiple testing | P1 | B11 | OWN-C | DES | NOW-SEQ | GV3 |
| DR-S9 | Segment-boundary leakage | P1 | B2/B11 | OWN-C | DES | NOW-SEQ | S6, SW4, U6f |
| DR-S10 | Early-sample feature availability | P1 | B11 | OWN-F | DES | NOW-SEQ | S1 |
| DR-X4 | Missing bars at exits | P1 | B11 | OWN-F | DES | NOW-SEQ | X1 |
| DR-X5 | Simultaneous signals; cash allocation | P1 | B11 | OWN-C | DES | NOW-SEQ | X9, R3 |
| DR-X6 | Collision-scope disclosure | P1 | B11 | OWN-F | DES | NOW-SEQ | X1 |
| DR-X7 | Costs; slippage on gap and collision exits | P1 | B11 | OWN-C | DES | NOW-SEQ | X1 |
| DR-X9 | Accounting conventions | P1 | B11 | OWN-C / OWN-V | DES | NOW-SEQ | R1 |
| DR-R3 | Mandatory notional cap and `c_max` | P1 | B9 | OWN-C / OWN-V | DES | NOW-SEQ | X3a |
| DR-R5 | Gap-risk and overrun reporting | P1 | B9 | OWN-F / OWN-V | DES | NOW-SEQ | X3a, X3d |
| DR-U1 | Universe | P1 | B11 | OWN-C | DES | NOW-SEQ | GV2 |
| DR-U2 | Survivorship control | P1 | B11 | via DR-S4 | DES | NOW-SEQ | S4 |
| DR-U3 | Screened-subset reporting | P1 | B11 | OWN-C | DES | NOW-SEQ | U1 |
| DR-GV4 | Do not redefine the 2026 calendar | P1 | B11 | OWN-C | DES | NOW-SEQ; optional check AFTER-AUTH | T1 |
| DR-GV1b | Data-access authorization (SW-D) | P2 | — | OWN-C | **DATA** | AFTER-FWD2 (if GV1a as recommended) | GV1a, U6a–f, GV3 freeze, U5, U4, T7, X8 |
| DR-T7 | EDGAR terms, pagination, contact identity | P2 | — | OWN-C | DATA | NOW-SEQ (identity); terms AFTER-AUTH | GV1b |
| DR-U4 | PIT symbol → CIK/CUSIP map | P2 | — | OWN-F | DATA | AFTER-AUTH (build) | T7 |
| DR-U5 | Fresh data over Stage R/H dates; separate tree | P2 | — | OWN-C | DATA | NOW-SEQ | GV3b, S6, S9 |
| DR-X8 | Corporate-action rules for the SW-A snapshot | P2 | — | OWN-C | DATA | NOW-SEQ (rules) | U6f |
| DR-R1 | Capital basis | P3 | — | OWN-C | EXEC | LATER | — |
| DR-R2 | Open-risk cap | P3 | — | OWN-C / OWN-V | EXEC / PL | LATER | X3a |
| DR-R4 | Sector concentration | P3 | — | OWN-C | EXEC / PL | LATER | — |
| DR-GV1c | Execution authorization *(register)* | P3 | — | OWN-C | **EXEC** | LATER | freeze, GV1b |
| DR-R6 | Settlement rule | P4 | — | OWN-C + BRK | PL (EXEC if simulated) | LATER | X2 |
| DR-GV1d | Paper/live authorization *(register)* | P4 | — | OWN-C (+ADV inputs) | **PL** | LATER | §8, R6, forward gate |
| DR-TXT | Wording corrections for the next revisions | P1 | B11 | OWN-F | DES | NOW (applied in new revisions only) | — |
| DR-GV5 | Stale OPS-1 text in the draft | — | — | none | — | NOW | — |
| DR-EXT1 | Protocol v2 §3.4 carry factor (V2, outside SW-A) | — | — | PROT | V2 protocol | AFTER-FWD2 | U6c |
| DR-SH1 | D2 multi-day exit; refresh cadence | P4 | — | OWN + ADV | PL | ADV-WAIT | — |
| DR-SH2 | D10 purification ruling | P4 | — | ADV | PL | ADV-WAIT | — |
| DR-SH2L | D10 ledger fields | P1 | B11 | OWN-F | DES | NOW-SEQ | X3b |
| DR-SH3 | D15 broker checklist; idle-cash interest | P4 | — | OWN + ADV + BRK | PL | ADV-WAIT | — |
| DR-SH4 | D12 for sales at `O(e+1)` and any same-session exit | P4 | — | ADV | PL | ADV-WAIT | X2, X1b |
| DR-SH5 | Akinda licence and registry rows | P4 | — | OWN | PL | LATER | — |
| DR-SH6 | Event-driven holding confirmation | P4 | — | ADV | PL | ADV-WAIT | — |

---

## 6. Register entries

### 6.1 Governance gates (P0-G)

#### DR-B0 · Untracked files at the `fwd-gate2` capture · P0-G · B0 · ops
- **Issue:** the `fwd-gate2` capture refuses any untracked file, and any modified tracked file.
  - Per REV `:14-15`, `:711`: `stage_f.py:322-323`.
  - DRAFT OPS-1 `:470`; REV O21 `:792`.
  - FACT: at the start of this task the tree was clean, and all five SW-A documents were committed.
  - **This register is a new untracked file.**
- **Why:** this is the only item in the register that can block V2-MOM. The earliest capture is 2026-12-09 16:15 ET
  (per REV `:243`, `:301`).
- **Options:**
  - (a) the owner commits this file before the capture;
  - (b) the owner removes it;
  - (c) the owner moves it outside the repository.
  - Separately: no tracked file, including any SW-A document, is edited in place before the capture.
- **Recommended:** (a) or (b), with a margin before 2026-12-09 that the owner sets.
  - Revisions of SW-A documents before the capture should be **new** files, committed promptly, not edits of tracked
    files.
  - Reasoning: a modified tracked file also makes the capture refuse (per REV `:711`).
- **Approval:** an owner action (operational, not a design decision). Layer: none.
- **Depends on:** — **Blocks:** the `fwd-gate2` capture (V2), not SW-A design.
- **Timing:** NOW. **Hard deadline: 2026-12-09 16:15 ET.**

#### DR-GV1a · Research hold (OPEN-G2): existence, scope, lift condition · P0-G · B1
- **Issue:**
  - The hold exists only as a recommendation and by reference. No committed owner record was found
    (`REV :332-334`; `SELF :172-176`).
  - Its scope is disputed (D-05). Its lift condition is undefined.
  - Sources: GAP GV1 `:903-907`; REV O2 `:773`; SELF U6-5 `:170-190`.
- **Why:**
  - GV2 option (a) is consistent with the hold only if design work is stated to be outside it (`REV :97-99`).
  - Without a record, no data authorization can be issued (R-U6-0, `SELF :185-187`).
- **Options:**
  - (a) no hold;
  - (b) a hold on acquisitions and runs only, so design work is permitted (D1/S1 reading);
  - (c) a hold on all new research, including design (inventory reading);
  - (d) another scope.
  - Lift condition:
    - (i) `fwd-gate2` terminal status committed (DR-U6c);
    - (ii) a date;
    - (iii) a separate owner memo.
- **Recommended:** (b), with lift condition (i). The lift does **not** itself authorize data: DR-GV1b remains
  separate. Record it as a committed owner decision.
  - Reasoning:
    - it matches the inventory's timing (hold until the `fwd-gate2` evaluation);
    - it keeps acquisitions and runs fail-closed;
    - it makes GV2 (a) consistent.
  - If the owner chooses (c), all SW-A design work, including this register, is paused, and DR-U6d becomes the
    controlling question.
- **Disagreement:** D-05, D-06.
- **Approval:** OWN-C. Layer: governance. It precedes DES and DATA.
- **Depends on:** — **Blocks:** DR-GV2, DR-U6e (hold-lift term), DR-GV1b, and every DATA entry.
- **Timing:** NOW.

#### DR-GV2 · SW-A approval and scope · P0-G · B1
- **Issue:** SW-A is not approved as the swing priority at any scope.
  - Sources: DRAFT SW-0 `:471` ("or not"); GAP GV2 `:909-911`; PROP §2.1 `:143-160`; REV O1 `:772`, `:91-99`.
- **Why:** every design entry is worth deciding only if SW-A goes ahead.
- **Options:**
  - (a) design completion only (no data and no EDGAR access);
  - (b) full approval, including data once GV1 and U6 allow it;
  - (c) prioritize S1 instead;
  - (d) park all new swing research until after the `fwd-gate2` evaluation;
  - (e) do not pursue SW-A (DRAFT "or not").
- **Recommended:** (a), **but only after the owner has read DR-S6b.**
  - Reasoning: design work uses no data.
  - REV's findings mean that the likely value of the full programme is low:
    - P(PASS at `δ`) ≤ 0.25 over the historical sequence;
    - a forward confirmation possibly years away.

    The owner should weigh (a) against (c), (d) and (e) knowing this.
- **Disagreement:** D-29.
- **Approval:** OWN-C. Layer: DES. **Approving (a) authorizes no data.**
- **Depends on:** DR-GV1a (scope statement); informed by DR-S6b.
- **Blocks:** every DES entry in §6.2–§6.4.
- **Timing:** NOW-SEQ.

#### DR-U6a · Jurisdiction: do V2 blind-period rules bind non-V2 families? One project-level rule · P0-G · B2
- **Issue:**
  - No written rule says whether V2 restrictions bind other families. Per REV, DAY-16 `:11` says v2 governs only
    v2 families. V2 rules reach SW-A only through shared data: the same 25 symbols plus SPY (`REV :283-288`,
    `:335-336`).
  - D1/S1 and PROP set different boundaries (`REV :309-310`).
  - Sources: REV O3 `:774`, REV-C3 `:725`; GAP U6 option (b) `:765-766`.
- **Why:** SW-A data dated inside a V2 blind segment would reveal much of that segment's outcome
  (`PROP :648-649`, INF).
- **Options:**
  - (a) one project-level rule: no non-V2 family acquires, computes on or inspects data dated inside a PENDING V2
    segment until that segment's terminal status is committed. Plus one date boundary for all non-V2 families;
  - (b) leave it to each family's protocol (SW-A and D1/S1 separately);
  - (c) state explicitly that V2 rules do not bind other families (GAP U6 (b)).
- **Recommended:** (a). Reasoning:
  - the leakage channel is the shared data, not the family label;
  - one rule removes the D1/S1 / SW-A mismatch.
- **Disagreement:** D-02.
- **Approval:** PROT / OWN-C. Layer: governance.
- **Depends on:** DR-GV1a. **Blocks:** DR-U6e, DR-U6f, DR-U6g, and the D1/S1 boundary (outside SW-A).
- **Timing:** NOW, as a **new standalone record**.
  - If recording it would require editing any existing V2 protocol file, that edit waits (§9).
  - REV notes that a new file in a new folder is not checked by the code it read, but `protocol_identity()` was
    not read (UNVERIFIED, `REV :205-207`).

#### DR-U6b · Lapse of v2.1 §6 rows `:118-119` and C15 · P0-G · B2
- **Issue:**
  - v2.2 superseded the `fwd-gate` **segment** but left v2.1 rows `:118-119` and C15 textually in force. They name
    2027-01-07 16:15 ET.
  - Whether they lapsed is UNRESOLVED.
  - Sources: SELF U6-2 `:95-119`; REV `:257-271`, O4 `:775`.
- **Why:** this decides whether SW-A data dated after 2026-12-09 can ever be touched before 2027-01-07 16:15 ET.
- **Options:**
  - (a) record that they lapsed with `fwd-gate`;
  - (b) record that they remain binding until 2027-01-07 16:15 ET;
  - (c) leave it unrecorded, in which case it is treated as binding (fail-closed).
- **Recommended:**
  - Record a decision explicitly.
  - For non-V2 families, (b) is the fail-closed choice.
  - What the rows mean for V2 itself is a V2 protocol question, outside this register.
- **Approval:** PROT. Layer: governance (V2 protocol).
- **Depends on:** — **Blocks:** DR-U6e, DR-U6f.
- **Timing:** NOW if recorded as a new append-only file (v2.2 itself was append-only, per REV `:263`). AFTER-FWD2
  if it requires editing v2.1 files.

#### DR-U6c · The record that ends `fwd-gate2`'s PENDING status · P0-G · B2
- **Issue:**
  - No document defines the terminal-status record.
  - Per REV, the code reads status from the adoption JSONs, so `fwd-gate2` stays PENDING until a new committed record
    changes it.
  - The v2.1 precedent is a status, a registry entry, a report, then an owner sign-off (`REV :320-324`).
  - Sources: REV O5 `:776`, `:312-329`.
- **Why:** SW-A's isolation should end at this record, not at the capture (D-03). Without a defined record, the end
  condition cannot be written.
- **Options:**
  - (a) define it now, following the v2.1 precedent: status, registry entry, report, owner sign-off, and who commits
    it;
  - (b) define it at evaluation time;
  - (c) treat the capture as the end (PROP R-U6-1). REV finds this CONTRADICTED by its own purpose (`REV :676`).
- **Recommended:** (a). Reasoning: SW-A's end condition, and the GV1a lift condition, can then be written now.
- **Disagreement:** D-03.
- **Approval:** PROT.
- **Depends on:** — **Blocks:** DR-U6f, DR-U6e, DR-GV1a (lift), DR-GV1b, DR-EXT1.
- **Timing:** definition NOW; the record itself AFTER-FWD2.

#### DR-U6d · C17 attestation, or defer the SW-A freeze · P0-G · B2
- **Issue:**
  - Per SELF, DAY-22 §3.2.4, extended by v2.1 C17, forbids using blind-period observations to propose protocol
    changes, branch forks or new strategy variants.
  - All SW-A documents (and this register) are dated inside the `fwd-gate2` sample.
  - No attestation exists.
  - Sources: SELF U6-6 `:192-212`; REV O6 `:777`, `:337-339`.
- **Why:** it is a governance precondition of the SW-A freeze.
- **Options:**
  - (a) the owner commits an attestation that the SW-A design uses no blind-period observation;
  - (b) defer the SW-A freeze commit until after the `fwd-gate2` terminal record.
- **Recommended:** (a), **if and only if the owner can attest it truthfully.** The register cannot attest on the
  owner's behalf. (b) is the fallback.
  - INF: given the number of open entries, a freeze before mid-December 2026 is unlikely in any case, so (b) may
    cost little.
- **Approval:** OWN-C. The attestation must be the owner's.
- **Depends on:** — **Blocks:** the timing of the DR-GV3 freeze commit.
- **Timing:** NOW for (a); AFTER-FWD2 for (b).

#### DR-U6e · SW-A forward-sample start · P0-G · B2
- **Issue:** the first event session eligible for the SW-A forward gate.
  - Sources: GAP U6 `:749-769`; PROP §2.10 `:650-683`; REV `:290-310`; DRAFT `:371`.
- **Why:** the forward test is the draft's only confirmatory test (`DRAFT :371`, `:443`). The wrong start could touch
  V2 blind data.
- **Options:**
  - (a) the first session after the `fwd-gate2` capture and evaluation;
  - (b) the first session after max(SW-A freeze, 2027-01-07 16:15 ET, hold-lift) (PROP);
  - (c) after 2027-10-08 (GAP's fail-closed default; it rests on DAY-22, which later sources say v2.1 replaced);
  - (d) another date set by the protocol owner.
- **Recommended:** (b), extended per REV with "and the `fwd-gate2` terminal record committed". That is: the first
  session after max(SW-A freeze commit, 2027-01-07 16:15 ET, hold-lift, `fwd-gate2` terminal record).
  - Reasoning: it stays fail-closed against both DR-U6b and DR-U6c, whichever way they are decided.
  - PROP's claim that this costs little is UNVERIFIABLE (D-25).
- **Disagreement:** D-01, D-02, D-25.
- **Approval:** OWN-C / PROT.
- **Depends on:** DR-U6a, DR-U6b, DR-U6c, DR-GV1a.
- **Blocks:** DR-U6h, the forward gate (DR-S7d), and the forward part of DR-GV1b.
- **Timing:** NOW-SEQ. It takes effect no earlier than 2027-01-07 16:15 ET.

#### DR-U6f · Isolation rule text (R-U6-0 to R-U6-4) · P0-G · B2
- **Issue:** PROP's rules contain these defects:
  - three different end conditions (SELF U6-3 `:121-145`);
  - no R-U6-0 non-authorization rule (SELF U6-5 `:185-190`);
  - zone X2 permits acquisition after 2026-12-09 (D-04);
  - "used" is a weaker verb than "acquired, computed or inspected".
  - REV-C1 and REV-C2 `:721-724`.
- **Why:** the text, read alone, could be taken as permission (`SELF :182-183`).
- **Options:**
  - (a) adopt the corrections:
    - R-U6-0: no rule authorizes any request until OPEN-G2 is decided and a GV1 / SW-D authorization is recorded;
    - R-U6-1 ends at the committed terminal status;
    - the three verbs are used throughout;
    - zone X2's acquisition permission is deleted, so data dated ≥ 2026-10-08 is acquired only in the single forward
      acquisition (R-U6-4);
    - R-U6-3 (drop incidental records dated ≥ 2026-10-08 before persistence) is kept;
  - (b) keep PROP's text.
- **Recommended:** (a). There is no substantive alternative once DR-U6e is chosen.
- **Disagreement:** D-03, D-04.
- **Approval:** OWN-F.
- **Depends on:** DR-U6a, DR-U6c, DR-U6e. **Blocks:** the DR-GV3 freeze, DR-GV1b, DR-X8 (request bounds).
- **Timing:** NOW-SEQ.

#### DR-U6g · No SW-A use of `paper_state/` or P001 data · P0-G · B2
- **Issue:**
  - No rule forbids another family from using P001 / `paper_state/` market data.
  - Per REV, v2.3 separates them only from `fwd-gate2` evidence.
  - Per REV, P001 continues indefinitely.
  - Sources: REV `:57-58`, `:341-342`, REV-C4 `:726-727`.
- **Why:** this is a third path into blind-period data, outside the Stage F guards.
- **Options:**
  - (a) forbid any SW-A use of `paper_state/` or V2-MOM-P001 data, at any date;
  - (b) allow it after the P001 seal ends.
- **Recommended:** (a). Reasoning:
  - SW-A has its own single forward acquisition (R-U6-4);
  - P001 continues indefinitely, so a date-based exception never closes cleanly.
- **Approval:** OWN-C.
- **Depends on:** DR-U6a. **Blocks:** the DR-GV3 freeze.
- **Timing:** NOW.

#### DR-U6h · Forward-period length (U6-L) · P0-G · B6
- **Issue:** PROP sets no default (`PROP :793`); the period is acquired once at its end (R-U6-4, `PROP :675-677`).
  REV O14 `:785`.
- **Why:**
  - It fixes when the forward gate can be evaluated.
  - REV's feasibility arithmetic (DR-S6b) suggests that a short period cannot reach `n_min`.
- **Options:** a value set by the owner at the freeze. **No source proposes a number.**
- **Recommended:** no value is recommended. Set it together with DR-S6b, from the expected forward `E+` event rate.
- **Approval:** OWN-V.
- **Depends on:** DR-U6e, DR-S6b, DR-SW4. **Blocks:** the forward gate.
- **Timing:** NOW-SEQ, at the freeze.

#### DR-GV3 · Protocol home · P0-G · B3
- **Issue:** SW-A is not a protocol v2 family. It needs:
  - its own frozen protocol;
  - a machine-readable twin;
  - a config SHA-256;
  - experiment IDs;
  - a registry.

  Sources: GAP GV3 `:913-920`; PROP §2.11 `:699-743`; REV `:191-221`.
- **Why:** without a protocol home, no decision here can be frozen or enforced.
- **Options:**
  - (a) a standalone `SWA-1.0`;
  - (b) a protocol v2 amendment adding a fourth family;
  - (c) informal, with no freeze.
- **Recommended:** (a). Reasoning, per REV:
  - "v2 governs only the v2 families" (DAY-16 `:11`);
  - §14 trial counting;
  - (b) would edit V2 files, which makes the capture refuse while `fwd-gate2` is pending.
- **Disagreement:** D-22 (the rationale only; both sources prefer (a)).
- **Approval:** OWN-C.
- **Depends on:** DR-GV2.
- **Blocks:** the freeze of every DES entry; DR-S8 (registry); DR-T6.
- **Timing:** NOW-SEQ. The freeze-commit date is subject to DR-U6d and DR-B0.

#### DR-GV3b · Corrections to the inheritance list · P0-G · B3
- **Issue (REV-C14, `REV :211-221`, `:758-762`):**
  - (i) Protocol v2 §3.9 overlap control, inherited unchanged, would require reading Stage R/H files. `DRAFT :375`
    forbids that.
  - (ii) The §3.4 dividend carry formula is defective over multi-event windows (DR-S2b).
  - (iii) Reusing v2.4 rule 2 must not read Stage R data. Whether its entity set is a constant is UNVERIFIED.
- **Why:** inheriting these unchanged would breach the no-read rule, or import an accounting error.
- **Options:**
  - (a) restrict §3.9 to SW-A's own snapshots, do not inherit §3.4's carry formula unchecked, and confirm that v2.4
    reuse reads no Stage R data;
  - (b) inherit as PROP lists.
- **Recommended:** (a). Item (iii) needs a code read before the freeze. That is a read of code, not of data.
- **Disagreement:** D-19, D-20.
- **Approval:** OWN-F.
- **Depends on:** DR-GV3, DR-S2b. **Blocks:** the DR-GV3 freeze; DR-U5.
- **Timing:** NOW-SEQ.

#### DR-QA1 · Human review before approving the key derivations · P0-G
- **Issue:**
  - REV recommends a human review of its §3.3.2 (`R^oo`) and §3.3.3 (P(PASS)) (`REV :852-854`).
  - All five sources come from the same model family. SELF says it had the same author as PROP (`SELF :13-16`).
- **Why:** two P0 decisions (DR-S2b, DR-S7a) rest on algebra that no human has checked.
  - This register re-did the arithmetic of REV's P(PASS) at `n_min` (`1.645·SE ≈ 0.66·δ < δ`, so P ≈ 0.5) and of the
    `R^oo` example (0.8% credited against 0.2% received). Both were consistent.
  - That check is not a substitute for a human review.
- **Options:**
  - (a) commission a human review of the two derivations before approving DR-S2b or DR-S7a;
  - (b) proceed without one.
- **Recommended:** (a).
- **Approval:** OWN-C.
- **Depends on:** — **Blocks (soft):** approval of DR-S2b, DR-S7a.
- **Timing:** NOW.

---

### 6.2 P0 research design

#### DR-S2 · H1 drift window vs traded window · P0 · B4
- **Issue:**
  - The draft's `D(e) = Σ_{k=s*+1}^{s*+H} AR(k)` spans `C(s*) → C(s*+H)`.
  - The trade spans `O(s*+1) → O(s*+1+H)`.
  - Sources: GAP S2 `:384-400`; PROP §2.2 `:164-200`; REV `:101-111`, O7 `:778`.
- **Why:** P1 could pass on the overnight move `C(s*) → O(s*+1)`, which no market-on-open order can earn.
- **Options:**
  - (a) keep the close-based `D(e)` for H1, labelled an information estimand;
  - (b) H1 on the traded window, `AR^oo(e, x)`, reporting the overnight `G(e)` and `D^cc` without gating on them;
  - (c) gate on both;
  - (d) a close-based CAR from `C(s*+1)`.
- **Recommended:** (b).
  - Reasoning: SW-A is a trading hypothesis, and (b) ties H1 to the only window that can be monetized.
  - Per REV, this changes the question from "does drift exist after the decision close" to "does tradable drift
    exist". The owner should accept that change knowingly.
- **Disagreement:** D-07.
- **Approval:** OWN-C.
- **Depends on:** DR-GV2.
- **Blocks:** DR-S2b, DR-S3, DR-S4, DR-S5, DR-S6, DR-S7c.
- **Timing:** NOW-SEQ.

#### DR-S2b · `R^oo` share accounting · P0 · B4
- **Issue:**
  - PROP defines the dividend carry as `D(a,b) = Σ_u d(u)·Π_{v∈(u,b]} q(v)`, "as in protocol v2 §3.4"
    (`PROP :134-135`).
  - Per REV, protocol §11.2 credits `d(u)·Π_{v∈(a,u)} q(v)`, which uses the splits *before* `u`.
  - The two agree only when no split falls in `(a,b]` other than on `u`.
  - Sources: REV `:485-500`, REV-C6 `:730-731`, claim 23 `:693`.
- **Why:** under an ASSUMPTION example (a 0.2% dividend followed by a 4-for-1 split), the error overstates `R^oo` by
  0.6 percentage points. That is of the order of a plausible `δ`.
- **Options:**
  - (a) PROP's formula;
  - (b) explicit share-count accounting per protocol §11.2, with unit tests for "dividend then split" and "split then
    dividend".
- **Recommended:** (b). There is no real alternative if the algebra holds; see DR-QA1.
- **Disagreement:** D-20.
- **Approval:** OWN-F.
- **Depends on:** DR-S2, DR-QA1.
- **Blocks:** DR-S4, DR-S5, DR-S6, DR-GV3b (ii).
- **Timing:** NOW-SEQ.
- **Note:** the matching question for V2's own §3.4 is DR-EXT1, which is outside SW-A.

#### DR-S4 · H2 estimand and the non-event baseline · P0 · B4
- **Issue:**
  - P2, "mean net drift", is undefined.
  - On this survivor universe a positive long-only mean is expected without any skill (per GAP, protocol v2 §13.B).
  - Sources: GAP S4 `:417-438`; PROP §2.3 `:204-265`; REV `:113-118`, `:502-523`.
- **Why:** without a baseline, a PASS can reflect hindsight universe selection.
- **Options:**
  - (a) no baseline;
  - (b) an unmatched pooled placebo;
  - (c) a symbol-matched placebo with a stop-free `Δ₂` (PROP);
  - (d) a symbol × year placebo;
  - (e) a within-event contrast;
  - (f) per-trade returns with stops, relative to the placebo (GAP).
- **Recommended:** (c), with the DR-S4b corrections.
  - Reasoning: stops are defined by the reaction and cannot be applied symmetrically to placebo windows
    (`PROP :241-246`).
  - Stop-path results belong to TE1–TE3.
- **Disagreement:** D-08.
- **Approval:** OWN-C.
- **Depends on:** DR-S2, DR-S2b, DR-S1 (β).
- **Blocks:** DR-S4b, DR-S5, DR-S6, DR-S7a, DR-U2.
- **Timing:** NOW-SEQ.

#### DR-S4b · Placebo specifics · P0 · B4
- **Issue (REV-C7 `:732-736`, O9 `:780`; `REV :502-523`):**
  - (i) matching: symbol, or symbol × year;
  - (ii) primary: intention-to-treat (all `E+`, full window) or collision-excluded. The collision exclusion conditions
    on future filings;
  - (iii) the filters are asymmetric: events exclude Item 2.02 **filings**, placebos exclude only **events**;
  - (iv) whether `w_i` is recomputed per bootstrap replicate;
  - (v) disclosure that the null is joint;
  - (vi) the placebo exclusion distance `H + 2` (ASSUMPTION, `PROP :259-260`).
- **Why:**
  - (ii) and (iii) can bias `Δ₂` in an unknown direction (`REV :512-515`).
  - The text says the filter applies "alike", but the formulas do not (D-25 in REV's claim 25 `:695`).
- **Options:** as listed for each point.
- **Recommended:**
  - symbol matching;
  - ITT primary, with collision exclusion as a sensitivity run;
  - symmetric filters;
  - `w_i` per replicate;
  - disclose the joint null;
  - keep `H + 2`, labelled ASSUMPTION.
- **Approval:** OWN-C for (i), (ii) and (vi); OWN-F for (iii)–(v).
- **Depends on:** DR-S4, DR-X1b, DR-SW4. **Blocks:** DR-S5, DR-S6.
- **Timing:** NOW-SEQ.

#### DR-S7a · Acceptance semantics and power alignment · P0 · B6
- **Issue:**
  - PROP's power check certifies 80% power for `LB > 0`, but the binding PASS condition is "point ≥ `δ`".
  - Per REV (DERIVATION, normal approximation), P(PASS | `Δ₂ = δ`) is:
    - ≤ 0.5 per segment;
    - ≤ 0.25 over two historical segments;
    - ≤ 0.125 with the forward gate.
  - Sources: PROP §2.4.2/§2.4.5 `:303-381`; SELF S7-4, S7-6 `:426-478`; REV `:525-564`, O12 `:783`, REV-C9
    `:739-745`; GAP S7 `:498-519`.
- **Why:** the rule as written is very strict at the null (P(PASS | 0) ≈ 0.006 at `n_min`) and weak at `δ`. The
  label "underpowered" refers to a condition that does not decide PASS.
- **Options:**
  - (a) keep "`LB > 0` and point ≥ `δ`", declare a design alternative `Δ_A > δ`, and state power for the whole rule
    at `Δ_A`;
  - (b) `LB(Δ₂) > δ`;
  - (c) drop step 6b and use `δ` only for power. This reverses GAP's S7 requirement.
- **Recommended:** (a). Also:
  - tabulate P(PASS) at {0, `δ_min`, `Δ_A`}, per segment and over the whole sequence;
  - "INCONCLUSIVE (underpowered)" must refer to the actual rule.
  - Reasoning: it keeps `δ` in acceptance, as GAP requires, and makes the power statement true. (b) would almost
    never pass under the power arithmetic (`PROP :380-381`).
- **Disagreement:** D-11, D-24.
- **Approval:** OWN-C.
- **Depends on:** DR-S5, DR-S6 (decided jointly), DR-S7b, DR-QA1.
- **Blocks:** DR-S7d, the DR-GV3 freeze.
- **Timing:** NOW-SEQ.

#### DR-S7b · Values of `δ`, `δ_min` and `Δ_A` · P0 · B6
- **Issue:** these are owner-set, and no source proposes a value.
  - Sources: DRAFT SW3 `:477`, `:401`; PROP §2.4.3 `:333-341`; SELF S7-5(ii) `:442-446`; REV O12.
- **Why:** they fix `n_min` and acceptance.
- **Constraints recorded in the sources:**
  - `δ > 2s` (`DRAFT :401`);
  - `δ > 0.10%` makes the 10 bps step redundant (`PROP :338-340`);
  - the LB-binding sizing formula is valid only if `Δ_A ≥ 1.512·δ` (`REV :549`);
  - `δ` must not be informed by development data (`GAP :468-469`).
- **Options:** owner values.
- **Recommended:**
  - no number;
  - write the account-level translation (about `n_trades/yr × (0.005/mean AR) × Δ₂`, `SELF :443-444`) next to the
    chosen values.
- **Approval:** OWN-V.
- **Depends on:** DR-GV2. **Blocks:** DR-S6, DR-S7a, DR-S7e.
- **Timing:** NOW-SEQ. **It must be fixed before any price is read.**

#### DR-S7c · Momentum-relabel rule · P0 · B7
- **Issue:** the draft's "momentum relabel" has no operational test. Three versions are proposed (D-12).
  - Sources: GAP `:515-516`; PROP §2.4.4 `:343-355`; REV `:622-626`, REV-C10 `:746`, O13 `:784`.
- **Why:**
  - Under PROP's rule, if collinearity makes both `β₁ᴹ` and `β₂` insignificant, PASS can proceed.
  - Per REV, the discovery report's falsification test says the effect "disappears after controlling".
- **Options:**
  - (a) PROP's three-part relabel condition;
  - (b) GAP's two-part condition;
  - (c) PASS requires `LB(β₁ᴹ) > 0`.
- **Recommended:** (c). Reasoning: it matches the stated falsification test and closes the collinearity gap.
- **Disagreement:** D-12.
- **Approval:** OWN-C.
- **Depends on:** DR-S2, DR-S3, DR-S10, DR-S5. **Blocks:** DR-S7d.
- **Timing:** NOW-SEQ.

#### DR-S7d · Decision ladder, precedence and sequencing · P0 · B6
- **Issue:**
  - The order of outcomes;
  - whether a non-PASS stops the sequence;
  - which segments RESEARCH-PASSED requires;
  - the optional label "H1-SUPPORTED / H2-INCONCLUSIVE";
  - the step-7 TE1 condition;
  - that INCONCLUSIVE can be revisited only with new forward events.

  Sources: PROP §2.4.5–§2.4.6 `:357-405`; GAP S7 `:504-509`; DRAFT §7.7 `:435-445`.
- **Why:** an incomplete rule leaves room to read results after they are known.
- **Options:**
  - power-first precedence (GAP, PROP) or REJECT-first (implied by the draft);
  - adopt the optional label or not.
- **Recommended:**
  - PROP's ladder, amended by DR-S7a and DR-S7c;
  - any non-PASS stops the sequence;
  - do **not** adopt the optional label (PROP's own recommendation, `PROP :394-396`).
- **Disagreement:** D-13. PROP notes that the consequence is identical.
- **Approval:** OWN-C.
- **Depends on:** DR-S7a, DR-S7c, DR-S6 (segment structure). **Blocks:** the DR-GV3 freeze.
- **Timing:** NOW-SEQ.

#### DR-S7e · `δ` on H1 and `δ_β = δ/z0` · P0 · B6
- **Issue:** H1 has an intercept, so the drift predicted at `z0` is `β₀ + β₁·z0`.
  - Sources: SELF S7-5(iii) `:447-449`; REV `:552-558`.
- **Why:** it sets `n_min,1`.
- **Options:**
  - (a) keep `δ_β = δ/z0`, reworded as "the predicted drift **difference** between `z = 0` and `z = z0` equals `δ`";
  - (b) drop `δ` from H1 and declare a separate slope of interest;
  - (c) set `δ_β` directly.
- **Recommended:** (a). Per REV, the formula is defensible and only the wording is wrong.
- **Disagreement:** D-28.
- **Approval:** OWN-C.
- **Depends on:** DR-S7b, DR-SW4. **Blocks:** DR-S6.
- **Timing:** NOW-SEQ.

#### DR-T1 · SW-A timing vocabulary (`SWA_VERIFIED`, V1–V6) · P0 · B10
- **Issue:**
  - No file defines `VERIFIED`.
  - The draft's SW-T would redefine the 2026 file's semantics retroactively.
  - Sources: DRAFT U2 `:62`, SW-T `:472`; GAP T1 `:139-153`; PROP §2.8 `:542-589`; REV `:155-179`.
- **Why:** `s*` drives `z`, the entry, the stop and the sizing all at once.
- **Options:**
  - (a) the draft's §2.3 as written, including the retroactive clause;
  - (b) a new `SWA_VERIFIED` / `SWA_UNRESOLVED` vocabulary with V1–V6 and reason codes;
  - (c) redefine the 2026 `VERIFIED` (rejected under GV4).
- **Recommended:** (b). It replaces SW-T's retroactive clause.
- **Approval:** OWN-C.
- **Depends on:** DR-T2, DR-T3, DR-T4, DR-T6, DR-C1.
- **Blocks:** DR-T1b, DR-T5, DR-C4–C6, DR-GV4, the event-table hash, DR-S6 counts.
- **Timing:** NOW-SEQ.

#### DR-T1b · `T_pub = min(T_rel, T_acc)` vs V4 · P0 · B10
- **Issue:**
  - V4 requires `T_acc ≥ T_rel`.
  - Per REV, AMC acceptances in the 2026 CSV start at 16:01:35. A release stating "4:05 p.m." accepted at 16:01
    would fail V4 and be excluded.
  - Sources: REV `:170-175`, REV-C13 `:756-757`; PROP V4 `:564`.
- **Why:** genuine events would be excluded over clock differences of minutes.
- **Options:**
  - (a) V4 as in PROP;
  - (b) classify the session from `T_pub = min(T_rel, T_acc)`; mark UNRESOLVED only when the two imply different
    session classes, and count those.
- **Recommended:** (b), with two caveats the owner should accept knowingly:
  - it rests on a LIT [UNVERIFIED] premise that an 8-K is disseminated at or shortly after acceptance;
  - it partly relaxes the draft's principle that "`T_acc` alone never sets `T_rel`" (D-17).
- **Disagreement:** D-17.
- **Approval:** OWN-C.
- **Depends on:** DR-T1. **Blocks:** DR-T3, DR-C6.
- **Timing:** NOW-SEQ.

#### DR-T2 · Evidence tiers and tier-C handling · P0 · B10
- **Issue:**
  - The sources are not ranked.
  - Newswire and call times are not addressed.
  - REV notes that what a disagreement with a tier-C item does is unstated.
  - Sources: GAP T2 `:155-177`; PROP §2.9 `:593-628`; REV `:181-186`, REV-C13.
- **Why:** it sets the exclusion rate and how uneven it is across periods.
- **Options:**
  - Tier set: {exhibit}, {+IR}, {+newswire}, {+`T_acc`-only}.
  - Conflicts: "precedence overrides" or "a conflict means UNRESOLVED".
  - Tier-C disagreement: (i) log and count only; (ii) UNRESOLVED when tier C implies a different session class.
- **Recommended:**
  - PROP's table: 1a/1b exhibit > 2 IR > 3 newswire; C corroborates only;
  - precedence fills absence but never overrides a contradiction;
  - `TACC_ONLY` as a sensitivity run only;
  - tier-C (ii). Reasoning: a call time that contradicts the session class signals an evidence error. This follows
    V5's "never override a contradiction".
  - Tier-3 historical access and licensing remain UNVERIFIED (DR-T7, DR-T6).
- **Approval:** OWN-C.
- **Depends on:** DR-T4. **Blocks:** DR-T1, DR-T5, DR-T6, DR-T7.
- **Timing:** NOW-SEQ.

---

### 6.3 P0 execution design

#### DR-X1 · Exit order on the time-exit session; the `E ≤ S` entry skip · P0 · B8
- **Issue:**
  - The draft checks the intraday low before the time exit, so it can record a stop fill after the position closed
    at `O(x)`.
  - The draft's `E ≤ S` skip conditions a market-on-open order on its own fill, which is not executable.
  - Sources: GAP X1 `:567-575`; PROP §2.5 `:409-449`; REV `:126-136`.
- **Why:** it biases TE1–TE3 losses and miscounts stop exits.
- **Options:**
  - Ordering: none; this is a correction.
  - `E ≤ S`: (a) fill, then treat it as an entry-session breach (`GAP_AT_ENTRY`, exit at `O(e+1)`); (b) keep the
    skip, labelled non-executable, as a sensitivity run only.
- **Recommended:** PROP's corrected algorithm, with (a).
- **Approval:** OWN-F for the ordering; OWN-C for `E ≤ S`.
- **Depends on:** DR-X2, DR-X3a.
- **Blocks:** TE1–TE3, DR-X4, DR-X6, DR-X7, exit-day unit tests.
- **Timing:** NOW-SEQ.

#### DR-X1b · Pre-open collision: cancel the entry · P0 · B8
- **Issue:**
  - The draft's collision rule exits "at the first open after `T_acc`".
  - For an Item 2.02 filing accepted in `(Close(s*), Open(e))`, that open is the entry open itself, so entry and exit
    happen at the same open.
  - Sources: REV `:131-136`, `:452`, REV-C11 `:747`.
- **Why:** it creates a same-open round trip and an undefined trade, and it undermines the X2 "no same-session round
  trip" property.
- **Options:**
  - (a) cancel the entry order when such a filing exists (executable, because the filing is known before the open);
  - (b) enter, then exit at `O(e+1)`;
  - (c) leave it unspecified.
- **Recommended:** (a).
- **Approval:** OWN-C.
- **Depends on:** DR-C6. **Blocks:** DR-X2, DR-S4b (filter symmetry), DR-SH4.
- **Timing:** NOW-SEQ.

#### DR-X2 · Entry-session handling and the live order sequence · P0 · B8
- **Issue:**
  - The draft's entry-session stop sells on the purchase session, which contradicts its own statement that D12
    "does not apply" (D-26).
  - Sources: GAP X2 `:577-591`; PROP §2.6 `:453-488`; REV `:138-149`, O15 `:786`; SELF X3-3(ii) `:271-275`.
- **Why:** it affects the simulated losses and the live-order design. The **Sharia aspect is DR-SH4 and is not
  decided here.**
- **Options:**
  - (a) the draft's rule (same-session round trip);
  - (b) ignore the entry-session low;
  - (c) a breach on `e` exits at `O(e+1)` unconditionally;
  - (d) no exit of any kind before `e+2`;
  - (e) a close-based exit on `e` (rejected).
- **Live sequence (SELF, REV):**
  - no resting stop during `e`;
  - after `Close(e)`, if `L(e) ≤ S`, a market-on-open sell for `e+1`;
  - otherwise a regular-hours resting stop from `e+1`;
  - cancel and replace it on ex-dates;
  - cancel it before the time-exit market-on-open order.
- **Recommended:** (c), with the live sequence. (d) is kept as a predeclared fallback.
  - If the DR-SH4 ruling is not available at the freeze, the owner must choose between (c) and (d) **before** the
    freeze. A later ruling can block paper/live trading, but must not re-parameterize frozen research
    (`PROP :481-482`).
- **Disagreement:** D-14, D-26.
- **Approval:** OWN-C (design). The adviser is consulted through DR-SH4.
- **Depends on:** DR-X3a, DR-X1b; informed by DR-SH4.
- **Blocks:** DR-X1, DR-SH4, DR-R6.
- **Timing:** NOW-SEQ.

#### DR-X3a · Stop basis · P0 · B9
- **Issue:** the signal is abnormal (AR), but the draft's stop `S = C(s*−1)` is raw, so selection and size depend on
  the market's direction.
  - Sources: GAP X3 `:593-608`; PROP §2.7 `:492-538`; SELF X3-1 `:218-242`; REV `:361-383`.
- **Why:** it mixes market timing into the event test.
- **Options:**
  - (a) raw `C(s*−1)` plus a cap;
  - (b) a relative stop;
  - (c) `S = C(s*) − (C(s*−1)/q(s*))·AR(s*)`;
  - (d) a volatility stop;
  - (e) a raw-return signal (rejected).
- **Recommended:** (c).
  - SELF and REV both re-derived the formula as correct.
  - The stop distance equals the abnormal reaction and is positive for every eligible event.
  - Independence from market direction holds only under β = 1 (DR-X3e).
- **Disagreement:** D-15.
- **Approval:** OWN-C.
- **Depends on:** DR-S1 (β), DR-SW4 (`z0 > 0`).
- **Blocks:** DR-X3b–e, DR-X2, DR-R2, DR-R3, DR-R5, TE2.
- **Timing:** NOW-SEQ.

#### DR-X3b · Dividend treatment of `S` during the holding · P0 · B9
- **Issue:**
  - The draft does not adjust `S` for dividends (`DRAFT :299`).
  - On an ex-date the raw price drops while the holder receives cash, so an unadjusted `S` can trigger with no
    economic loss.
  - Sources: GAP X8 (i) `:650-651`; SELF X3-2 `:244-260`; REV `:391-396`, `:457`, `:467`.
- **Why:** it produces false stop-outs, and it must be part of the frozen stop definition.
- **Options:**
  - (a) unadjusted, with dividend-triggered stops counted;
  - (b) `S ← (S − d(u))/q(u)` on the ex-date, subtracting `d` first on a same-day split;
  - (c) follow the broker's documented rule. Broker behaviour is UNVERIFIED.
- **Recommended:** (b). (c) cannot be specified until a broker is chosen (DR-SH3, DR-R6).
- **Disagreement:** D-16. **Re-rated from P2 to P1/P0** by SELF and REV.
- **Approval:** OWN-C.
- **Depends on:** DR-X3a. **Blocks:** DR-SH2L (the ledger records dividends), DR-X1 (step 1 text).
- **Timing:** NOW-SEQ.

#### DR-X3c · Stop guards and tick rounding · P0 · B9
- **Issue:** these are missing:
  - the guards `σ > 0`, `AR(s*) > 0`, `C − S ≥ $0.01` after rounding, and `S > 0`;
  - a statement that the stop is defined only for `z0 > 0`;
  - the rounding direction;
  - re-rounding after a split;
  - a future-mutation test (no bar after `Close(s*)` may change `S` or `N`).

  Sources: SELF X3-3(i), X3-4 `:262-298`; REV `:397-414`, REV-C12.
- **Why:** sizing is undefined or explosive at the edges.
- **Options:** none of substance. On rounding direction: down (recommended) or nearest.
- **Recommended:** add every guard, round `S` down to $0.01, and compute `N` from the rounded `S`.
  - LIT [UNVERIFIED]: US order prices above $1 are in whole cents.
- **Approval:** OWN-F.
- **Depends on:** DR-X3a. **Blocks:** the DR-GV3 freeze.
- **Timing:** NOW-SEQ.

#### DR-X3d · Risk at the entry fill · P0 · B9
- **Issue:** sizing uses `C(s*)`, but the fill is `O(e)`.
  - Risk at fill ÷ planned risk = `1 + (O(e) − C(s*)) / ((P/q)·AR)`.
  - Arithmetic only: AR = 2% with a +2% gap gives about 2×.
  - Sources: SELF X3-6(ii) `:328-338`; REV `:442-449`, O16 `:787`.
- **Why:** realized risk can be about double the approved 0.5%.
- **Options:**
  - (i) accept it and report the ratio's distribution;
  - (ii) size on `C(s*)·(1+g)`, with `g` owner-set;
  - (iii) a limit-on-open buy, which adds gap selection and needs its own sensitivity label.
  - A down-gap `O(e) ≤ S` is counted separately, because its loss is unbounded.
- **Recommended:** (i) as the baseline, with mandatory reporting, bounded in the worst case by the mandatory
  notional cap (DR-R3).
  - Reasoning: (ii) adds a parameter with no data basis; (iii) changes which trades exist.
  - The owner should note that (i) accepts realized risk above 0.5% on gap-up entries.
- **Approval:** OWN-C, plus OWN-V if (ii) is chosen.
- **Depends on:** DR-X3a, DR-R3. **Blocks:** DR-R5.
- **Timing:** NOW-SEQ.

#### DR-X3e · Market-direction claim and β diagnostics · P0 · B9
- **Issue:** PROP's claim that size "no longer depends on the market's direction" is overstated.
  - It holds only under β = 1, and not after entry.
  - Per REV's ASSUMPTION arithmetic, β-related drift of about +0.40% per event is the same order as a plausible `δ`.
  - Sources: SELF X3-5 `:300-320`; REV `:416-435`.
- **Why:** TE1–TE3 contain a market-timing component.
- **Options:**
  - rephrase the claim;
  - predeclare diagnostics (eligibility rate, size and stop-out rate by sign and tercile of `r_m(s*)` and of SPY's
    holding return);
  - β-adjusted AR as at least a sensitivity run.
- **Recommended:** all three. The baseline β choice itself is in DR-S1.
- **Approval:** OWN-F.
- **Depends on:** DR-X3a, DR-S1. **Blocks:** the DR-GV3 freeze.
- **Timing:** NOW-SEQ.

---

### 6.4 P1: design completion

Compact format. Each entry still carries every field.

#### DR-SW4 · Values of `z0` and `H` · P1
- **Issue:** `z0 = 2` and `H = 20` are PROPOSED and await approval (DRAFT SW4 `:478`, `:228-229`, `:258`).
  - GAP has no separate row; it covers SW4 only through S1, X3 and X7. **Register addition.**
- **Why:** `H` sets `L = 2(H+1)` (DR-S5), the placebo distance, segment-boundary drops and `n_min`. `z0` sets `E+`
  and `δ_β`.
- **Options:**
  - approve `z0 = 2` and `H = 20` (chosen a priori, not from data);
  - other a-priori values.
  - The sensitivity values `z0 ∈ {1,2,3}` and `H ∈ {10,20,40}` are report-only (`DRAFT :429-431`).
- **Recommended:** approve as drafted.
  - Note: `z0 = 1` makes near-zero-AR sizing worse (`SELF :290-291`).
  - The X3 stop requires `z0 > 0`.
- **Approval:** OWN-V.
- **Depends on:** DR-GV2.
- **Blocks:** DR-S4b, DR-S5, DR-S6, DR-S7e, DR-S9, DR-C7, DR-X3a.
- **Timing:** NOW-SEQ. Before any price is read.

#### DR-T3 · Session-statement intervals and `Δ_max` · P1 · B10
- **Issue:** a session statement gives no timestamp. `Δ_max` is PROPOSED at 1 business day (GAP T3 `:179-197`;
  PROP V2/V3 `:560-563`; REV O18).
- **Why:** reviewers could reach different verdicts on the same evidence.
- **Options:**
  - Interval mapping: freeze it.
  - `Δ_max`: 1 business day, the same calendar day, or longer.
  - LIT [UNVERIFIED]: Item 2.02 allows up to 4 business days.
- **Recommended:** the interval mapping, and `Δ_max` = 1 business day with `DATE_MISMATCH` counts reported.
- **Approval:** OWN-F for the mapping; OWN-V for `Δ_max`.
- **Depends on:** DR-T1b. **Blocks:** DR-T1, DR-T5.
- **Timing:** NOW-SEQ.

#### DR-T4 · Time-zone normalization; never the filing date · P1
- **Issue:** the zones of `T_acc` and of statements, DST handling, and the derivation of `accepted_et` are
  unspecified (GAP T4 `:199-218`).
- **Why:** a one-hour or one-date error moves `s*`.
- **Options:** none of substance.
- **Recommended:**
  - normalize every time to America/New_York with the IANA tz database;
  - store the original string, the zone and the converted value;
  - never use the EDGAR filing date as the event date;
  - verify the time-zone semantics of the EDGAR acceptance field before use (UNRESOLVED).
- **Approval:** OWN-F.
- **Depends on:** DR-GV2. **Blocks:** DR-T1, DR-T2, the event table.
- **Timing:** the rule NOW-SEQ; verifying the field semantics AFTER-AUTH (it needs EDGAR access).

#### DR-T5 · Exclusion threshold for missing or conflicting evidence · P1
- **Issue:** there is no level at which exclusions put the sample itself in doubt (GAP T5 `:220-232`).
- **Why:** exclusions concentrated by period or issuer cause selection bias.
- **Options:**
  - (a) count only;
  - (b) count plus a predeclared BLOCKING-review threshold per segment and symbol;
  - (c) (b) plus the two-session-window sensitivity run.
- **Recommended:** (c). The threshold value is the owner's; no source proposes a number. The review reads the event
  table only.
- **Approval:** OWN-C and OWN-V.
- **Depends on:** DR-T1. **Blocks:** the event-table hash.
- **Timing:** NOW-SEQ.

#### DR-T6 · Audit trail, evidence storage and licensing · P1 · B10
- **Issue:** storage location, second review, log format, and the licensing of third-party copies. Per GAP the
  repository is public (GAP T6 `:234-254`; REV O18).
- **Why:**
  - reproducibility;
  - the event table must be hashed before any price;
  - possible terms-of-use questions (INF).
- **Options:**
  - raw evidence git-ignored and write-once, with the manifest, log and counts committed;
  - everything committed;
  - an external store.
- **Recommended:** the first option, plus:
  - the event-table SHA-256 committed before any price acquisition;
  - a second-pass review of a predeclared sample.

  Licensing is the owner's decision.
- **Approval:** OWN-C.
- **Depends on:** DR-GV3. **Blocks:** DR-T1 (V6).
- **Timing:** NOW-SEQ.

#### DR-C1 · Item 2.02 classification rule set · P1
- **Issue:** classes are named without criteria. The only precedent is the TSLA owner decision (GAP C1 `:275-287`;
  DRAFT SW-C `:473`).
- **Why:** a free parameter until written down.
- **Options:**
  - (a) criteria-based;
  - (b) judgement plus a log;
  - (c) a keyword classifier plus review.
- **Recommended:** (a), with ambiguous cases UNCLASSIFIABLE and logged.
- **Approval:** OWN-C.
- **Depends on:** DR-GV2. **Blocks:** DR-T1 (V1), DR-C2, DR-C3.
- **Timing:** NOW-SEQ.

#### DR-C2 · Results not furnished under Item 2.02; missing quarters · P1
- **Issue:** such quarters vanish silently (GAP C2 `:289-299`).
- **Why:** a loss that is not random.
- **Options:**
  - (a) 2.02 only, with a completeness check;
  - (b) also accept 7.01 and 8.01;
  - (c) no check.
- **Recommended:** (a).
- **Approval:** OWN-C.
- **Depends on:** DR-C1. **Blocks:** the event table.
- **Timing:** NOW-SEQ.

#### DR-C3 · Fiscal-period identification; PRELIM followed by RESULTS · P1
- **Issue:** the period rule, and how to treat RESULTS after a PRELIM (GAP C3 `:301-310`).
- **Why:** a diluted reaction.
- **Options:** include; include and flag; exclude.
- **Recommended:** take the period from the exhibit's period-end date. Include and flag, with a flag-excluded
  sensitivity run.
- **Approval:** OWN-C.
- **Depends on:** DR-C1. **Blocks:** the event table.
- **Timing:** NOW-SEQ.

#### DR-C4 · `8-K/A` and the date of information · P1
- **Issue:** amendments filed months later can exclude events retroactively (GAP C4 `:312-321`).
- **Why:** an unlogged hindsight exclusion.
- **Options:**
  - (a) any amendment, logged with its date;
  - (b) only amendments accepted before `Open(s*+1)`;
  - (c) (a) plus a sensitivity run on (b).
- **Recommended:** (c).
- **Approval:** OWN-C.
- **Depends on:** DR-T1. **Blocks:** the event table.
- **Timing:** NOW-SEQ.

#### DR-C5 · BMO/AMC boundary cases · P1
- **Issue:** the boundary cases are implied but not written (GAP C5 `:323-332`): exactly 16:00, early closes, after
  midnight, the eve of a holiday.
- **Why:** determinism and unit tests.
- **Options:** none of substance.
- **Recommended:** write them into the frozen text, with matching tests.
- **Approval:** OWN-F.
- **Depends on:** DR-T1. **Blocks:** the event table.
- **Timing:** NOW-SEQ.

#### DR-C6 · INTRA events; collisions timed by `T_acc` · P1
- **Issue:** collisions use `T_acc` as a release time, while §2.3 forbids that (GAP C6 `:334-347`).
- **Why:** timing inconsistency and late collision exits.
- **Options:**
  - (a) `T_acc`, labelled conservative;
  - (b) the `T_rel` method;
  - (c) (a) plus a count of cases where `T_rel` precedes `T_acc` by at least one session.
- **Recommended:** (c). It must be consistent with DR-T1b and DR-X1b.
- **Approval:** OWN-C.
- **Depends on:** DR-T1, DR-T1b. **Blocks:** DR-X1b, DR-X6.
- **Timing:** NOW-SEQ.

#### DR-C7 · σ-window exclusion of a prior event · P1
- **Issue:** a prior RESULTS event inside `[s*−61, s*−2]` excludes the event entirely (GAP C7 `:349-363`).
- **Why:** a silent, systematic loss of sample.
- **Options:**
  - (a) keep the rule;
  - (b) keep the event, drop the prior event's reaction sessions from σ, and require a minimum number of valid
    observations;
  - (c) an earlier fixed window.
- **Recommended:** (b), with the minimum count owner-set. Report the count affected under (a), computed from the event
  table before any price is read.
- **Approval:** OWN-C and OWN-V.
- **Depends on:** DR-SW4. **Blocks:** DR-S6 counts.
- **Timing:** NOW-SEQ.

#### DR-S1 · AR and σ details; the β baseline · P1 · B9
- **Issue:** ddof, a missing SPY bar, and β = 1 against an estimated β (GAP S1 `:369-382`; REV O17 `:788`;
  SELF X3-5).
- **Why:**
  - σ scales every `z`;
  - β ≠ 1 leaks market drift into `D` and into selection (DR-X3e).
- **Options:**
  - ddof = 1;
  - a missing bar means invalid, with no imputation;
  - β: (a) β = 1 baseline with estimated β as a sensitivity run; (b) estimated β (`[s*−250, s*−21]`) as the baseline.
- **Recommended:** ddof = 1, no imputation, and β option (a), with mandatory β diagnostics (DR-X3e).
  - Reasoning: estimated β is unavailable for 2016 (DR-S10) and adds estimation noise.
  - REV's ASSUMPTION arithmetic shows the β bias can be the size of `δ`. The owner should weigh that before
    accepting (a).
- **Disagreement:** D-18.
- **Approval:** OWN-F for ddof and missing bars; OWN-C for β.
- **Depends on:** DR-GV2. **Blocks:** DR-S4, DR-X3a, DR-X3e, DR-S10.
- **Timing:** NOW-SEQ.

#### DR-S3 · H1 sample and specification · P1
- **Issue:** H1 says "positive reactions", but P1 regresses on all events (GAP S3 `:402-415`; REV O8 `:779`).
- **Why:** a slope driven by the negative tail does not bear on a long-only strategy.
- **Options:**
  - (a) all events;
  - (b) `z > 0` only;
  - (c) (a) as primary plus (b) and a by-sign report;
  - (d) season fixed effects as a sensitivity run.
- **Recommended:** (c) + (d). The wording of H1 must match the chosen sample.
- **Approval:** OWN-C.
- **Depends on:** DR-S2. **Blocks:** DR-S7c, DR-S6 (`n_min,1`).
- **Timing:** NOW-SEQ.

#### DR-S5 · Primary inference method · P1 · B5
- **Issue:** the draft offers "week clusters **or** block bootstrap". Four positions now exist (D-09). PROP's
  algorithm is ambiguous: fixed partition against random starts (D-27).
  - Sources: GAP S5 `:440-460`; PROP §2.4.1 `:279-301`; SELF S7-1–S7-3 `:362-424`; REV `:579-600`, `:639-644`,
    O10, REV-C8.
- **Why:** standard errors that are too small turn noise into a PASS, and choosing the method after the results is
  p-hacking.
- **Options:**
  - (a) circular block bootstrap, `L = 42`, `B = 10,000`, fixed seed;
  - (b) `L = 63`;
  - (c) earnings-season clusters (seasons defined from the event table before prices), with a small-cluster
    correction (`t` with `G−1` df) or a wild cluster bootstrap;
  - (d) calendar-time HAC (H2) plus a moving-block bootstrap (H1).
- **Recommended:** (c) as primary, with (a)/(b) and Newey–West reported as diagnostics only (REV).
  - Reasoning: the earnings season is the natural dependence unit; GAP also notes effective units are close to
    seasons (`GAP :445`).
  - Whatever is chosen must be **one executable algorithm**: start points, wrap, blocks per replicate, `w_i` per
    replicate, `B`, seed and RNG.
  - Disclose the dependence broken at block boundaries and the small number of units (about 12 blocks, or `G ≈ 24`
    seasons for 2020–2025).
- **Disagreement:** D-09, D-27.
- **Approval:** OWN-C.
- **Depends on:** DR-S4b, DR-SW4. Decided jointly with DR-S6 (segment structure).
- **Blocks:** DR-S6 (`DEFF`), DR-S7a, DR-S7c.
- **Timing:** NOW-SEQ.

#### DR-S6 · Segment structure and `n_min` method · P1 · B6
- **Issue:** H2 is likely underpowered. The slope MDE formula, effective units and the segment choice are open
  (GAP S6 `:462-496`; PROP §2.4.2 `:303-331`; REV `:629-634`, O11 `:782`).
- **Why:** if the plausible MDE exceeds any plausible drift, the test is INCONCLUSIVE by construction.
- **Options:**
  - (a) low-power H2 with H1 primary;
  - (b) pool 2020-01 → 2025-12 into one confirmatory historical segment;
  - (c) widen the universe (blocked by DR-U1);
  - (d) keep it as drafted and accept INCONCLUSIVE.

  Plus: a slope MDE formula; `n_min` in effective units; a power check before outcomes.
- **Recommended:** (b), plus all three method items.
  - Reasoning: P(PASS) compounds over sequential segments (≤ 0.25 at `δ`, per REV), and pooling roughly doubles the
    events.
  - Cost: one replication stage is lost, and the segment stays pseudo-OOS (not blind).
- **Disagreement:** D-10.
- **Approval:** OWN-C.
- **Depends on:** DR-S7b, DR-SW4. Decided jointly with DR-S5 and DR-S7a.
- **Blocks:** DR-S7a, DR-S7d, DR-S9, DR-U5 (date range).
- **Timing:** NOW-SEQ.

#### DR-S6b · Accepting a forward confirmation that may take years · P1 · B6
- **Issue:** under stated assumptions, reaching `n_min` with forward events takes about 2.5 to more than 20 years
  (REV §3.3.4 `:566-577`, O14 `:785`). The draft calls the forward test "the only path to 'confirmed'"
  (`DRAFT :443`).
- **Why:** it may decide whether SW-A is worth pursuing at all (DR-GV2).
- **Options:**
  - (a) accept a multi-year confirmation explicitly;
  - (b) treat this as grounds not to pursue SW-A (DR-GV2 (c), (d) or (e));
  - (c) change the design to raise event counts. The sources show only constrained routes: the universe is blocked
    by DR-U1, and a lower `z0` changes the hypothesis.
- **Recommended:** the owner decides this explicitly **before** DR-GV2. The register takes no side. The figures are
  REV's ASSUMPTION-based ranges, not estimates.
- **Approval:** OWN-C.
- **Depends on:** — **Blocks:** informs DR-GV2 and DR-U6h.
- **Timing:** NOW.

#### DR-S8 · Multiple testing at project level · P1
- **Issue:** there is no project-level trial count for SW-A (GAP S8 `:521-536`).
- **Why:** repeated family tests on the same universe inflate the chance of a false pass.
- **Options:**
  - (a) a standalone α with a disclosed project trial count;
  - (b) Holm across concurrent families;
  - (c) a stricter α.
- **Recommended:** (a). Also state that no sensitivity cell can replace the baseline.
- **Approval:** OWN-C.
- **Depends on:** DR-GV3 (registry). **Blocks:** the DR-GV3 freeze.
- **Timing:** NOW-SEQ.

#### DR-S9 · Segment-boundary leakage, including the end of 2025 · P1 · B2/B11
- **Issue:** events and placebo windows near any segment end read the next segment's prices.
  - Events with `s*` in December 2025 need January–February 2026 data, which zone X1 excludes.
  - Sources: GAP S9 `:538-549`; SELF U6-4 `:147-168`; REV-C5 `:728-729`, `:356-358`.
- **Why:** leakage, and an internal contradiction with the U6 zones.
- **Options:**
  - (a) drop the events and placebo windows whose exit or window passes the segment end, and count them: at
    development only (GAP), also at the end of 2025 (SELF), or at every boundary (REV);
  - (b) an embargo of `H+1` sessions;
  - (c) allow and disclose;
  - for the end of 2025 only: extend the request bounds to about the end of February 2026 as "exit-window reads
    only" (SELF (b)). That conflicts with zone X1.
- **Recommended:** (a) at **every** boundary. Segments start flat and are liquidated at their end.
- **Disagreement:** D-21.
- **Approval:** OWN-C.
- **Depends on:** DR-S6, DR-SW4, DR-U6f. **Blocks:** DR-U5 and the R-U6-3 request bounds.
- **Timing:** NOW-SEQ.

#### DR-S10 · Early-sample feature availability · P1
- **Issue:** MOM and estimated β need about 250 sessions, and SIP data starts on 2016-01-04 (per GAP S10 `:551-561`;
  PROP `:352-353`).
- **Why:** the momentum rule must be computable in every gated segment.
- **Options:** none of substance.
- **Recommended:** state in the frozen text that both are undefined before about 2017-01, reported as
  "undefined (reason)".
- **Approval:** OWN-F.
- **Depends on:** DR-S1. **Blocks:** DR-S7c.
- **Timing:** NOW-SEQ.

#### DR-X4 · Missing bars at exit, stop or collision sessions · P1
- **Issue:** the draft is silent on these (GAP X4 `:610-617`; PROP step 0 `:427`).
- **Why:** determinism.
- **Options:**
  - (a) protocol v2 §8.6 pending sell;
  - (b) the next available open, counted.
- **Recommended:** (a).
- **Approval:** OWN-F.
- **Depends on:** DR-X1. **Blocks:** the DR-GV3 freeze.
- **Timing:** NOW-SEQ.

#### DR-X5 · Simultaneous signals and cash allocation · P1
- **Issue:** many entries can share one open, and there is no allocation rule (GAP X5 `:619-628`).
- **Why:** the rule is not neutral.
- **Options:**
  - (a) ticker order;
  - (b) pro-rata `λ`;
  - (c) rank by `z` (a new selection rule).
- **Recommended:** (b), or (a) if integer shares are kept. Count scaled and skipped entries.
- **Approval:** OWN-C.
- **Depends on:** DR-X9, DR-R3. **Blocks:** TE3.
- **Timing:** NOW-SEQ.

#### DR-X6 · Collision scope · P1
- **Issue:** a peer's results are not a collision. That is correct, but undisclosed (GAP X6 `:630-634`).
- **Why:** disclosure.
- **Options:** none of substance.
- **Recommended:** disclose it, and count collisions by class.
- **Approval:** OWN-F.
- **Depends on:** DR-X1, DR-C6. **Blocks:** the DR-GV3 freeze.
- **Timing:** NOW-SEQ.

#### DR-X7 · Costs and slippage on gap and collision exits · P1
- **Issue:** no extra slippage applies at volatile opens. Per GAP, the SIP open is not the auction print
  (GAP X7 `:636-646`).
- **Why:** fills are least realistic where losses are largest.
- **Options:**
  - (a) as drafted;
  - (b) apply the {0, 10, 25} bps grid to gap and collision exits as well (reporting only).
- **Recommended:** (b), with 5 bps primary and 10 bps stress.
- **Approval:** OWN-C.
- **Depends on:** DR-X1. **Blocks:** TE1–TE3.
- **Timing:** NOW-SEQ.

#### DR-X9 · Accounting conventions · P1
- **Issue:** `E_0`, integer or fractional shares, interest on cash, and segment start/end rules are not set
  (GAP X9 `:669-681`).
- **Why:** with integer shares, results depend on the capital level.
- **Options:** as listed.
- **Recommended:** `E_0` = 100,000; integer shares; cash earns 0%; segments start flat and are liquidated at the end.
- **Approval:** OWN-C and OWN-V.
- **Depends on:** DR-R1. **Blocks:** DR-X5, TE3.
- **Timing:** NOW-SEQ.

#### DR-R3 · Per-position notional cap and `c_max` · P1 · B9
- **Issue:** PROP treats the cap as optional. SELF and REV require it (GAP R3 `:796-799`; SELF X3-6(i) `:325-327`;
  REV `:438-441`, O16).
  - Under X3, notional ≈ `0.5%/AR`. Per SELF's ASSUMPTION arithmetic, that reaches about 100% of capital at
    `σ = 0.5%`, `z0 = 1`.
- **Why:** without a cap, near-zero-AR events size up to the whole of the available cash.
- **Options:**
  - (a) optional;
  - (b) mandatory: `N = min(risk-based, floor(c_max·K/(E_plan·(1+s))), cash-based)`, with how often it binds reported.
- **Recommended:** (b). **No source proposes a value for `c_max`.**
- **Disagreement:** D-15.
- **Approval:** OWN-C and OWN-V.
- **Depends on:** DR-X3a. **Blocks:** DR-X3d, DR-X5, the sizing text.
- **Timing:** NOW-SEQ.

#### DR-R5 · Gap-risk and overrun reporting · P1 · B9
- **Issue:** no predeclared stress metrics (GAP R5 `:812-819`; SELF X3-6(iii) `:339-348`; REV `:460-466`).
- **Why:** to stop thresholds being added after the results.
- **Options:** none of substance for the list. The hypothetical gap value is owner-set.
- **Recommended:** report, without thresholds:
  - the `R` distribution, and counts of `R < −1` and `R < −2`;
  - the risk-at-fill ratio;
  - summed planned open risk per open;
  - weekly realized loss as a share of capital;
  - gap stress (Σ notional × owner-set gap);
  - the label "uncapped" while DR-R2 is open.
- **Approval:** OWN-F, and OWN-V for the gap value.
- **Depends on:** DR-X3a, DR-X3d. **Blocks:** the DR-GV3 freeze.
- **Timing:** NOW-SEQ.

#### DR-U1 · Universe · P1
- **Issue:** there is no point-in-time universe, and the 25 symbols are hindsight-selected (GAP U1 `:687-693`;
  DRAFT SW1 `:475`).
- **Why:** survivorship bias.
- **Options:**
  - (a) the 25 frozen symbols, with the bias disclosed;
  - (b) a broader universe, which needs a PIT source that does not exist.
- **Recommended:** (a).
- **Approval:** OWN-C.
- **Depends on:** DR-GV2. **Blocks:** DR-U3, DR-S6 (c).
- **Timing:** NOW-SEQ.

#### DR-U2 · Survivorship control · P1
- **Issue:** the bias is disclosed but not limited (GAP U2 `:695-700`).
- **Why:** it inflates H2.
- **Options:** covered by DR-S4.
- **Recommended:** the non-event baseline (DR-S4). Never describe the results as survivorship-safe. Per REV, the
  placebo is only a partial control.
- **Approval:** via DR-S4 (no separate approval).
- **Depends on:** DR-S4. **Blocks:** —
- **Timing:** NOW-SEQ.

#### DR-U3 · Reporting a screened subset · P1
- **Issue:** historical Sharia screening is impossible, and current verdicts would be hindsight screening
  (GAP U3 `:702-714`).
  - This is a research-reporting choice, not a Sharia ruling.
- **Why:** labelling.
- **Options:**
  - (a) unscreened only;
  - (b) add a current-verdict subset. That needs the Akinda quota (10 a day, per GAP) and a licence check (DR-SH5).
- **Recommended:** (a).
- **Approval:** OWN-C.
- **Depends on:** DR-U1. **Blocks:** — (if (b) is chosen, the subset is predeclared, and DR-SH5 becomes a dependency).
- **Timing:** NOW-SEQ.

#### DR-GV4 · Do not redefine the 2026 calendar files · P1
- **Issue:** per the draft, ORB consumes the 2026 files. SW-T would change their meaning after use
  (GAP GV4 `:922-928`; PROP `:575-582`).
- **Why:** it would alter an input that has already been used.
- **Options:**
  - (a) never modify or reinterpret them;
  - (b) reinterpret them.
  - Optional addition: a post-authorization pipeline agreement check that reports counts only and reads no prices.
- **Recommended:** (a). The agreement check is the owner's choice.
- **Approval:** OWN-C.
- **Depends on:** DR-T1. **Blocks:** the DR-GV3 freeze.
- **Timing:** the rule NOW-SEQ; the optional check AFTER-AUTH.

---

### 6.5 P2: data access (layer DATA; separate from design approval)

#### DR-GV1b · Data-access authorization (SW-D) · P2 · DATA
- **Issue:** EDGAR access and a fresh SIP price and corporate-action snapshot need an explicit, committed
  authorization. None exists (GAP GV1 `:903-907`; DRAFT SW-D `:474`; REV O20 `:791`, `:344-346`).
- **Why:** this is the boundary between design and data.
- **Options:**
  - (a) one authorization covering EDGAR and prices;
  - (b) two steps: EDGAR first; prices only after the event-table SHA-256 is committed;
  - (c) defer.
- **Recommended:** (b), issued only when every prerequisite below holds.
  - Reasoning: the draft requires the event table to be built and hashed before any price is read
    (`DRAFT :179-180`, `:379`).
  - Each step names the sources, date bounds (R-U6-3) and paths (DR-U5).
- **Prerequisites:** DR-GV1a lifted; DR-U6a–f decided; DR-GV3 frozen; DR-U5, DR-U4, DR-T7, DR-X8.
- **Approval:** OWN-C. Layer: **DATA**.
- **Depends on:** as listed. **Blocks:** DR-GV1c, every AFTER-AUTH item.
- **Timing:** AFTER-FWD2 if DR-GV1a is decided as recommended; otherwise NOW-SEQ after the prerequisites.

#### DR-T7 · EDGAR terms, pagination and contact identity · P2
- **Issue:**
  - EDGAR terms of access are UNVERIFIED.
  - Per the draft and GAP, the "recent list" reached back only to 2017-09-06 for MU.
  - LIT [UNVERIFIED]: the SEC asks for a declared contact identity.
  - Sources: GAP T7 `:256-269`; DRAFT U3 `:63`.
- **Why:** incomplete pagination silently drops early events.
- **Options:** authorize after the terms are verified; or defer.
- **Recommended:**
  - verify the terms first. That requires network access, so it is part of DR-GV1b. Not done here;
  - the owner chooses the declared contact identity;
  - a completeness check per symbol and fiscal year (DR-C2).
- **Approval:** OWN-C. Layer: DATA.
- **Depends on:** DR-GV1b (for verification). **Blocks:** DR-U4, EDGAR acquisition.
- **Timing:** the identity choice NOW-SEQ; the terms check AFTER-AUTH.

#### DR-U4 · Point-in-time symbol → CIK/CUSIP map · P2
- **Issue:** the XOM CIK change, FB → META, GOOGL against the single Alphabet issuer, and CUSIP identity are not
  frozen (GAP U4 `:716-725`).
- **Why:** wrong identities give wrong events and wrong corporate actions.
- **Options:** none of substance.
- **Recommended:** a committed map with a source per row, frozen before EDGAR acquisition.
- **Approval:** OWN-F. Layer: DATA.
- **Depends on:** DR-T7. **Blocks:** EDGAR acquisition.
- **Timing:** the rule NOW-SEQ. Building the map may need EDGAR data: AFTER-AUTH.

#### DR-U5 · Fresh data over Stage R/H dates; a separate tree · P2
- **Issue:** these are open (GAP U5 `:727-747`; DRAFT SW2 `:476`; REV O19 `:790`):
  - (i) whether a fresh SW-A snapshot may cover the Stage R/H dates;
  - (ii) its location;
  - (iii) a prohibition on reading Stage R/H files.
- **Why:** contamination, and power. With (b) only about 4 years remain.
- **Options for (i):**
  - (a) allow, as a fresh separate snapshot;
  - (b) pre-2021 only;
  - (c) forward only.
- **Recommended:** (a), with (ii) a separate write-once tree never under `data/oos_cache/protocol_v2/`, and (iii) an
  explicit prohibition.
  - Code reuse is allowed; reuse of data files is not.
  - Conditional on DR-GV3b (i).
  - Reasoning: (b) and (c) make the design underpowered or forward-only. DR-S6 (b) requires (a).
  - GAP itself gives no default for (i).
- **Approval:** OWN-C. Layer: DATA.
- **Depends on:** DR-GV3b, DR-S6, DR-S9. **Blocks:** DR-GV1b.
- **Timing:** NOW-SEQ for the decision; it takes effect only through DR-GV1b.

#### DR-X8 · Corporate-action rules for the SW-A snapshot · P2
- **Issue:** (ii) acquirer-side merger records would trigger BLOCKING reviews. (iii) Per GAP, day17 blockers C1–C4
  must be decided anew for SW-A: the `process_date` window, CUSIP identity, the dividend basis on a split ex-date,
  and `data_quality` (GAP X8 `:648-667`). Item (i) is DR-X3b.
- **Why:** a stalled pipeline, or a corrupted total-return series.
- **Options for (ii):**
  - logged non-events;
  - review each one.
- **Recommended:**
  - (ii) logged non-events unless the record changes the holder's share count or cash;
  - (iii) decide C1–C4 explicitly for SW-A;
  - keep the `process_date` upper bound strictly before 2026-10-08 (R-U6-3).
- **Approval:** OWN-C. Layer: DATA.
- **Depends on:** DR-U6f. **Blocks:** DR-GV1b.
- **Timing:** the rules NOW-SEQ; their application AFTER-AUTH.

---

### 6.6 P3–P4 (non-Sharia): execution and paper/live layers

#### DR-R1 · Capital basis (OPEN-R1) · P3
- **Issue:** fixed initial capital against current equity (GAP R1 `:778-783`).
- **Why:** it sets the sizing base.
- **Options:** fixed initial; equity-based.
- **Recommended:** fixed initial capital as primary. Report equity-based sizing only if the owner approves it.
- **Approval:** OWN-C. Layer: EXEC.
- **Depends on:** — **Blocks:** DR-X9, backtests.
- **Timing:** LATER (it can be decided now).

#### DR-R2 · Portfolio open-risk cap (OPEN-R2b) · P3
- **Issue:** the draft says 0.5% is workable only with an open-risk cap. Neither its definition nor its value is set
  (GAP R2 `:785-794`; DRAFT `:330-331`).
- **Why:** correlated earnings-season gaps.
- **Options:**
  - (a) uncapped, labelled so;
  - (b) a planned-risk cap at admission;
  - (c) a mark-based cap.
- **Recommended:** (b), with mark-based risk reported. The value is the owner's.
- **Approval:** OWN-C and OWN-V. Layers: EXEC (if a capped run is required); PL.
- **Depends on:** DR-X3a. **Blocks:** capped backtests; paper/live.
- **Timing:** LATER.

#### DR-R4 · Sector concentration (OPEN-R2d/e/f) · P3
- **Issue:** clusters such as semiconductors exist, and there is no map or limit. Per GAP, this is INF; there is no
  sector data in the repository (GAP R4 `:801-810`).
- **Why:** correlated tails.
- **Options:**
  - (a) report only;
  - (b) a static committed map plus a per-sector cap;
  - (c) a correlation limit.
- **Recommended:** (a), with a static map used for reporting. A cap is the owner's choice. The map needs a cited
  source.
- **Approval:** OWN-C. Layers: EXEC / PL.
- **Depends on:** — **Blocks:** capped backtests; paper/live.
- **Timing:** LATER.

#### DR-GV1c · Execution authorization *(register addition)* · P3 · EXEC
- **Issue:** no source names who authorizes running the SW-A event study or simulation. GAP defines the BT gate
  only (`GAP :38-39`).
- **Why:** to keep design, data and execution approvals separate (§1.3).
- **Options:**
  - (a) a separate committed authorization per experiment ID (`SWA-D001`, `V001`, `T001`, `F001`; `PROP :718-719`),
    after the freeze and the data;
  - (b) treat the freeze as implying authorization.
- **Recommended:** (a).
  - Reasoning: it mirrors the v2.1 pattern, where access is allowed only when "adopted, preflight passed,
    authorised" (per REV `:344`).
  - It also enforces the run order: development, then validation, then the historical test.
- **Approval:** OWN-C. Layer: EXEC.
- **Depends on:** the DR-GV3 freeze, DR-GV1b. **Blocks:** every SW-A run.
- **Timing:** LATER.

#### DR-R6 · Cash-account settlement · P4
- **Issue:** a stop exit and a new entry at the same open would reuse unsettled proceeds. Per GAP, the broker rule
  is NOT VERIFIED (GAP R6 `:821-827`).
- **Why:** realism, and the live rules.
- **Options:**
  - (a) ignore it and disclose;
  - (b) a settled-cash rule in the simulation.
- **Recommended:** (b) if cheap to implement, otherwise (a). Broker confirmation is needed before paper/live.
- **Approval:** OWN-C + BRK. Layers: PL (EXEC if (b) is chosen).
- **Depends on:** DR-X2. **Blocks:** paper/live.
- **Timing:** LATER.

#### DR-GV1d · Paper / live authorization *(register addition)* · P4 · PL
- **Issue:** the draft marks SW-A BLOCKED_FOR_LIVE_USE until screening rows, D2 exit logic, the D15 checklist and the
  D10 ruling exist (`DRAFT :460`). No source defines the authorizing record.
- **Why:** to keep the PL layer separate.
- **Options:**
  - (a) authorize only after FORWARD-PASSED and every §8 item is resolved;
  - (b) paper trading earlier, for operational testing only.
- **Recommended:** (a) for live trading. (b) is an owner judgement, not recommended here, because the sources do not
  discuss it.
- **Approval:** OWN-C, with adviser inputs from §8. Layer: PL.
- **Depends on:** §8, DR-R6, the forward gate. **Blocks:** any paper or live order.
- **Timing:** LATER.

---

### 6.7 Text corrections (freeze approval only; no existing file is edited here)

#### DR-TXT · Wording corrections for the next revisions · P1 · B11
- **Issue:** the corrections that the sources found:
  1. SELF's status "INDEPENDENT AUDIT" should read "SELF-REVIEW" (REV-C15; D-23).
  2. PROP's "pre-event share units" should read "post-split share units". Add "assuming SPY stays at its `Close(s*)`
     level" (SELF X3-1; REV claim 13).
  3. The draft's §8 sentence "D12 does not apply" (D-26).
  4. The market-direction claim (→ DR-X3e).
  5. Relabel "about 220 events" as an illustrative lower bound under `DEFF = 1`, for `LB > 0` only (SELF S7-7).
  6. Disclose the dependence broken at block boundaries (SELF S7-3).
  7. Use the three verbs, acquire / compute / inspect, throughout (→ DR-U6f).
  8. The draft's U1 sentence on PEP is only partly supported (`REV :176-178`).
  9. The GV3 rationale (D-22).
- **Why:** accuracy of the record. None of these changes a decision.
- **Options:** none of substance.
- **Recommended:**
  - Apply them in **new** revision files, not by editing tracked documents before the `fwd-gate2` capture. Edits to
    tracked files make the capture refuse (DR-B0).
  - None is applied here.
- **Approval:** OWN-F.
- **Depends on:** — **Blocks:** the DR-GV3 freeze text.
- **Timing:** NOW, applied only as new files (or after the capture).

#### DR-GV5 · Stale OPS-1 text in the draft
- **Issue:** the draft says it is untracked (`DRAFT :470`, `:503-504`). It was committed in `80e94ad` (GAP GV5
  `:930-934`).
- **Why:** accuracy only.
- **Options:** none.
- **Recommended:** fix it in the next revision. The same constraint as DR-TXT applies.
- **Approval:** none.
- **Depends on:** — **Blocks:** nothing.
- **Timing:** NOW (applied in a new revision).

---

### 6.8 Outside SW-A: V2 protocol owner

#### DR-EXT1 · Protocol v2 §3.4 dividend carry factor
- **Issue:** REV asks the protocol owner to check the §3.4 carry factor against §11.2 share accounting
  (`REV :499`, REV-C6 `:731`).
  - Per REV, the problem can bind in the V2 total-return index only across missing bars. DAY-22 reports 0 missing
    bars in Stage H, so it is latent there (`REV :495-496`).
- **Why:**
  - It is a possible V2 accounting issue.
  - SW-A is unaffected if DR-S2b (b) is adopted, because SW-A then defines its own accounting.
- **Options:**
  - (a) record the question now, and review and (if needed) amend after the `fwd-gate2` terminal record;
  - (b) do nothing.
- **Recommended:** (a). **No V2 file may be changed before the capture** (DR-B0). This register does not touch V2.
- **Approval:** PROT. Layer: V2 protocol.
- **Depends on:** DR-U6c. **Blocks:** nothing in SW-A.
- **Timing:** AFTER-FWD2.

---

## 7. Dependencies

### 7.1 Graph (arrows point from prerequisite to dependant)

```
OPERATIONAL (independent of design)
  DR-B0 ── deadline 2026-12-09 16:15 ET (fwd-gate2 capture)

GOVERNANCE
  DR-S6b (feasibility, read first) ┄┄informs┄┄▶ DR-GV2
  DR-GV1a (hold) ─────────────────────────────▶ DR-GV2 ─▶ DR-GV3 ─▶ DR-GV3b ─▶ [FREEZE]
  DR-GV1a ─▶ DR-U6a ─┬─▶ DR-U6e ◀─ DR-U6b
                     │      ▲
                     │      └──── DR-U6c ─▶ DR-U6f ◀─ DR-U6a, DR-U6e
                     └─▶ DR-U6g
  DR-U6e, DR-S6b, DR-SW4 ─▶ DR-U6h
  DR-U6d ─▶ timing of [FREEZE]
  DR-QA1 ┄┄▶ approval of DR-S2b, DR-S7a

ESTIMANDS AND ACCEPTANCE (track RD)
  DR-GV2 ─▶ DR-SW4, DR-S7b (δ), DR-S1, DR-U1
  DR-S2 ─▶ DR-S2b ─▶ DR-S4 ◀─ DR-S1
  DR-S4 ─▶ DR-S4b ◀─ DR-X1b, DR-SW4
  DR-S4b ─▶ { DR-S5 ⇄ DR-S6 ⇄ DR-S7a }   (decided jointly)
  DR-S7b ─▶ DR-S6, DR-S7a, DR-S7e ;  DR-SW4 ─▶ DR-S5, DR-S6, DR-S7e, DR-S9
  DR-S3, DR-S10 ─▶ DR-S7c ─▶ DR-S7d ◀─ DR-S7a, DR-S6
  DR-S6, DR-U6f ─▶ DR-S9 ─▶ DR-U5
  DR-GV3 ─▶ DR-S8

EVENT TIMING (track RD)
  DR-T4 ─▶ DR-T2 ─▶ DR-T1 ◀─ DR-T3, DR-T6, DR-C1
  DR-T1 ─▶ DR-T1b ─▶ DR-T3 (Δ_max refines V3/V4)   [T1, T1b and T3 decided as one package]
  DR-T1 ─▶ DR-T5, DR-C4, DR-C5, DR-C6, DR-GV4
  DR-C1 ─▶ DR-C2, DR-C3
  {DR-T1, DR-C1..C7, DR-T5} ─▶ event-table hash ─▶ DR-S6 counts, DR-GV1b step 2

EXECUTION (track EX/RK)
  DR-S1, DR-SW4 ─▶ DR-X3a ─▶ DR-X3b, DR-X3c, DR-X3e, DR-R3 ─▶ DR-X3d ─▶ DR-R5
  DR-C6 ─▶ DR-X1b ─▶ DR-X2 ◀─ DR-X3a
  DR-X2 ─▶ DR-X1 ─▶ DR-X4, DR-X6, DR-X7
  DR-R1 ─▶ DR-X9 ─▶ DR-X5 ◀─ DR-R3
  DR-X3a ─▶ DR-R2 (P3)

DATA, EXECUTION AND PAPER/LIVE LAYERS
  DR-GV1a(lift) + DR-U6a..f + [FREEZE] + DR-U5 + DR-U4 + DR-T7 + DR-X8 ─▶ DR-GV1b (DATA)
  DR-GV1b ─▶ DR-GV1c (EXEC) ─▶ … forward gate … ─▶ DR-GV1d (PL)

SHARIA (separate; §8)
  DR-X2, DR-X1b ─▶ DR-SH4 (adviser) ┄┄▶ may constrain the DR-X2 choice ((c) or (d)) before the freeze
  DR-X3b ─▶ DR-SH2L ;  DR-SH1, SH2, SH3, SH4, SH5, SH6, DR-R6 ─▶ DR-GV1d
```

### 7.2 Hard ordering constraints

1. **DR-B0 has a calendar deadline** that is independent of everything else.
2. DR-GV1a and DR-S6b are read before DR-GV2. DR-GV2 comes before any DES decision.
3. DR-S2 → DR-S2b → DR-S4 → DR-S4b, before the joint {S5, S6, S7a} decision (as in `PROP :767-768`).
4. DR-X3a before DR-X2, because X2's breach test uses `S` (`PROP :769`).
5. DR-T2 before DR-T1 (`PROP :771`).
6. **DR-S7b (`δ`) and DR-SW4 (`z0`, `H`) are fixed before any price is read** (`PROP :770`; `DRAFT :383`).
7. DR-U6a–f before any acquisition request is drafted (`PROP :772`; SELF R-U6-0).
8. The event-table SHA-256 is committed before any price acquisition (`DRAFT :179-180`).
9. DR-GV1b (DATA) only after the DES freeze. DR-GV1c (EXEC) only after DATA. DR-GV1d (PL) only after §8.

### 7.3 Proposed owner agenda (a sequence, not a decision)

| Round | When | Entries |
|---|---|---|
| 0 | now; time-bound | DR-B0 |
| 1 | now | read DR-S6b; decide DR-GV1a, DR-QA1, DR-U6a, DR-U6g; then DR-GV2 |
| 2 | after DR-GV2 | DR-U6b, DR-U6c (definition), DR-U6d, DR-U6e, DR-U6f, DR-GV3, DR-GV3b |
| 3A | design: estimands | DR-SW4, DR-S7b → DR-S2 → DR-S2b → DR-S1 → DR-S4 → DR-S4b → DR-S3, DR-S10 → {DR-S5, DR-S6, DR-S7a} → DR-S7c → DR-S7d → DR-S7e → DR-S8 → DR-S9 |
| 3B | design: event timing | DR-T4 → DR-T2 → {DR-T1, DR-T1b, DR-T3} with DR-T6, DR-C1 → DR-T5 → DR-C2–C7 → DR-GV4 |
| 3C | design: execution | DR-X3a → DR-X3b, X3c, X3e, DR-R3 → DR-X3d → DR-R5 → DR-C6 → DR-X1b → DR-X2 → DR-X1 → DR-X4–X7, DR-X9 |
| 3D | design: other | DR-U1, DR-U2, DR-U3, DR-SH2L, DR-TXT, DR-U6h |
| 3E | parallel | send the §8 adviser questions, DR-SH4 first, so the ruling can inform DR-X2 before the freeze |
| 4 | freeze | the DR-GV3 freeze commit (subject to DR-U6d and DR-B0) |
| 5 | data layer | DR-U5, DR-U4, DR-T7, DR-X8 → DR-GV1b (EDGAR step, then the price step after the event-table hash) |
| 6 | execution layer | DR-R1, DR-R2, DR-R4 → DR-GV1c |
| 7 | paper/live layer | DR-R6, §8 → DR-GV1d |

---

## 8. Sharia, adviser and broker items (kept separate)

> **This section is not a fatwa.** It gives no ruling and does not label SW-A, or any instrument, halal or
> compliant. It records the questions and who must answer them. Statistical and trading design choices are in §6.
> Where a design choice affects a Sharia question (X2 → D12), the design entry is in §6 and the question is here.

| Entry | Who | Layer | Timing |
|---|---|---|---|
| DR-SH1 | owner + adviser | PL | ADV-WAIT |
| DR-SH2 | adviser | PL | ADV-WAIT |
| DR-SH2L | owner (freeze) | DES | NOW-SEQ |
| DR-SH3 | owner + adviser + broker | PL | ADV-WAIT |
| DR-SH4 | adviser | PL | ADV-WAIT |
| DR-SH5 | owner | PL | LATER |
| DR-SH6 | adviser | PL | ADV-WAIT |

#### DR-SH1 · D2: status change during a multi-day position; refresh cadence · P4
- **Issue:**
  - Per GAP, D2 is PROVISIONAL: close the position at the next regular session, with no grace period.
  - "Exit logic for multi-day positions does not exist."
  - No screening refresh cadence is fixed: `valid_days` is 1–92 with no default, and the quota is 10 calls a day.
  - Sources: GAP SH1 `:836-846`; DRAFT `:458`.
- **Why:** a 20-session holding needs a rule for how often held names are re-checked.
- **Options:**
  - Cadence: a value the owner sets (no source proposes one).
  - Timeline: the adviser confirms whether "next session" is required.
- **Recommended:** send the adviser question now. The owner sets the cadence and the quota plan before paper/live.
- **Approval:** OWN + ADV. Layer: PL.
- **Depends on:** — **Blocks:** DR-GV1d.
- **Timing:** ADV-WAIT.

#### DR-SH2 · D10: purification ruling · P4
- **Issue:**
  - Per GAP, it is ADVISER_REQUIRED.
  - No calculator exists.
  - The period, the scope of "total prohibited income" and the share basis are undefined.
  - The dividend-based formula was withdrawn.
  - Source: GAP SH2 `:848-859`.
- **Why:** positions may span ex-dates and period ends. Per GAP that is INF only, and not a ruling.
- **Options:** adviser ruling.
- **Recommended:** send the question to the adviser. No purification amount is computed until then.
- **Approval:** ADV. Layer: PL.
- **Depends on:** — **Blocks:** DR-GV1d.
- **Timing:** ADV-WAIT.

#### DR-SH2L · D10 ledger fields (a design item) · P1 · B11
- **Issue:** the SW-A ledger must keep the ex-dates, shares and amounts of dividends received, and period-end
  holdings, so that purification can be computed later (GAP SH2 `:856-859`; table `:989`).
- **Why:** the data cannot be reconstructed later if it is not recorded.
- **Options:** none of substance.
- **Recommended:** include the fields in the frozen ledger schema. This implies no ruling.
- **Approval:** OWN-F. Layer: DES.
- **Depends on:** DR-X3b. **Blocks:** the DR-GV3 freeze.
- **Timing:** NOW-SEQ.

#### DR-SH3 · D15: broker checklist; interest on idle cash · P4
- **Issue:**
  - Per GAP, D15 is PROVISIONAL: a cash account, no margin, opting out of stock lending, and no interest on idle cash
    (referred to the adviser).
  - A written broker checklist and an order path that refuses short, margin and derivative orders are required.
    Neither exists.
  - Source: GAP SH3 `:861-874`.
- **Why:** SW-A is mostly in cash between seasons, so the idle-cash interest question matters more (INF).
- **Options:** —
- **Recommended:**
  - the owner drafts the checklist;
  - the adviser rules on interest;
  - the broker confirms custody, lending and whether resting stops are adjusted on ex-dates (that last point links to
    DR-X3b).
- **Approval:** OWN + ADV + BRK. Layer: PL.
- **Depends on:** — **Blocks:** DR-GV1d.
- **Timing:** ADV-WAIT.

#### DR-SH4 · D12: sales at `O(e+1)` and any same-session exit · P4
- **Issue:**
  - D12 (day trading under T+1 and the possession rules) is ADVISER_REQUIRED.
  - Under DR-X2 (c), no simulated position is bought and sold in one session. But a sale at `O(e+1)` may fall on the
    purchase's settlement day (INF).
  - Per REV, D12's rationale records a reading that "resale is permitted once daman (liability) has passed, even
    before final settlement". **That is not a ruling.**
  - The pre-open collision path is relevant only if DR-X1b (a) is not adopted.
  - Sources: GAP SH4 `:876-882`; PROP `:473-483`; REV `:138-149`.
- **Why:** the ruling decides whether DR-X2 (c) is usable live, or whether (d) is needed.
- **Questions for the adviser:**
  1. Is a sale at the next session's open after purchase permissible?
  2. Does it matter if that sale falls before settlement completes?
  3. Is an entry-session exit permissible at all, if a variant ever needs one?
- **Options:** adviser ruling.
- **Recommended:** send now, so the answer can inform DR-X2 before the freeze.
- **Approval:** ADV. Layer: PL. Its effect on design is through the owner's DR-X2 choice.
- **Depends on:** DR-X2, DR-X1b. **Blocks:** DR-GV1d; it may constrain DR-X2.
- **Timing:** ADV-WAIT (the question can be sent now).

#### DR-SH5 · D13-A: Akinda licence and registry rows · P4
- **Issue:**
  - Per GAP, Akinda `/compliance` is the adopted screen ("Not a fatwa", per the vendor).
  - The registry has no rows.
  - The licence must be checked before rows are committed, because the repository is public.
  - Source: GAP SH5 `:884-891`.
- **Why:** nothing is tradable until rows exist.
- **Options:** —
- **Recommended:** the owner checks the licence before any row is committed.
- **Approval:** OWN. Layer: PL (also DES if DR-U3 (b) is chosen).
- **Depends on:** — **Blocks:** DR-GV1d.
- **Timing:** LATER.

#### DR-SH6 · Event-driven multi-week holding on public information · P4
- **Issue:** the draft identifies no specific question, but asks the adviser to confirm that event-driven
  multi-week holding on public releases raises no issue (OPEN-SH) (`DRAFT :459`; GAP SH6 `:893-897`).
- **Why:** completeness of the Sharia review.
- **Options:** adviser confirmation.
- **Recommended:** include it in the same adviser submission as DR-SH4.
- **Approval:** ADV. Layer: PL.
- **Depends on:** — **Blocks:** DR-GV1d.
- **Timing:** ADV-WAIT.

---

## 9. Decisions tied to `fwd-gate2` completion

**Principle.** No entry here uses `fwd-gate2` results, P001 data or any blind-period observation as an input. Where
`fwd-gate2` appears, it is a timing milestone: the existence of a committed terminal status (DR-U6c). That is in line
with DAY-22 §3.2.4 / v2.1 C17, as cited by SELF `:196-198`.

### 9.1 Cannot be decided, recorded or acted on before the `fwd-gate2` terminal record

| Entry | What must wait | Reason |
|---|---|---|
| DR-U6c (part 2) | committing the terminal-status record itself | it records the evaluation's outcome status |
| DR-EXT1 | any amendment of V2 protocol §3.4 | the capture refuses modified tracked files and diffs the v2.0.4 files (per REV `:195-199`, `:711`) |
| DR-U6b, DR-U6a | only if recording them requires editing existing V2 files | same reason. A new append-only record may be possible now (UNVERIFIED: `protocol_identity()` not read) |
| DR-U6d (b) | the deferred SW-A freeze commit | that is the definition of option (b) |
| DR-GV1b | any SW-A data authorization | if DR-GV1a adopts the recommended lift condition (the terminal record) |
| DR-GV1b (forward part), DR-U6e effect | any acquisition, computation or inspection of SW-A data dated ≥ 2026-10-08 | R-U6-1 / DR-U6f. Under fail-closed DR-U6b, not before 2027-01-07 16:15 ET either |
| DR-GV4 (optional check) | the 2026 pipeline agreement check | needs EDGAR access (AFTER-AUTH) |

### 9.2 Can be decided now, but take effect only after `fwd-gate2`

- DR-GV1a: the lift condition;
- DR-U6c: the definition of the record;
- DR-U6e: the forward start;
- DR-U6f: the isolation rule text;
- DR-U6h: the forward length.

### 9.3 May be deferred by owner choice

- DR-GV2 option (d) parks SW-A until after the `fwd-gate2` evaluation. That is a legitimate choice.
- If the owner wants V2-MOM's outcome before ranking SW-A against S1, DR-GV2 itself waits.

### 9.4 Not tied to `fwd-gate2`

Every other entry can be decided now, in the order of §7. **DR-B0 must be resolved before** the capture
(2026-12-09 16:15 ET, earliest).

---

## 10. Acceptance criteria

| # | Criterion | Status | Evidence |
|---|---|---|---|
| 1 | Every B0–B11 blocker is represented | PASS | §3 table: each of B0–B11 maps to at least one entry |
| 2 | Every unresolved P1/P2 item is represented | PASS | §3 GAP coverage: all 30 P1 rows (T3–T6, C1–C7, S1, S3, S5, S6, S8–S10, X4–X7, X9, R3, R5, U1–U3, GV4, SH2-L) and all 5 P2 rows (T7, U4, U5, X8, GV1); plus every P0, P3 and P4 row, and GV5 |
| 3 | Dependencies are explicit | PASS | "Depends on / Blocks" in every entry; §5 index; §7 graph, ordering constraints and agenda. The joint decisions ({S5, S6, S7a}; {T1, T1b, T3}) are named |
| 4 | Owner decisions and adviser decisions are distinguished | PASS | approval types (§1.3) on every entry; §8 keeps Sharia items separate, with a who-decides table; X2's design choice (owner) is separate from SH4 (adviser) |
| 5 | Research design, data access and execution approval are distinguished | PASS | §1.3 layers; DR-GV1b (DATA), DR-GV1c (EXEC), DR-GV1d (PL) are separate entries; the "Layer" column in §5 |
| 6 | No decision is marked approved | PASS | all 86 entries are OPEN; every "Recommended" is labelled as not approved |
| 7 | Source disagreements are recorded, not silently resolved | PASS | §4, D-01 to D-29, each linked to its entry |
| 8 | Each entry has the eight required fields | PASS | ID; issue with sources; why; options; recommended with reasoning; approval; blocks; timing |
| 9 | No repository facts or API capabilities invented | PASS | facts cite the five sources by line; second-hand facts are attributed ("per REV", "per GAP"); register additions are marked *(register)*; unverified items stay UNVERIFIED |
| 10 | No existing file or protocol modified | PASS | only this file was created (§11) |

---

## 11. Restrictions confirmation

- **Created:** `docs/sw-a-owner-decision-register-2026-11-04.md` only.
- **Not modified:** any existing research document, code, config, protocol or test.
- **Not opened:** Stage R, H or F data, `paper_state/`, P001, `fwd-gate2` results, the DAY-26C incident records.
- **Read:** the five SW-A documents in §0, plus `git status` and `git log` metadata.
- **Not run:** any network or API call, data acquisition, backtest, optimization, test, `fwd-gate2` or its
  preflight.
- **Not done:** nothing was staged, committed or pushed.
- **Operational:** this file is untracked. Under DR-B0 the owner must commit or remove it before the `fwd-gate2`
  capture (earliest 2026-12-09 16:15 ET).
