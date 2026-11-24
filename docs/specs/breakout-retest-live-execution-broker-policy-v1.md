# Breakout-Retest Live Execution Broker Policy v1 (LX-12, Interactive Brokers)

> **Canonical contract:** `docs/specs/breakout-retest-live-execution-broker-policy-v1.json`. If this file ever
> disagrees with it, the JSON wins.

## 1. Status

| | |
|---|---|
| LX-12 decision | **INCONCLUSIVE** |
| Broker capability | **BROKER_CAPABILITY_CONFIRMED**: MKT + OPG market-on-open for US stocks |
| Account capability | **ACCOUNT_CAPABILITY_UNVERIFIED** |
| LX-01 revision required | **No**. No IBKR incompatibility was found, and LX-01 is unchanged |
| Live readiness | **NOT_LIVE_READY** |
| OOS / forward | **PAUSED** |

What "INCONCLUSIVE" means here:
- The opening-auction market order exists at IBKR and maps onto LX-01 exactly.
- Official IBKR documentation does **not** establish four behaviors that LX-01's local guard depends on:
  - the MOO cutoff for NYSE-listed stocks;
  - what happens to an order received after the cutoff;
  - weekend and holiday routing;
  - the reported status of an unfilled quantity.
- These stay **UNKNOWN** until they are verified.

Labels used:
- **FROZEN DECISION**, **BROKER FACT** (official IBKR documentation, read on 2026-11-24), **REPOSITORY FACT**,
  **ACCOUNT FACT** (none available), **INFERENCE**, **UNKNOWN**, **OPEN IMPLEMENTATION DECISION**.

## 2. Canonical broker (FROZEN DECISION)

**Interactive Brokers (IBKR).** This was the owner's decision on 2026-11-24. Broker selection is not reopened here.

## 3. Scope

This document checks whether the frozen LX-01 policy can be implemented with IBKR and records the exact order
mechanism.

It does not change the strategy, OIM-01, LX-01, sizing, stops, retries or reconciliation. It adds no code, logs
into no account and reads no market data.

Bound documents (hashes unchanged):
- strategy spec `81095171…`;
- OIM-01 `22732bf7…`;
- LX-01 `e0a92ff0…` (`9ce22d6`).

## 4. Repository facts

| ID | Fact | Reference |
|---|---|---|
| RF-01 | No IBKR integration exists: no SDK in `requirements.txt` or `.venv`, and no order or broker abstraction | `requirements.txt`, `paper/__init__.py:3` |
| RF-02 | `ibkr` is not a registered provider. A test asserts that `get_provider("ibkr")` raises `ValueError`. The only other mention is a docstring | `data/factory.py:16-21`, `tests/test_factory.py:31-33`, `data/provider.py:14` |
| RF-03 | Alpaca is used for market data only | `paper/config.py:27`, `paper/data.py:52-55` |
| RF-04 | There are no IBKR credential keys in `.env.example` or `.env`. The keys were counted; no values were read | `.env.example` |
| RF-05 | LX-01: MARKET, the D+1 opening auction only, no extended hours, no persistence, no fallback, a local guard. LX-13 is recorded. OIM-05 is OPEN | LX-01 JSON |
| RF-06 | The evidence universe mixes Nasdaq-listed and NYSE-listed tickers (for example AAPL and MSFT alongside JNJ, JPM, KO and XOM) | strategy spec, `universe` |

## 5. Official IBKR facts (BROKER FACT)

| ID | Fact (quoted) | Source |
|---|---|---|
| IB-01 | "A Market-on-Open (MOO) order combines a market order with the OPG time in force to create an order that is automatically submitted at the market's open and fills at the market price." Products include stocks and ETFs | S1 |
| IB-02 | "Select MKT from the Order Type dropdown menu and then choose OPG from the time-in-force menu. This restricts your order to the market opening only." | S1 |
| IB-03 | "select OPG to have the order submitted at the next day's open." / "The order will be held in the system and submitted when the market opens the next day." | S1 |
| IB-04 | "Nasdaq MOO (and LOO) orders must be submitted prior to 09:28 ET." | S1 |
| IB-05 | "Smart routed Market on Open orders are designed to be routed to, and execute on the Primary Listing Exchange of the product. … Orders designed to execute during Regular Trading hours only, will not become active until on or after the official market center opening print is received from the primary listing exchange." | S1 |
| IB-06 | The MOO tile lists "Routing: Directed, Lite", while the note in IB-05 refers to smart-routed MOO orders. The page is inconsistent | S1 |
| IB-07 | "IB may simulate market orders on exchanges." | S1 |
| IB-08 | API: MOO is `OrderType = "MKT"` with `Tif = "OPG"` (legacy TWS API docs, marked deprecated). The current API docs use `tif = "OPG"` for Limit-on-Open | S2, S3 |
| IB-09 | Auction order (MTL + AUC): "If your order is not filled on the open, the order is re-submitted as a limit order …" | S1 |
| IB-10 | Outside RTH is a per-order attribute (or a preset): "continue to work after normal trading hours have ended" | S1 |
| IB-11 | IBKR Overnight is a separate directed destination that trades 8pm–3:50am ET | S1 |
| IB-12 | The default TIF is day. Any unexecuted part "will be cancelled by the system" at the close | S4 |
| IB-13 | "Fractional trading is supported via FIX/CTCI but not via API at this time." | S5 |
| IB-14 | "We currently do not offer fractional share trading in a simulated trading account" | S5 |
| IB-15 | The fractional order-type list begins "Limit, Limit if Touched…" and is truncated on the page. Fractional routing is Smart. Eligible clients enable fractions in Client Portal | S1, S5 |
| IB-16 | "Option functionality for MOO orders may not be available in the PaperTrader." This concerns options only; nothing is stated for stock MOO | S1 |

**UNKNOWN (not established by the official sources read):**

| ID | Unknown | Why it matters |
|---|---|---|
| UK-01 | The MOO cutoff at IBKR for **NYSE-listed** stocks (only Nasdaq's 09:28 ET is stated) | the LX-01 guard needs the cutoff |
| UK-02 | What IBKR does with an OPG order received **after** the cutoff: reject it, or hold it for the next open? | IB-03's wording makes routing to D+2 possible |
| UK-03 | Weekend/holiday handling: does "next day's open" mean the next exchange session? | LX-01 targets the next XNYS session |
| UK-04 | The reported terminal status of an unfilled MOO quantity | OIM-01 terminal states |
| UK-05 | Stock MOO in the paper account | the verification path |
| UK-06 | Account permissions required for MOO on US stocks | account capability |
| UK-07 | Fractional eligibility of MOO outside the API | context only, because the API path is blocked anyway |

## 6. Account capability status

**ACCOUNT_CAPABILITY_UNVERIFIED.** This repository has no IBKR account access, credentials, SDK or gateway. Nothing
was logged into and no secret was read. **This document does not claim that the owner's account can place MOO
orders.**

## 7. IBKR order mechanism (FROZEN DECISION)

| LX-01 field | IBKR mapping |
|---|---|
| Side | `BUY` |
| Order type | `MKT` |
| Time-in-force | `OPG` |
| Extended hours | `outsideRth = false` |
| Quantity | whole shares (§10) |
| Routing | **OPEN (LX-12.5):** SMART (designed to route to the primary listing exchange, IB-05) vs directed to the primary exchange (IB-06) |

**Forbidden mechanisms:**
- **MTL + AUC** (Auction order): it converts to a limit order after the open (IB-09), which is a fallback that
  LX-01 forbids.
- **LMT + OPG** (Limit-on-Open): price selection.
- **DAY or GTC entry.**
- **`outsideRth = true`.**
- **The IBKR Overnight destination.**

## 8. LX-01 compatibility matrix

| LX-01 requirement | IBKR capability | Status |
|---|---|---|
| MARKET | `MKT` (IB-01, IB-08) | **PASS** |
| Opening auction | MKT + OPG "restricts your order to the market opening only". A smart-routed MOO targets the primary exchange's official opening (IB-02, IB-05) | **PASS** |
| D+1 target | "submitted at the next day's open" (IB-03). That is consistent for weekdays; weekends and holidays are undocumented (UK-03) | **UNKNOWN** |
| Regular session only | RTH-only orders do not become active before the official opening print, and `outsideRth` is controllable (IB-05, IB-10) | **PASS** |
| Extended hours forbidden | `outsideRth = false`, and the Overnight destination is not used (IB-10, IB-11) | **PASS** |
| Auction-only lifetime | OPG restricts the order to the opening (IB-02). The reported status of an unfilled quantity is undocumented (UK-04) | **PASS** (lifetime) / **UNKNOWN** (status reporting) |
| No D+2 persistence | INFERENCE from IB-03: an order accepted after the cutoff may be held for the next open. IBKR's post-cutoff handling and the NYSE cutoff are undocumented (UK-01, UK-02). Prevention therefore rests on the LX-01 local guard, whose cutoff cannot yet be set for NYSE-listed stocks | **UNKNOWN** |
| No fallback order | MKT + OPG has no documented conversion, and the converting MTL + AUC order is forbidden | **PASS** |
| Fractional shares | Not available via the API (IB-13) or in paper accounts (IB-14). LX-01 does not require fractions, so there is no LX-01 conflict, but whole shares are forced | **BLOCKED** (fractional) / no LX-01 conflict |

## 9. Weekend / holiday behavior: UNKNOWN

- IBKR's text says only "the next day's open" (IB-03).
- It does not establish where an OPG order submitted on a Friday evening (D = Friday, D+1 = Monday), or before a
  market holiday, is routed.
- **Unchanged requirement:** D+1 is the next XNYS session from the exchange calendar (OIM-01, LX-01). Calendar-day
  arithmetic is never used.
- Until UK-03 is resolved, the LX-01 guard **cannot confirm D+1 routing** when D falls before a weekend or holiday.

## 10. Fractional-share implications (FROZEN DECISION)

- **Decision:** an IBKR API implementation of LX-01 must use **whole-share quantities**. The basis is IB-13 and
  IB-14.
- **Not decided:** the rounding rule, any change to sizing, and the minimum size. No rounding is implemented, and no
  quantity is ever rounded silently.
- **Constrains:** OIM-05 (share rounding) and LX-03 (sizing reference).

## 11. LX-13 dependency

**LX-13 (whole-share requirement / share rounding): OPEN IMPLEMENTATION DECISION.**
- LX-01 recorded Alpaca's OPG-only fractional restriction.
- For IBKR a stronger fact applies: there is no fractional trading via the API at all.
- The rounding rule stays OPEN, together with OIM-05.

## 12. Explicit OPEN items

| ID | Status | Item |
|---|---|---|
| LX-12.1 | UNKNOWN → verify | IBKR MOO cutoff for NYSE-listed stocks |
| LX-12.2 | UNKNOWN → verify | IBKR handling of an OPG order received after the cutoff |
| LX-12.3 | UNKNOWN → verify | Weekend/holiday routing of OPG orders |
| LX-12.4 | UNKNOWN → verify | Reported terminal status of an unfilled MOO quantity |
| LX-12.5 | OPEN IMPLEMENTATION DECISION | Routing: SMART vs directed to the primary listing exchange |
| LX-12.6 | UNKNOWN → verify | Stock MOO in the paper account |
| LX-12.7 | ACCOUNT_CAPABILITY_UNVERIFIED | Account permissions and MOO availability on the owner's account |
| LX-13 | OPEN IMPLEMENTATION DECISION | Whole-share requirement / share rounding |
| LX-14 | OPEN IMPLEMENTATION DECISION | IBKR interface (TWS API / IB Gateway / Client Portal API). Fractional and order-status behavior depend on it |

Still open from earlier documents: LX-03 to LX-11 and OIM-02 to OIM-08.

## 13. Non-goals

This document does not cover:
- broker comparison or selection;
- execution code;
- account login or permission changes;
- the rounding rule or sizing;
- stop/target orders;
- retries, timeouts or reconciliation.

It changes no strategy, OIM-01, LX-01, protocol or research artifact.

## 14. Acceptance criteria

| # | Criterion | Status |
|---|---|---|
| 1–2 | IBKR is canonical, and selection is not reopened | met |
| 3 | Repository broker state inspected (RF-01 to RF-04) | met |
| 4 | Facts are quoted from official IBKR documentation only | met |
| 5 | Opening-auction market order capability | verified (IB-01, IB-02) |
| 6 | Order type and attributes documented (`MKT`, `OPG`, `outsideRth=false`) | met |
| 7–8 | D+1 and weekend/holiday behavior | documented, with weekend/holiday **UNKNOWN** |
| 9 | Extended hours | met (forbidden, with the controlling attribute named) |
| 10 | Lifetime and cancellation | met, with terminal-status reporting **UNKNOWN** |
| 11–12 | Fractional shares and LX-13 | met |
| 13 | No account-level claim | met |
| 14–19 | LX-01 not modified; no code, data or tests of strategy; no unrelated files; hashes unchanged | met |
| 21–22 | OOS PAUSED; NOT_LIVE_READY | met |

## 15. Evidence / official references

- **S1:** <https://www.interactivebrokers.com/en/trading/orders/moo.php>, IBKR "Order Types and Algos" (sections MOO,
  LOO, Auction, Outside RTH, Overnight, Fractional Shares).
- **S2:** <https://interactivebrokers.github.io/tws-api/basic_orders.html>, TWS API Basic Orders (marked deprecated).
- **S3:** <https://www.interactivebrokers.com/docs/general/order-types/basic-orders/limit-orders/limit-on-open>,
  current API docs.
- **S4:** <https://www.ibkrguides.com/traderworkstation/time-in-force-columns.htm>, TWS guide.
- **S5:** <https://www.interactivebrokers.com/support/faq/articles/83261303>, IBKR fractional shares FAQ.

All were read on 2026-11-24. S1 and S3–S5 were retrieved by a plain HTTP GET and parsed offline; S2 was fetched
directly.

## 16. Change history

| Version | Date | Change |
|---|---|---|
| v1 | 2026-11-24 | IBKR compatibility check for LX-01. Mechanism frozen as MKT + OPG with `outsideRth=false`. Whole shares required for the API path. LX-12.1–LX-12.7 and LX-14 raised. Decision **INCONCLUSIVE** |
