# Breakout-Retest Live Execution Boundary v1 (OIM-01)

> **Canonical contract:** `docs/specs/breakout-retest-live-execution-boundary-v1.json`. If this file ever
> disagrees with it, the JSON wins.
> **OIM-01:** `DEFINED_CONTRACT`, revision r1 after a review that returned `CHANGES_REQUIRED`; now pending
> acceptance. **Live readiness:** `NOT_LIVE_READY`.
> **r1 changes:**
> - the +15 min readiness delay is no longer a requirement (now LX-09, OPEN);
> - the all-symbol completeness gate is no longer frozen (now LX-10, OPEN);
> - counting pending orders against portfolio limits is no longer frozen (now LX-11, OPEN).
> **Binds to:** `docs/specs/breakout-retest-strategy-v1.json`, LF SHA-256 `81095171…4f3774`, commit `8291c7b`.
> The canonical entry stays **`SIGNAL_BAR_CLOSE`**. No new entry model is introduced. OOS stays **PAUSED**.

This contract states where the historical model ends and a future live execution layer begins. It contains no
code, it connects to no broker, and it does not define an order system.

## 1. What already exists (inspected)

| Existing piece | Where | Use here |
|---|---|---|
| XNYS calendar (`exchange_calendars` 4.13.2) | `paper/runner.py:103-121` (`latest_completed_session`), `paper/data.py:58-62`, `thesis/calendar.py:15` | **Reuse** for sessions, official closes (including early closes) and holidays |
| Data-ready time (V2-MOM paper runner) | `paper/config.py:25,40-42`: `ready_time` = official close + 15 min | **Not adopted.** It is an operational constant of the V2-MOM-P001 paper runner. Breakout-Retest evidence does not establish it, and it is not Breakout-Retest evidence. The delay is LX-09 (OPEN) |
| Bar label ↔ session | `acquisition/v2/sessions.py:71-79`: the label is 00:00 New York on the session date | **Reuse** for bar identity |
| Idempotent catch-up runner | `paper/runner.py` (lock, atomic writes, per-session commit point, NOOP), `paper_orb/runner.py` | **Pattern** only. Those runners are V2-MOM / ORB specific |
| Fail-closed data checks | `paper/data.py` (`DataFailClosed`) | **Pattern** for checking each symbol's bar (never repair). It is not a session-completeness policy (LX-10) |
| Signal identity formula | `signals/payload.py:39-47` (`compute_signal_id`) | **Reuse the formula** |
| Signal dedup store | `signals/dedup.py` (`DedupStore`) | **Not reusable**: entries expire, and a signal may be re-shown after the cooldown |
| Live scanner | `signals/scanner.py`, `/scan` in `telegram_bot/handlers.py:262` | **Not an execution trigger**, for three reasons below |
| Closed-bar filter | `data/bars.py` (`filter_closed_bars`) | **Not the boundary**: it uses interval arithmetic (label + 1 day), not the calendar |
| RTH helpers | `data/session.py` (fixed 16:00 close) | **Not for T1**, because it does not know early closes |
| Order / fill / broker model | — | **Absent**. No trading endpoint exists, and tests forbid order endpoints |

Why the live scanner is not an execution trigger:
- Its output is decision support, not an order instruction (`signals/payload.py:16-19`).
- `scan_universe` fetches bars with `closed_only=False`, so it can evaluate a daily bar that is still forming.
- It adds a recency filter, an optional score filter and an entry zone, none of which are part of the frozen
  contract.

## 2. Signal boundary

| Symbol | Definition |
|---|---|
| `D` | an XNYS session date (New York calendar date) |
| Bar `D` | the label `label_for(D)`, which equals `entry_ts` when `D` is the confirmation bar |
| **T0** | `open(D) ≤ t < close(D)`. Bar `D` is forming, and nothing from it may enter the strategy frame |
| **T1** | `close(D)`, the **official calendar close** (early closes included). This is the signal availability boundary |
| **T_ready** | **OPEN (LX-09).** The earliest processing time, with `T_ready ≥ T1`. The delay after T1 is not defined here. The V2-MOM 15-minute constant is **not** adopted |
| **T_detect** | the wall-clock time at which session `D` is evaluated (`≥ T_ready`). It is recorded with every signal |

**Hard bound (DEFINED):** nothing is evaluated before T1.

**Data available at the boundary:**
- for each symbol evaluated, its completed daily bars up to and including `D`;
- the frozen code and parameters, checked by hash.

Nothing after `D` is available.

**Bar validity (DEFINED).** A symbol is evaluated for `D` only on a valid, completed bar `D`. Missing or invalid
bars are never repaired or forward-filled.

**Session completeness: OPEN_IMPLEMENTATION_DECISION (LX-10).**
- **The question:** when some symbols have a valid bar `D` and others do not, should the system wait, process the
  session partially, or skip it? No policy is defined here.
- **Withdrawn rule:** an earlier draft made the whole session `NOT_READY` if any symbol lacked bar `D`. That is
  withdrawn as a frozen rule.
- **Two separate concerns:**
  - the 25-symbol evidence universe is a fixed identity (hash `10689b63…`), and it is unchanged;
  - live data completeness is an operational policy. The historical evidence does not define it, because the
    evidence snapshots were complete by construction.
- **Fact to weigh:** historical admission ranks all of a session's candidates in `(entry_ts, symbol)` order
  (`backtest/portfolio.py:641`). Any partial-session policy changes which candidates exist at admission.

**Evaluation rule.**
- Run `generate_breakout_retest_signals` on each symbol's frame ending at bar `D`.
- A **new** signal for `(symbol, D)` exists only if the output contains a setup with
  `entry_ts == label_for(D)`.
- Earlier setups are history and are never re-signalled.
- The canonical function emits at most one setup per symbol per bar.

**Exactly once.** Each signal is recorded once. Re-processing session `D` is a NOOP.

**Determinism.**
- The signal set is a function of the frozen code, the parameters and the input bars.
- Each processed session records an input content hash, following the paper runner's `input_manifest_sha256`
  pattern.
- Known caveats: the history window (OIM-04) and the adjustment policy (OIM-03).

**Late jobs.**
- Processing late does not change the signal: its identity, its price (`close[D]`) and its stop/target depend only
  on bars up to `D`.
- `T_detect` is recorded.
- Whether a late signal may still be submitted is **LX-02 (OPEN)**.
- Catch-up processes sessions in calendar order, each on a frame ending at that session, and never skips one
  silently.

## 3. Historical vs live (mandatory distinction)

| | Historical model (evidence) | Live model |
|---|---|---|
| `close[D]` | the signal price **and** the assumed fill | the signal price and **availability boundary only** |
| Order | none | created after `T_ready` |
| Fill | at `close[D]` | later, at a broker-determined price |

**Prohibited claims:**
- that a live fill happened at `close[D]`;
- that live results reproduce the historical fill model.

The deviation must be recorded per trade: fill price vs signal price, and fill time vs T1.

If LX-01 chooses an order for the next session's open, live fills would resemble the non-canonical `next-open-v1`
experiment. That would not make next-open canonical.

## 4. Order state model (contract only; no repository model exists)

```
SIGNAL_DETECTED ──► SIGNAL_NOT_ADMITTED                       (terminal: frozen portfolio skip reasons)
       │        └─► SIGNAL_EXPIRED                            (terminal: validity window LX-02)
       ▼
ORDER_SUBMISSION_PENDING ──► ORDER_SUBMITTED ──► ORDER_ACKNOWLEDGED ──► FILLED      (terminal → position)
   (intent recorded before         │      │                  ├──► PARTIALLY_FILLED ──► FILLED / CANCELLED / EXPIRED
    any broker call)               │      │                  └──► REJECTED / CANCELLED / EXPIRED
                                   │      └──► REJECTED
                                   └──► ORDER_SUBMISSION_UNKNOWN ──► reconcile (LX-07); never resubmit blindly
```

Commit points:
- **A:** the signal is recorded.
- **B:** the submission intent is recorded, before the broker call.
- **C:** the acknowledgement is recorded.

The position lifecycle after `FILLED` is outside OIM-01.

## 5. Delays, failures and restarts

| Situation | Contract |
|---|---|
| Before T1 (or before `T_ready` once LX-09 is decided) | **RETRYABLE**: `NOT_READY`, nothing written |
| Bar `D` not yet available for a symbol | **RETRYABLE** for that symbol, never repaired. Session-level handling is LX-10 |
| Transient data failure before the signal is recorded | **RETRYABLE**: re-run the session (idempotent) |
| Lock held | **RETRYABLE**: `LOCKED` |
| Duplicate signal (key exists), or session already processed | **NOOP** |
| Portfolio admission skip | **TERMINAL**: `SIGNAL_NOT_ADMITTED` |
| Rejected order | **TERMINAL**: `REJECTED`. No automatic new order for the same key. Any re-attempt policy is LX-07 |
| Cancelled or expired order | **TERMINAL** |
| Partial fill | **Not a failure**: `PARTIALLY_FILLED`. The policy is LX-06 |
| Broker/API timeout | `ORDER_SUBMISSION_UNKNOWN`. Reconcile before anything else; the mechanism is **LX-07 (OPEN)** |
| Hash mismatch, or a recorded session that no longer reproduces | **HALT_FAIL_CLOSED**: an operator must act (as the paper runner's `InconsistentState`) |
| Restart before the signal is recorded | re-evaluate; the key is the same |
| Restart after signal detection | resume from `SIGNAL_DETECTED`; LX-02 applies |
| Restart after the submission intent or the submit | **reconcile with the broker by key before any action; never resubmit blindly** |
| Restart after the fill | reconcile the position. The key is consumed and never re-enters |
| Local state and broker state disagree | **HALT_FAIL_CLOSED**. The source-of-truth policy is LX-08 |

## 6. Price semantics

| Price | v1 meaning |
|---|---|
| Signal price | `close[D]` (`TradeSetup.entry_price`), fixed at T1 |
| Historical fill price | `close[D]` (evidence only) |
| Order price | **OPEN (LX-01)**. No order type, limit or market order is defined in the repository |
| Live fill price | **NOT GUARANTEED**. It depends on broker execution and is recorded as reported |
| Stop / target | from the signal at T1: `zone.bottom − 1.0 × ATR[D]` / resistance or 2R. They are **not** recomputed from the fill |

Recorded for every trade: the signal price, the order price, every fill price, quantity and time, the stop and the
target.

## 7. Stop / target

- **DEFINED:** the levels come from the signal and stay fixed. Protection must never exceed the filled quantity.
- **OPEN:**
  - LX-04: when protection becomes active, and whether it can exist before the fill;
  - LX-05: an entry fill at or beyond the stop or target. This cannot happen in the historical model;
  - LX-06: how protection follows partial fills;
  - LX-03: whether live R is measured from the signal price or the fill price. Both are recorded;
  - OIM-02: gap-through stops. The evidence fills at the level, and live gap fills will be worse. The baseline
    already measured this: 20 of 112 stops in P1 and 20 of 69 in P2 gapped through.

## 8. Identity and idempotency

- `signal_id = compute_signal_id(symbol, setup_type="breakout_retest", entry_ts=D.isoformat(), mode="SWING")`, the
  existing formula. Entry price is deliberately not part of it.
- `execution_key = (contract_id, "breakout-retest-strategy-v1", signal_id)`.
- Rules:
  - one signal record per key, written before any order action;
  - **at most one entry order per key, ever**;
  - the idempotency record never expires;
  - re-detecting an existing key is a NOOP.
- **Pending orders and portfolio limits: OPEN_IMPLEMENTATION_DECISION (LX-11).**
  - **Under consideration:** a symbol with a non-terminal entry order would count toward per-symbol occupancy, the
    position count and open risk.
  - **Rationale:** pending orders can reserve future portfolio capacity. The exact treatment must be finalized
    together with live risk and state reconciliation (LX-08, OIM-06).
  - **Not a historical rule:** the historical simulator has no pending-order state, and the frozen portfolio rules
    are unchanged.
- How the key maps to a broker-side order id is **LX-07 (OPEN)**.

## 9. Session timing

The existing calendar helpers are the only source; no new calendar is introduced.
- **Bar close:** always the official calendar close, never a fixed 16:00.
- **Early close:** T1 is the early close. The `T_ready` offset is LX-09 (OPEN).
- **Holiday:** there is no session, so no bar and no evaluation.
- **Missing or invalid bar:** the symbol is not evaluated on it. The session-level policy is LX-10 (OPEN).
- **Delayed bar:** the symbol waits until its bar `D` is valid. How long to wait is LX-02 / LX-09 (OPEN).
- **Intraday stop/target monitoring:** OIM-02 (OPEN).

## 10. Readiness boundary

**Defined now:**
- T0, T1 (the official XNYS close, including early closes) and T_detect;
- the data available at the boundary (bars up to `D` only), with no evaluation on missing or invalid bars;
- the evaluation rule, exactly-once recording and the determinism record;
- the historical vs live separation;
- the separation of signal, order and fill prices;
- the signal and execution identity, one order per key, and non-expiring idempotency;
- the order state model;
- restart behavior at each commit point;
- the broker-independent failure classes;
- calendar handling;
- that the stop/target levels come from the signal.

**Not yet defined:**

| ID | Open item |
|---|---|
| LX-01 | Order type, time-in-force and target session |
| LX-02 | Signal validity window |
| LX-03 | Sizing reference price and live R |
| LX-04 | Protection activation |
| LX-05 | Entry fill beyond the levels |
| LX-06 | Partial fills |
| LX-07 | Broker order-id mapping, timeouts, retries and errors |
| LX-08 | Reconciliation source of truth and state store |
| LX-09 | Data-readiness / processing delay after T1 (the V2-MOM 15-minute constant is not adopted) |
| LX-10 | Session data-completeness policy |
| LX-11 | Whether and how pending entry orders count against portfolio limits |

Also still open, from the strategy spec:
- OIM-02: stop/target orders and gaps;
- OIM-03: data source and adjustment;
- OIM-04: history window;
- OIM-05: share rounding;
- OIM-06: equity, cash and open-risk source;
- OIM-07: unhashed dependencies;
- OIM-08: universe and Sharia gate.

**OIM-01: `DEFINED_CONTRACT`, pending owner review. Live readiness: `NOT_LIVE_READY`.**
