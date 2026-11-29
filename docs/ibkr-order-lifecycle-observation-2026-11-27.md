# IBKR Order Lifecycle Observation: Evidence Checklist and Log Format (2026-11-27)

> **Nature:** documentation only. This is a capture plan and log format for observing orders on the owner's own IBKR
> account. It adds no code, no IBKR connection, no credentials and no order-submission mechanism. It does **not**
> instruct or authorise placing any order. Whether any order is placed, in which account (paper or live), is the
> owner's decision outside this repository.
>
> **Changes nothing frozen:** the strategy spec `81095171…`, OIM-01 `22732bf7…`, LX-01 `e0a92ff0…`, the LX-12 broker
> policy `bd06b8ee…` (`ace7156`), Execution Core v1 and `execution/broker.py::BrokerPort` are all unchanged. The status
> stays: LX-12 **INCONCLUSIVE**, account **ACCOUNT_CAPABILITY_UNVERIFIED**, **NOT_LIVE_READY**, OOS **PAUSED**.
>
> **Update 2026-11-27:** one observed order on a **simulation** account (AAPL, MKT + OPG, 1 share) is recorded in §11.
> It is evidence about that one order only. It does not change any status above.

Labels follow the broker policy: **REPOSITORY FACT**, **BROKER FACT** (official IBKR documentation), **ACCOUNT FACT**
(observed on the owner's account), **INFERENCE**, **UNKNOWN**.

## 1. Starting point (REPOSITORY FACT)

| Item | State |
|---|---|
| Latest IBKR verification document | `docs/specs/breakout-retest-live-execution-broker-policy-v1.{json,md}` (2026-11-24). It records **no ACCOUNT FACT** ("none available") |
| Existing account-observation results in the repository | **NONE FOUND** before this document. No file recorded an IBKR order, status, fill or account observation. The first one is §11 (simulation account, 2026-11-27) |
| A 2026-11-26 verification document naming "continue the IBKR account observation at today's open" as the next step | **NOT FOUND** in this repository (searched every file mentioning IBKR). Any earlier observation exists only outside the repository: **UNKNOWN** here |
| IBKR adapter / SDK / credentials | none (broker policy RF-01, RF-04) |
| Interface used for observation | **UNKNOWN / LX-14 OPEN.** The log below records the source of every row so UI-based and API-based evidence stay distinguishable |

## 2. Today's session (REPOSITORY FACT, `execution/calendar.py`, exchange_calendars XNYS)

| | |
|---|---|
| Session | Friday 2026-11-27 |
| Regular open | 09:30 ET (14:30 UTC) |
| Close | **13:00 ET (18:00 UTC), early close** |
| Previous session | Wednesday 2026-11-25. Thursday 2026-11-26 (Thanksgiving) is **not** a session |
| D+1 of today | **Monday 2026-11-30** (weekend in between) |

Why this matters for LX-12.3 (INFERENCE): an OPG order entered after the 2026-11-25 open and before today's open
would cross a **holiday**. An OPG order entered after today's open would cross a **weekend**. Either one, if it exists,
is direct evidence for weekend/holiday routing. Record the entry time of every OPG order exactly.

## 3. Official IBKR semantics (BROKER FACT, read 2026-11-27)

Source: the TWS API reference at `interactivebrokers.github.io/tws-api/`. **Every page carries the banner "This
documentation is now deprecated."** The current IBKR Campus API page
(`https://www.interactivebrokers.com/campus/ibkr-api-page/twsapi-doc/`) returned HTTP 403 and was **not read**. Re-check
these facts against current documentation before implementing anything.

| ID | Semantics | Quote | Source | Status |
|---|---|---|---|---|
| OD-01 | Duplicate orderStatus | "Typically there are duplicate orderStatus messages with the same information that will be received by a client." | order_submission.html | CONFIRMED (deprecated docs) |
| OD-02 | orderStatus not guaranteed per change | "There are not guaranteed to be orderStatus callbacks for every change in order status." A market order that executes immediately "commonly will not" produce them | order_submission.html | CONFIRMED (deprecated docs) |
| OD-03 | Monitor executions too | "it is recommended to monitor the execDetails function in addition to orderStatus." | order_submission.html | CONFIRMED (deprecated docs) |
| OD-04 | Each fill is an execution event | "When an order is filled either fully or partially, the execDetails and commissionReport events will deliver Execution and CommissionReport objects." "Each partial fill has a separate ExecId." | executions_commissions.html; classIBApi_1_1Execution.html | CONFIRMED (deprecated docs) |
| OD-05 | Execution corrections | A correction arrives as an additional execDetails "with all parameters identical except for the execID"; it "differs from a previous ExecId in only the digits after the final period" (e.g. `.02` corrects `.01`) | executions_commissions.html; Execution class | CONFIRMED (deprecated docs) |
| OD-06 | orderStatus fields | `orderStatus(orderId, status, filled, remaining, avgFillPrice, permId, parentId, lastFillPrice, clientId, whyHeld, mktCapPrice)`: filled and remaining are separate fields | EWrapper reference | CONFIRMED for the signature. Parameter descriptions were read from a truncated page: **treat descriptions as UNVERIFIED** |
| OD-07 | Cancel request ≠ cancellation | PendingCancel: "a request has been sent to cancel an order but confirmation has not been received of its cancellation." Cancelled: "the balance of your order has been confirmed cancelled by the IB system." | order_submission.html | CONFIRMED (deprecated docs) |
| OD-08 | Status values | ApiPending, PendingSubmit, PendingCancel, PreSubmitted, Submitted, ApiCancelled, Cancelled, Filled, Inactive. Inactive: "not working … invalid or triggered an error. A corresponding error code is expected to the error() function." PendingSubmit: "Most commonly because exchange is closed." | order_submission.html | CONFIRMED (deprecated docs) |
| OD-09 | Identifiers | orderId: "The API client's order Id. May not be unique to an account." permId: "The TWS order identifier. The PermId can be 0 for trades originating outside IB." Order.permId: "The Host order identifier." cancelOrder works only for orders placed by the same client ID | Execution class; Order class; cancel_order.html | CONFIRMED (deprecated docs) |
| OD-10 | orderRef | "a user-customizable string that can be set from the API or TWS and will be associated with an order for its lifetime." | Execution class | CONFIRMED (deprecated docs). Candidate carrier for `execution_key` (LX-07 OPEN; not decided here) |
| OD-11 | OPG | "Use OPG to send a market-on-open (MOO) or limit-on-open (LOO) order." | Order class | CONFIRMED (consistent with broker policy IB-08) |

**Not established by the documents read (UNKNOWN):**
- whether `permId` is unique across sessions, days or accounts;
- whether an order can fill while a cancel is pending (a cancel/fill race) and how that is reported;
- the documented link between CommissionReport and Execution (only a code sample uses `ExecId`);
- the status an unfilled OPG/MOO quantity reports after the open (UK-04 / LX-12.4);
- any cutoff or post-cutoff behaviour for OPG orders (UK-01, UK-02 / LX-12.1, LX-12.2);
- how TWS / Client Portal **UI** status labels map to the API status values above.

The semantics in OD-01 to OD-10 are **hypotheses to check against the account**, not implementation assumptions.
§6 says which observation confirms or contradicts each one.

## 4. Evidence required per LX-12.x item

| Item | Question | Evidence that would resolve it | Can today's session provide it? |
|---|---|---|---|
| **LX-12.1** | MOO cutoff for NYSE-listed stocks | An official IBKR statement, **or** observed accept/reject of OPG orders for an NYSE-listed symbol at timestamps bracketing a candidate cutoff (e.g. 09:25, 09:28, 09:29 ET), including the exact error text on refusal | Only if such orders exist. One observation does not establish a cutoff; it bounds it. Record what happened, not a cutoff value |
| **LX-12.2** | What happens to an OPG order received after the cutoff | For an order entered after the cutoff: was it rejected (error code and text), or accepted and held? If held, which session did it execute in? (`exec_time` session date vs entry date) | Only if such an order exists |
| **LX-12.3** | Weekend/holiday routing | For an OPG order entered between the 2026-11-25 open and today's open: did it execute in **today's** opening auction (next XNYS session, crossing Thanksgiving)? For one entered after today's open: is it still working, and does it execute on 2026-11-30? | **Yes, if such an order exists** (§2). The weekend case completes on 2026-11-30 |
| **LX-12.4** | Terminal status of an unfilled MOO quantity | For any OPG order with `remaining > 0` after the auction: the final status value (or UI label) and its timestamp, the final `filled` and `remaining`, and any message | Only if an OPG order is unfilled or partly filled (rare for liquid stocks) |
| **LX-12.5** | SMART vs directed routing | Recorded destination (`SMART` / exchange) and the execution `exchange` of each fill | Yes, for any OPG fill. This is evidence only; LX-12.5 stays an OPEN decision |
| **LX-12.6** | Stock MOO in the paper account | Same capture on a **paper** account: accepted? status sequence? filled at the open? | Only if the observation is on a paper account. Record `account_type` |
| **LX-12.7** | Account permissions / MOO availability on the owner's account | An OPG + MKT stock order accepted (not rejected for permissions) on the owner's account, with order type, TIF and `outsideRth` as shown by IBKR | Yes, if any MKT+OPG order exists. An accepted order is the evidence; nothing is inferred from a non-OPG order |
| **LX-14** | Interface | The `source` column of every row (UI vs API) | Partly: it shows which interface produced which fields |

## 5. Capture log format

Capture in four append-only tables. Record values **verbatim** as IBKR shows them. Never correct, round or merge
values. Never record credentials, passwords, session tokens or full account numbers (keep the last 4 characters at
most). Where to store raw evidence (screenshots, exports, API logs) is an **owner decision**. It must not contain
secrets if it is ever committed.

Common columns on every row:
- `obs_id`: a running number;
- `source`: `TWS_UI` / `CLIENT_PORTAL_UI` / `MOBILE_UI` / `API_LOG` / `STATEMENT` / `OTHER:<name>`;
- `captured_at`: the observer's clock, ISO-8601 with a UTC offset;
- `evidence_ref`: the screenshot or export filename (stored outside the repository unless the owner decides
  otherwise).

### 5.1 ORDER (one row per order, static attributes)

| Field | Required | Notes |
|---|---|---|
| `local_ref` | yes | observer's label, e.g. `O1` |
| `account_type` | yes | `PAPER` / `LIVE`; account id **redacted** |
| `symbol`, `listing_exchange` | yes | e.g. `KO`, `NYSE`. Needed to separate Nasdaq (09:28 documented) from NYSE (UNKNOWN) |
| `side` | yes | expect `BUY` |
| `order_type` | yes | as shown (expect `MKT`) |
| `tif` | yes | as shown (expect `OPG`) |
| `outside_rth` | yes | as shown (expect false / unchecked) |
| `destination` | yes | `SMART` or the directed exchange (LX-12.5) |
| `total_quantity` | yes | whole shares |
| `entered_at` | yes | when the order was transmitted, with its timezone; **critical** for LX-12.1–12.3 |
| `entry_session_context` | yes | e.g. `after 2026-11-25 close, before 2026-11-27 open` |
| `order_id` | if shown | API/client order id. "May not be unique to an account" (OD-09) |
| `perm_id` | if shown | IBKR permanent id (OD-09) |
| `client_id` | if shown | API client id; 0 = TWS |
| `order_ref` | if shown | user reference (OD-10) |

### 5.2 STATUS (one row per status observation, duplicates included)

| Field | Required | Notes |
|---|---|---|
| `local_ref` / `perm_id` | yes | links to ORDER |
| `observed_at` | yes | the IBKR-reported time if shown, else the observer's clock. Say which in `time_basis` |
| `time_basis` | yes | `BROKER_REPORTED` / `OBSERVER_CLOCK` |
| `status_raw` | yes | verbatim (UI label or API value, e.g. `PreSubmitted`, `Submitted`, `PendingCancel`, `Cancelled`, `Filled`, `Inactive`) |
| `filled` | if shown | cumulative filled quantity |
| `remaining` | if shown | remaining quantity |
| `avg_fill_price` | if shown | verbatim |
| `last_fill_price` | if shown | verbatim |
| `why_held` | if shown | verbatim |
| `is_duplicate` | yes | `Y` if identical to the previous row for this order (OD-01). **Keep duplicates; do not delete them** |

### 5.3 EXECUTION (one row per fill, corrections included)

| Field | Required | Notes |
|---|---|---|
| `local_ref` / `perm_id` | yes | links to ORDER |
| `exec_id` | yes | one per partial fill (OD-04). A correction has a different suffix after the final period (OD-05) |
| `corrects_exec_id` | if any | the `exec_id` this row corrects |
| `exec_time` | yes | IBKR-reported execution time, verbatim, with timezone |
| `exec_session` | yes | XNYS session date of `exec_time`. **This is the D+1 / D+2 evidence** |
| `shares` | yes | this fill only |
| `price` | yes | this fill only, excluding commission |
| `cum_qty` | if shown | cumulative after this fill |
| `avg_price` | if shown | cumulative average after this fill |
| `exchange` | yes | execution venue (LX-12.5) |
| `side` | if shown | `BOT` / `SLD` |
| `commission` | if shown | from the commission report or statement; link it by `exec_id` |

### 5.4 MESSAGE / CANCEL (one row per error, warning, notice or cancel action)

| Field | Required | Notes |
|---|---|---|
| `local_ref` / `perm_id` | yes | links to ORDER (blank if account-level) |
| `at` | yes | with `time_basis` |
| `kind` | yes | `ERROR` / `WARNING` / `NOTICE` / `CANCEL_REQUESTED` / `CANCEL_CONFIRMED` / `CANCEL_FAILED` |
| `code` | if shown | IBKR error/message code, verbatim |
| `text` | yes | verbatim message text |
| `who` | for cancels | `OWNER` / `SYSTEM` (the broker cancelled or expired it without a request) |

## 6. Lifecycle cases (keep them separate)

Classify each order into exactly one case after its final row.

| Case | Definition from the log | What it verifies | Execution Core mapping (REPOSITORY FACT, no change) |
|---|---|---|---|
| **C1 Full fill** | EXECUTION rows sum to `total_quantity`; final status `Filled`, `remaining = 0` | OD-02/OD-03: did a fill arrive with **no** intermediate status rows? Does `avg_fill_price` equal the share-weighted EXECUTION average? | one or more `UpdateKind.FILL` → `FILLED` |
| **C2 Partial, then complete** | ≥2 EXECUTION rows with distinct `exec_id`s; an intermediate STATUS with `0 < filled < total` (if observed); final `Filled` | OD-04, OD-06: filled + remaining = total at every STATUS row; one exec per partial | `PARTIALLY_FILLED` → `FILLED` (fills appended) |
| **C3 Partial, remainder ended** | `0 < Σshares < total`; final status is not `Filled` | **LX-12.4**: the exact final status and timestamp of the unfilled remainder; record `who` (owner cancel vs system) | `PARTIALLY_FILLED` → `CANCELLED` or `EXPIRED`. **Which one IBKR's report maps to is UNKNOWN** |
| **C4 Unfilled after the open** | no EXECUTION row; the opening auction has passed | **LX-12.4** for zero fill; whether it reported `Cancelled`, `Inactive` or something else, and when | `ORDER_ACKNOWLEDGED` → `CANCELLED` / `EXPIRED` (mapping UNKNOWN) |
| **C5 Cancel requested** | a `CANCEL_REQUESTED` row exists | OD-07: time between request and confirmation; `PendingCancel` seen? Any EXECUTION after the request (race)? Final `filled` at confirmation | `CANCELLED` only on **confirmation**; a fill before confirmation is still a fill |
| **C6 Rejected / Inactive** | `Inactive` or a rejection message; no fill | OD-08: is an error code delivered with `Inactive`? Text verbatim | `REJECTED` (submit result or `UpdateKind.REJECTED`) |
| **C7 Held for a later session** | accepted, but `exec_session` ≠ the next XNYS session after `entered_at` | **LX-12.2 / LX-12.3**: evidence of D+2 routing, which LX-01 forbids | not reachable by design: the LX-01 local guard must prevent it (SubmissionGuard values still UNKNOWN) |

## 7. Link to LX-07 / LX-08 (questions the log must be able to answer later)

These are inputs for decisions that stay **OPEN**. Nothing is decided here.

| Open item | Question | Log fields that answer it |
|---|---|---|
| LX-07 id mapping | Which IBKR id is stable enough to be the `broker_ref` (opaque in `SubmitResult` / `OrderUpdate`)? `permId`, `orderId`+`clientId`, or `orderRef`? | ORDER `order_id`, `perm_id`, `client_id`, `order_ref`; does each stay the same across every STATUS and EXECUTION row? Across a TWS/Gateway restart? |
| LX-07 error classes | Which messages mean reject vs warning vs informational? | MESSAGE `kind`, `code`, `text`; the order's final status |
| LX-07 "not found" | After a lost response, can an order be found by `orderRef` / `permId`? | Whether the UI/API lists the order by those ids (record how it was looked up) |
| LX-08 source of truth | Do status rows and execution rows agree? | For each STATUS row, `filled` = Σ EXECUTION `shares` up to that time; `avg_fill_price` = weighted average; final `remaining` = total − Σ shares |
| LX-08 duplicates / gaps | Is idempotent handling needed? | STATUS `is_duplicate`; fills with no preceding STATUS (C1) |
| LX-08 corrections | Can a fill be revised after the fact? | EXECUTION `corrects_exec_id` |
| LX-06 partial fills | How often, and how is the remainder ended? | C2/C3 counts; C3 final status |

Reconciliation invariants to check on the finished log (all must hold, or the discrepancy is recorded as an
ACCOUNT FACT):
1. Σ EXECUTION `shares` (corrections replacing their originals) = final STATUS `filled`.
2. final `filled` + final `remaining` = ORDER `total_quantity`.
3. share-weighted Σ(`shares` × `price`) / Σ `shares` = final `avg_fill_price`, within IBKR's displayed precision.
4. every EXECUTION `exec_session` is the next XNYS session after `entered_at` (else case C7).
5. a status of Cancelled or Filled is never followed by a new EXECUTION.

## 8. Run sheet

**Before the open (by 09:25 ET):**
- [ ] For every working order: ORDER row (§5.1), especially `tif`, `outside_rth`, `destination`, `entered_at`, `perm_id`.
- [ ] Note whether any OPG order crosses Thanksgiving (entered after the 2026-11-25 open) → LX-12.3 holiday evidence.
- [ ] Screenshot the order list with ids visible and the account number masked.

**Around the open (09:28–09:45 ET):**
- [ ] STATUS row at every visible change, duplicates included. Record `time_basis`.
- [ ] EXECUTION row for every fill (`exec_id`, `exec_time`, `shares`, `price`, `exchange`).
- [ ] MESSAGE row for any warning or error, verbatim.

**After the auction (from ~09:45 ET to the 13:00 ET early close):**
- [ ] Final STATUS of each order; classify it as C1–C7 (§6).
- [ ] For C3/C4: the final status label and timestamp of the unfilled quantity (LX-12.4).
- [ ] For any cancel: `CANCEL_REQUESTED` and `CANCEL_CONFIRMED` rows, plus any execution between them.
- [ ] Export or screenshot the executions/trades list for the day.

**After the session / statement available:**
- [ ] Cross-check EXECUTION rows against the broker statement or trade confirmation (`source = STATEMENT`).
- [ ] Check the invariants in §7.
- [ ] Any OPG order still working over the weekend: re-observe on Monday 2026-11-30 at the open (LX-12.3 weekend case).

## 9. Recording results

- Results are recorded in §11 of this document (owner instruction, 2026-11-27). This document is not a frozen
  contract. The frozen specs are never edited to hold results.
- Each LX-12.x item gets one of: `ACCOUNT FACT observed` (with log row references), `NOT OBSERVED today`, or
  `CONTRADICTS <OD-xx / IB-xx>`.
- A single observation is recorded as what it is (one order, one day). It does not, by itself, change LX-12 from
  INCONCLUSIVE. Any status change, and any change to LX-01, needs a new dated contract version and owner approval.

## 10. Still UNKNOWN after this document

- Any IBKR account observation made before today: not in the repository.
- NYSE MOO cutoff (LX-12.1), post-cutoff handling (LX-12.2), unfilled-quantity status (LX-12.4) and live-account
  permissions (LX-12.7).
- Weekend routing, and holiday routing for an order entered **before** the holiday (LX-12.3). One holiday case is
  observed for one order (§11.7).
- Simulation-account MOO beyond the single observed Nasdaq-listed order (LX-12.6).
- The interface (LX-14), and so which of the fields in §5 are observable at all.
- The `permId` uniqueness scope, the cancel/fill race, and the CommissionReport linkage (§3).
- The current (non-deprecated) IBKR API documentation for all of §3 (Campus page not read, HTTP 403).

## 11. Observation record: AAPL MKT + OPG order, simulation account (ACCOUNT FACT, simulation only)

- Recorded on 2026-11-27 from the owner's report and three screenshots:
  - the order in `PreSubmitted` state;
  - the completed trade, `Filled` at 19:30 for 358.24 on NASDAQ;
  - the account shown as a simulation account.
- The screenshots are kept by the owner outside the repository. Their filenames were not provided.
- **Source:** an IBKR UI (`source = UI`). The application (TWS, Client Portal or mobile) is not stated.
- **Scope:** one order, one session, a **simulation account**, one Nasdaq-listed stock. Nothing here is a fact about a
  live account or about IBKR behaviour in general.
- **Not available:** the trade-detail menu exposed no execution identifiers or further execution details. Those fields
  are recorded as `NOT SHOWN` and were not reconstructed.

### 11.1 ORDER

| Field | Value | Basis |
|---|---|---|
| `local_ref` | `O1` | observer label |
| `account_type` | `SIMULATION` | observed (screenshot) |
| account id | `****4288` | observed; redacted per §5 |
| `symbol` | `AAPL` | observed |
| `listing_exchange` | Nasdaq | REPOSITORY FACT (broker policy RF-06), not from the screenshots |
| `side` | `Buy` | observed |
| `order_type` | `Market` (UI label) | observed |
| `tif` | `OPG` | observed |
| `outside_rth` | NOT SHOWN | — |
| `destination` | NOT SHOWN (SMART vs directed unknown) | — |
| `total_quantity` | 1 | observed |
| `entered_at` | `2026-11-26 14:24` verbatim; **timezone NOT SHOWN** | observed |
| `entry_session_context` | 2026-11-26 is Thanksgiving, not an XNYS session. Read as ET, UTC or Tashkent time, 14:24 falls on 2026-11-26 ET: after the 2026-11-25 close and before the 2026-11-27 open | derived (calendar, §2) |
| `order_id`, `perm_id`, `client_id`, `order_ref` | NOT SHOWN | — |

### 11.2 STATUS

| # | `observed_at` | `time_basis` | `status_raw` | `filled` | `remaining` | Note |
|---|---|---|---|---|---|---|
| S1 | NOT RECORDED (screenshot capture time not given) | — | `PreSubmitted` | NOT SHOWN | NOT SHOWN | initial status, before the open |
| S2 | NOT SHOWN separately from the execution time | — | `Filled` | 1 | 0 | final status |

- The evidence is two UI snapshots, not a continuous status stream.
- Any intermediate status (for example `Submitted`) and any duplicates: **NOT OBSERVED**. Their absence is not
  evidence that none occurred.

### 11.3 EXECUTION

| Field | Value | Basis |
|---|---|---|
| `exec_id` | NOT SHOWN | the UI exposes no execution identifier |
| `exec_time` | `19:30` on 2026-11-27, shown in Tashkent time (UTC+5) | observed; minute precision only |
| `exec_time` converted | 14:30 UTC = **09:30 ET** | conversion, not shown in the UI |
| `exec_session` | 2026-11-27 | derived |
| `shares` | 1 | observed (`Filled/remaining = 1/0`) |
| `price` | 358.24 USD | observed |
| `exchange` | `NASDAQ` | observed |
| `side` | `Buy` | observed |
| `cum_qty`, `avg_price`, `commission` | NOT SHOWN | — |

### 11.4 MESSAGE / CANCEL

- No error, warning or cancel was reported in the evidence.
- This means none was reported. It does not establish that none occurred.

### 11.5 Case classification

**C1 Full fill.**

The §6 questions for C1 cannot be answered from UI snapshots:
- whether the fill arrived without intermediate status updates (OD-02 / OD-03);
- whether `avg_fill_price` equals the execution average.

### 11.6 Invariants (§7)

| # | Check | Result |
|---|---|---|
| 1 | Σ executed shares = final `filled` | 1 = 1, **holds** for the single UI trade row. Corrections cannot be checked without execution ids |
| 2 | `filled` + `remaining` = `total_quantity` | 1 + 0 = 1, **holds** |
| 3 | weighted average = `avg_fill_price` | **not checkable**: one price shown, no separate average |
| 4 | execution session = the next XNYS session after entry | entry on 2026-11-26 (not a session) → next session 2026-11-27 = `exec_session`, **holds**. Not case C7 |
| 5 | no execution after a terminal status | **not checkable** from snapshots. No later execution was seen |

### 11.7 LX-12.x status after this observation

| Item | Status | Basis and limits |
|---|---|---|
| **LX-12.1** NYSE cutoff | **NOT OBSERVED / UNKNOWN** | AAPL is Nasdaq-listed, and the order was entered about a day before the open, far from any cutoff |
| **LX-12.2** after-cutoff handling | **NOT OBSERVED / UNKNOWN** | the order was not entered after a cutoff |
| **LX-12.3** holiday routing | **OBSERVED for this order** | See detail (a) below |
| **LX-12.4** unfilled-quantity status | **NOT APPLICABLE for this order**; UNKNOWN in general | fully filled (1/0); no unfilled quantity existed |
| **LX-12.5** routing / exchange | **OBSERVED (execution venue only)** | See detail (b) below |
| **LX-12.6** stock MOO, simulated account | **OBSERVED for this order** | See detail (c) below |
| **LX-12.7** owner's account permissions | **NOT OBSERVED for a live account**; `ACCOUNT_CAPABILITY_UNVERIFIED` unchanged | the simulation account accepted MKT + OPG (LX-12.6). Live-account capability is not shown by a simulation account |
| **LX-14** interface | evidence only | the UI did not expose `orderId`, `permId` or `execId`, so this observation cannot inform the LX-07 id mapping |

Details:

- **(a) LX-12.3, holiday routing.**
  - What was observed: an OPG order entered on 2026-11-26 (Thanksgiving, not an XNYS session) was held
    (`PreSubmitted`). It executed on 2026-11-27 at 09:30 ET, the next XNYS session.
  - Limit: the entry was on the holiday itself, so "next calendar day" and "next exchange session" are the same day
    (2026-11-27). This observation does not tell them apart.
  - Not observed: an order entered **before** a holiday (where the next calendar day is the holiday), and the
    weekend case.
- **(b) LX-12.5, routing / exchange.**
  - What was observed: the fill shows exchange `NASDAQ`. That is AAPL's primary listing (RF-06), consistent with IB-05.
  - Not observed: the order destination (SMART vs directed). The routing decision stays **OPEN**.
- **(c) LX-12.6, stock MOO in a simulated account.**
  - What was observed: a stock MKT + OPG order on the simulation account was accepted (`PreSubmitted`) and filled
    1/0 at the open.
  - Limit: one order, one Nasdaq-listed stock.

### 11.8 Consistency with the documented semantics

Each line below is **consistent** with the documentation. None is proof of the documented behaviour.

- `PreSubmitted` before the open fits OD-08 ("accepted by the IB system and … yet to be elected").
  - INFERENCE: that this is the state an OPG order holds while it waits for the open.
- Held and executed at the next open fits IB-03 ("held in the system and submitted when the market opens").
- The `NASDAQ` venue fits IB-05 (smart-routed MOO goes to the primary listing exchange). The destination was not shown.
- The 09:30 ET fill time fits an opening-auction execution.
  - INFERENCE: the UI does not label the fill as an auction execution and shows minutes only.
  - IB-05 notes that the official opening print may differ from 09:30:00.

### 11.9 What this observation does not establish

- Any behaviour of a **live** account (LX-12.7).
- The NYSE cutoff, or what happens after a cutoff (LX-12.1, LX-12.2).
- Weekend routing, or routing for an order entered before a holiday (LX-12.3).
- The terminal status of an unfilled quantity (LX-12.4).
- The order destination, and the routing decision (LX-12.5).
- Any identifier semantics (`orderId`, `permId`, `execId`, `orderRef`), the duplicate-status or missing-status
  behaviour (OD-01, OD-02), partial fills or cancellations.
- A change to LX-12 **INCONCLUSIVE**. The frozen broker policy (`bd06b8ee…`) is not edited. Any status change needs a
  new dated contract version and owner approval (§9).
