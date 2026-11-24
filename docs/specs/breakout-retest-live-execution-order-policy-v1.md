# Breakout-Retest Live Execution Order Policy v1 (LX-01)

> **Canonical contract:** `docs/specs/breakout-retest-live-execution-order-policy-v1.json`. If this file ever
> disagrees with it, the JSON wins.

## 1. Status

| | |
|---|---|
| LX-01 | **FROZEN_DECISION**. It also resolves OIM-01's LX-02 (signal validity) by reference; OIM-01 itself is not edited |
| Live readiness | **NOT_LIVE_READY** |
| Strategy | `CONDITIONALLY_ACCEPTED_FOR_CONTINUED_VALIDATION`. The canonical entry stays **`SIGNAL_BAR_CLOSE`** (unchanged) |
| OOS / forward | **PAUSED** |
| Binds to | the strategy spec (`81095171…`, `8291c7b`) and OIM-01 (`22732bf7…`, `cbf987a`, not modified) |

Labels used:
- **FROZEN DECISION:** decided here.
- **OPEN IMPLEMENTATION DECISION:** explicitly not decided.
- **BROKER FACT:** from official Alpaca documentation, read on 2026-11-24. It must be re-verified before
  implementation.
- **REPOSITORY FACT:** read from this repository.
- **ASSUMPTION:** stated, not verified.

## 2. Scope

This document decides the live **entry** order's type, time-in-force, target session, validity window, late
handling, extended-hours policy and persistence. It contains no code and connects to no broker. It changes no
strategy, parameter, OIM-01 rule, protocol or research artifact.

## 3. Repository facts

| ID | Fact | Reference |
|---|---|---|
| RF-01 | No order, fill, TIF or broker abstraction exists, and tests forbid order endpoints | `paper/__init__.py:3`, `tests/test_day27_paper.py:226-231`, `tests/test_orb.py:304` |
| RF-02 | The historical baseline fills at the confirmation bar's close | strategy spec, `entry.canonical_entry` |
| RF-03 | T1 is the official XNYS close (including early closes). One entry order per `execution_key`. No blind resubmission | OIM-01 |
| RF-04 | The project's existing term for "after the close of t, fill at the open of t+1" is **market-on-open t+1**. This comes from the V2 research protocol, not Breakout-Retest evidence. Opening-auction fill realism is disclosed there as unsolved (Q6) | `artifacts/day16/research-protocol-v2.md:330-336, :570` |
| RF-05 | `next-open-v1` entered at the next open. It is **NON_CANONICAL** and not a v1 variant | strategy spec, `entry.next_open` |
| RF-06 | All strategy research uses regular-session daily bars, and intraday research excluded extended hours | strategy spec, `data_contract`; `backtest/day_engine.py:104,129` |
| RF-07 | The repository uses Alpaca for market data only. No execution broker has been selected | `paper/config.py:27` |

## 4. Broker facts (Alpaca; reference only, not a broker selection)

Source: <https://docs.alpaca.markets/docs/orders-at-alpaca>, read on 2026-11-24.

| ID | Fact |
|---|---|
| BF-01 | Order types: market, limit, stop, stop-limit (plus bracket, OCO, OTO, trailing stop) |
| BF-02 | `opg` + market = market-on-open (MOO). It is "eligible to execute only in the market opening auction", and "Any unfilled orders after the open will be cancelled" |
| BF-03 | "OPG orders submitted after 9:28am but before 7:00pm ET will be rejected." "OPG orders submitted after 7:00pm will be queued and routed to the following day's opening auction" |
| BF-04 | On-open orders are routed to the primary exchange and execute per its auction rules, not necessarily at exactly 9:30 |
| BF-05 | OPG is marked "Yes*", and the footnote reads "Please contact the sales team for any TIF marked with a*". **MOO availability is not automatic** |
| BF-06 | OPG and CLS are **not supported for fractional orders** |
| BF-07 | A `day` order submitted after the close is queued for the following trading day. It is regular-hours only by default and is cancelled if unfilled after the closing auction |
| BF-08 | CLS orders submitted between 3:50pm and 7:00pm ET are rejected |
| BF-09 | Extended-hours eligibility requires a **limit** order with TIF `day` or `gtc` and `extended_hours=true` |
| BF-10 | GTC orders are auto-cancelled after 90 days |
| BF-11 | Each order carries a client order id. The page does not say how duplicate ids are handled |

The page does not document:
- opening-auction partial-fill handling beyond the cancellation rule;
- where an order queued after 19:00 ET is routed when the next session follows a weekend or holiday;
- differences between paper and live trading for OPG.

## 5. Canonical order policy (FROZEN DECISION)

> **One MARKET-ON-OPEN BUY order for the opening auction of D+1**, where D+1 is the first XNYS session after the
> signal session D. Regular session only. The order never persists beyond that opening auction. A signal that
> cannot be placed into that auction **expires**.

| Field | Value |
|---|---|
| Side | BUY (the strategy is long only) |
| Order type | MARKET |
| Time-in-force | AT_THE_OPENING, i.e. the opening auction only (Alpaca: `time_in_force=opg`) |
| Target session | D+1, from the exchange calendar (weekends and holidays skipped) |
| Target event | the D+1 opening auction on the primary listing exchange |
| Extended hours | forbidden |
| Multi-session persistence | forbidden |

## 6. Order type: MARKET (FROZEN DECISION)

- **Why it matches the strategy:**
  - the strategy has no live entry-price rule (`SIGNAL_BAR_CLOSE` is a historical fill convention, and the frozen
    spec defines no limit price);
  - a market order sends every admitted signal, as in the evidence, where every admitted signal was filled.
- **Assumption introduced (ASSUMPTION):** the D+1 opening-auction price is an acceptable live stand-in for the
  unachievable `close[D]`. The baseline evidence does not validate this.
- **Not guaranteed:**
  - any particular fill price;
  - any fill at all;
  - a fill between the stop and the target (LX-05, OPEN).
- **Price selection:** none is introduced. Limit and limit-on-open orders would add a fill condition the strategy
  does not have, so they are rejected. Stop and stop-limit entries would add a price trigger, so they are rejected
  too.

## 7. Time-in-force: AT_THE_OPENING (FROZEN DECISION)

- **Maximum lifetime:** from submission until the end of the D+1 opening auction.
- **Overnight:** the order rests only between its submission after T1 and the D+1 open. It never survives past the
  D+1 open.
- **Multiple sessions:** forbidden.
- **Cancellation:**
  - any unfilled quantity is cancelled after the open (BF-02);
  - locally, an entry order still non-terminal after the D+1 open must be reconciled and is never treated as live.
- **Rejected alternatives:**
  - DAY: it stays live through D+1's continuous trading and can fill at any time after a late submission;
  - GTC: it persists across sessions;
  - IOC / FOK: neither is an opening-auction instruction;
  - CLS / MOC on D: impossible, because the signal exists only after the close of D (T1; BF-08).

## 8. Target session: D+1 opening auction (FROZEN DECISION)

- D+1 is the next XNYS session after D, taken from the existing calendar helpers. It is fixed when the signal is
  recorded and never changes.
- Why D+1:
  - it is the earliest regular-session execution event after T1 that needs neither extended hours nor a limit
    price;
  - it matches the project's existing market-on-open t+1 timing convention (RF-04).

## 9. Signal validity / stale-signal rule (FROZEN DECISION)

- A signal for D is valid **only for the D+1 opening auction**.
- **Submission window:** it opens at `T_ready(D)`. `T_ready` is OIM-01 LX-09, still OPEN, but never before T1. It
  closes at the broker's last acceptance time for the D+1 opening auction. Submission is valid only at times when
  the broker routes an on-open order to D+1.
- **Alpaca reference:**
  - BROKER FACT (BF-03): orders are rejected between 09:28 and 19:00 ET, and queued for the following day after
    19:00 ET;
  - INFERENCE: an Alpaca MOO order for D+1 can be accepted only from 19:00 ET on the evening of D until 09:28 ET on
    D+1;
  - undocumented: routing before a weekend or holiday (LX-12).
- **The signal is invalid once any of these holds:**
  - the acceptance cutoff for D+1 has passed without an acknowledged order;
  - the D+1 open has occurred;
  - the order would be routed to any session other than D+1.
- No minute-level project constant is introduced. The cutoff is the broker's documented acceptance time.

## 10. Late-submission behavior (FROZEN DECISION)

**Local guard.** Before any submission, the execution layer checks two things:
- the current time is before the broker's on-open acceptance cutoff for D+1;
- the broker would route the order to D+1.

If either check fails, **no broker call is made**, and the signal becomes `SIGNAL_EXPIRED`.

| Case | Result |
|---|---|
| Signal correct, submitted inside the window | normal path |
| System starts late, window still open | submit (normal path) |
| System starts late, window closed | `SIGNAL_EXPIRED`, nothing sent |
| Broker/API unavailable until after the window | `SIGNAL_EXPIRED`, nothing sent |
| Submission attempted after D+1 has begun | blocked by the guard → `SIGNAL_EXPIRED`. If a broker receives it anyway and rejects it → `REJECTED`. Terminal either way |
| Submission attempted after D+1 has ended | blocked by the guard → `SIGNAL_EXPIRED`. **This guard matters:** after 19:00 ET a broker may accept the order and route it to a *later* auction (BF-03) |
| `ORDER_SUBMISSION_UNKNOWN` across the cutoff | reconcile first (OIM-01). Found and filled → follow the reconciled state. Found and cancelled/expired → terminal. Not found after the cutoff → `SIGNAL_EXPIRED`. Not found before the cutoff → LX-07 (OPEN) |

**Never:**
- re-target a signal to D+2 or later;
- fall back to a DAY, limit or extended-hours order;
- send a second order for the same `execution_key`.

## 11. Extended hours: FORBIDDEN (FROZEN DECISION)

- The strategy was designed and tested on regular-session daily bars only (RF-06).
- Broker extended-hours trading requires limit orders (BF-09), which would add price selection.
- Allowing it would change where and how the strategy trades, which would be a strategy-definition change.

## 12. Multi-day persistence: FORBIDDEN (FROZEN DECISION)

- **Expiry boundary:** the end of the D+1 opening auction.
- Any remaining quantity is cancelled or expired.
- The `execution_key` then becomes terminal and never re-enters (OIM-01).

## 13. Historical vs live execution

| | Historical convention | Live execution (this policy) |
|---|---|---|
| Entry price | `close[D]` (`SIGNAL_BAR_CLOSE`, unchanged) | the D+1 opening-auction price. It is not guaranteed and is not `close[D]` |
| Timing | the fill occurs at the signal bar | the order is sent after the signal is recorded, and the fill comes at the D+1 open |

- **Expected deviation:** the gap from the D close to the D+1 open. It is recorded per trade (OIM-01 price
  semantics).
- **Relation to next-open-v1:** the live timing resembles the NON_CANONICAL `next-open-v1` experiment. Next-open is
  **not** made canonical, and its result was not used to choose this policy. The choice follows from T1 and from
  the absence of any live price rule.
- **ASSUMPTION:** daily-bar opens approximate the opening-auction price. This is unverified (cf. RF-04, Q6).

## 14. OPEN items

**New prerequisites raised by LX-01:**

| ID | OPEN implementation decision |
|---|---|
| **LX-12** | Broker selection, and verification that market-on-open is enabled for the account (Alpaca needs sales enablement, BF-05). Also: how orders queued after 19:00 ET are routed before a weekend or holiday. **If MOO is unavailable, this policy must be revised by a new version and never substituted silently** |
| **LX-13** | Interaction with share rounding: Alpaca OPG rejects fractional orders (BF-06). Share rounding itself stays OIM-05 |

**Still open from earlier documents:**
- LX-03: sizing reference price and live R;
- LX-04: protection activation;
- LX-05: entry fill at or beyond the stop or target;
- LX-06: partial fills;
- LX-07: broker order ids, timeouts, retries and error classes;
- LX-08: reconciliation and the state store;
- LX-09: readiness delay;
- LX-10: session data completeness;
- LX-11: pending orders vs portfolio limits;
- OIM-02: stop/target orders and gaps;
- OIM-03: data source;
- OIM-04: history window;
- OIM-05: share rounding;
- OIM-06: equity and cash source;
- OIM-07: unhashed dependencies;
- OIM-08: live universe.

## 15. Non-goals

This document does not decide:
- position sizing, live R or share rounding;
- the equity or cash source;
- stop/target orders or protection activation;
- partial fills or fill-deviation handling;
- retries, timeouts, reconciliation or the state store;
- data completeness or the live universe;
- execution optimization.

It changes no strategy, parameter, OIM-01 rule, protocol or research artifact.

## 16. Acceptance criteria

| # | Criterion | Status |
|---|---|---|
| 1 | The canonical strategy is identified from the repository (`generate_breakout_retest_signals`) | met |
| 2 | OIM-01 is read and preserved (not modified; hash bound) | met |
| 3 | Repository order/execution abstractions were inspected (none exist, RF-01) | met |
| 4 | Every Alpaca fact is quoted from official documentation | met |
| 5–11 | Order type, TIF, session, validity, late handling, extended hours and persistence are each decided explicitly | met |
| 12 | `SIGNAL_BAR_CLOSE` is unchanged | met |
| 13–16 | No parameter or research change, no data, no broker code, no unrelated files | met |
| 17 | FROZEN and OPEN items are separated | met |

## 17. Evidence / references

- `docs/specs/breakout-retest-strategy-v1.json` (`81095171…`)
- `docs/specs/breakout-retest-live-execution-boundary-v1.json` (`22732bf7…`)
- `artifacts/day16/research-protocol-v2.md` §8, Q6
- `docs/next-open-entry-experiment-report-2026-11-20.md`
- `paper/`, `tests/test_day27_paper.py`, `tests/test_orb.py`
- <https://docs.alpaca.markets/docs/orders-at-alpaca> (read on 2026-11-24)

## 18. Change history

| Version | Date | Change |
|---|---|---|
| v1 | 2026-11-24 | Initial freeze of LX-01 (resolves LX-02 by reference). Raises LX-12 and LX-13 |
