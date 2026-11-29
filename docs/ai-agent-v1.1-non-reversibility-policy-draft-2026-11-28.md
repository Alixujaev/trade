# AI Agent v1.1 — Non-Reversibility Policy

> **Status: OWNER DECISIONS APPROVED (Q1–Q7, R5, R6 design; 2026-11-28) — TARGET FOR AI AGENT v1.1.**
> The v1.1 contract is **not yet created**. This document is the decision record that contract must implement. It is
> not itself a frozen contract.
> **Audit items:** R4 (non-reversibility criterion), R5 (egress enforcement), R6 (audit logging).
> **AI role:** `POST_SIGNAL_ADVISORY` (CLOSED; unchanged).
> **Not implemented:** no AI agent, egress validator, provider adapter, audit logger or tests exist. None are built
> by this document.

## 0. Contract status

- The frozen **AI Agent v1** contract (`docs/specs/ai-agent-v1-contract.{json,md}`) is **not modified**. It stays as
  frozen historical evidence.
- The decisions here define the target for **AI Agent v1.1**.
- v1 is superseded for future implementation **only after** the v1.1 contract has been created and explicitly
  approved. Until then no implementation may start from either version.
- Also unchanged: the strategy and its frozen specs, backtests, robustness evidence, the Risk Gate, the Execution
  Core, and the IBKR broker verification.

## 1. Basis

| Source | What it gives this policy |
|---|---|
| `docs/alpaca-data-use-verification-2026-11-28.md` F2 | Raw OHLCV, quotes, trades and equivalent underlying data must not be sent to an external AI provider |
| same, F3 | Derived outputs may be sent only when they **cannot be used to reconstruct** the underlying raw market data |
| same, F4–F6 | Personal / non-commercial scope; no redistribution, no external display |
| `docs/ai-agent-v1-open-decisions-2026-11-26.md` §3.2 | The provider may retain transmitted content (30-day retention for Covered Models; up to 2 years for flagged content) |

## 2. Core principle

Do **not** treat `derived = safe` as a rule.

> **derived + bounded + allowlisted + non-reconstructive = eligible for external transmission**

All four conditions must hold for **every field in the external payload, and for the payload as a whole**:

| Condition | Meaning |
|---|---|
| derived | The field is not a raw market-data value or a copy of one |
| bounded | The field has a closed domain: a fixed enum, a boolean, a categorical state, an identifier, a hash, a version, or a date |
| allowlisted | The field is listed by name, type and domain in the v1.1 allowlist. Anything not listed is denied (default-deny) |
| non-reconstructive | The field passes the threat model in §4, alone and together with every other field in the payload |

## 3. Operational criterion

> A payload is **non-reversible** if, **from the external payload alone and within the declared threat model (§4)**,
> no raw market-data value (open, high, low, close, volume, bid, ask, trade price or size), and no price level
> derived one-to-one from them, can be recovered.

This is an **engineering standard, not a mathematical proof**. v1.1 meets it mainly by **not transmitting any
numeric market-derived value** (Q1). The "useful tolerance" problem of numeric fields therefore does not arise in
v1.1.

## 4. Threat model

### 4.1 Assumed attacker

The attacker is anyone who holds the transmitted payload: the provider, its staff, or a party with access to its
retained copies. Assume they:
- see **every payload** sent for this project over time (T10);
- know the symbol and the session date (allowed fields);
- may have public market data for the same symbol and date.

Fields must not let such an attacker recover the project's raw data, or check it precisely.

### 4.2 Leakage paths and v1.1 controls

| # | Path | v1.1 control |
|---|---|---|
| T1 | Single-field reconstruction | All raw and price-level fields FORBIDDEN (§5.2) |
| T2 | Multi-field reconstruction | No numeric market-derived values (Q1); no ratios (Q3) |
| T3 | Correlated feature combinations | Correlated derived feature groups FORBIDDEN (Q4) |
| T4 | Precision leakage | No numeric market-derived values (Q1) |
| T5 | Sequential observation leakage | One session per payload; multi-session series FORBIDDEN (Q2) |
| T6 | Anchor / reference leakage | No prices, returns, ratios or benchmark values (Q1, Q3, Q6) |
| T7 | Timestamp / value correlation | Date-only metadata; time of day FORBIDDEN (Q5) |
| T8 | Free-text leakage | Free-form strings FORBIDDEN; strings only as allowlisted enums, hashes, dates, tickers, versions (§5.2) |
| T9 | Serialization leakage | Explicit projection + canonical serialization; the adapter accepts only the safe projection type (§8) |
| T10 | Provider-side retention | Assume retention. Q2 (one session per payload) and Q1 (no numeric values) limit what accumulates |

## 5. Field classification for v1.1

### 5.1 ALLOWED categories

Only these **categories** are eligible (Q1). Each field still needs a named entry in the v1.1 allowlist:

| Category | Condition |
|---|---|
| Symbol identity | Ticker as listed |
| Date-only metadata | `YYYY-MM-DD`; no time of day (Q5) |
| Fixed enums | Closed value set defined in the v1.1 contract (e.g. setup type, target source) |
| Booleans | e.g. `breakout_confirmed`, `retest_held` |
| Bounded categorical states | Closed set of labels from fixed private thresholds that are not transmitted. Still subject to Q4: a set of categorical states must not form a correlated feature group |
| Identifiers | Non-market identifiers (e.g. execution key, signal id) |
| Hashes | SHA-256 of frozen specs, contracts or the payload |
| Versions | Contract, schema and policy version constants |

### 5.2 FORBIDDEN in v1.1

| Field or pattern | Decision |
|---|---|
| `open`, `high`, `low`, `close`, `volume`; any price, incl. `signal_price`; `bid`, `ask`; fill, stop, target prices; zone bottom / top | Alpaca F2; §5 |
| Raw candle arrays of any length (incl. `daily_bars`) | Alpaca F2; Q2 |
| Trade-level observations | Alpaca F2 |
| Exact monetary values | §5 |
| **Any numeric market-derived value**, incl. bounded integer scores and event counts | **Q1** |
| Multi-session sequential market observations | **Q2** |
| Ratios and percentage-derived market values: R:R, return %, volume ratios, EMA separation %, risk %, band width % and similar | **Q3** |
| Correlated derived feature groups | **Q4** |
| Time-of-day timestamps | **Q5** |
| Historical aggregate market statistics: rolling return, volatility, average volume, historical win rate and similar | **Q6** |
| Sharia / Akinda-derived data (incl. `sharia_decision`) | **Q7** |
| Free-form strings, and any string with an embedded market-derived number | §5 |

**Strings rule:** every string must be an allowlisted enum value, a hash, a date, a ticker, an identifier or a
version. Any other string is denied. This includes numbers embedded in text (`"close 142.37"`, `"2.1x volume"`),
numbers spelled out in words, and enum labels built at runtime.

### 5.3 NEEDS REVIEW

In v1.1 nothing stays in a "pending" state. Every field that was NEEDS REVIEW in the draft is now FORBIDDEN by
Q1–Q7. **Any future numeric field, ratio, aggregate, time-of-day value or Sharia/Akinda field requires a new
explicit owner review and a new contract version.**

## 6. Owner decisions (approved 2026-11-28)

| # | Question | Approved decision |
|---|---|---|
| Q1 | Numeric precision | No numeric market-derived values are externally transmitted in v1.1. Allowed candidates are limited to booleans, enums, bounded categorical states, identifiers, hashes, versions and date-only metadata. Any future numeric field requires a new explicit review. |
| Q2 | Sequential observations | Maximum: one session per external AI payload. Multi-session sequential market observations are forbidden in v1.1. |
| Q3 | Ratios | No ratios or percentage-derived market values in v1.1. This includes R:R, return %, volume ratios, EMA separation percentages, risk percentages and similar fields. |
| Q4 | Correlated derived feature groups | Correlated derived feature groups are forbidden in v1.1. A derived field must not be approved merely because it is individually non-raw if combinations can increase reconstruction risk. |
| Q5 | Timestamp precision | Date-only metadata is allowed. Time-of-day timestamps are forbidden in v1.1. |
| Q6 | Historical aggregates | Historical aggregate market statistics are not transmitted in v1.1. Examples: rolling return, volatility, average volume, historical win rate and similar aggregates. |
| Q7 | Sharia / Akinda fields | Sharia/Akinda-derived data is NOT transmitted to the external AI provider in v1.1. This remains blocked pending separate verification of Akinda licensing/data-use permission. No Akinda permission is inferred or assumed. |

("Akind" in the owner's decision text refers to the provider recorded in the repository as Akinda,
`docs/shariah/AKINDA_PROVIDER_DECISION.md`.)

## 7. Mapping to the v1 `AgentInputBundle` (orientation only; v1 contract not changed)

| v1 field (`ai-agent-v1-contract.md` §4) | v1.1 treatment |
|---|---|
| `daily_bars` | FORBIDDEN (F2, Q2) |
| `execution_record` | Never passed to the adapter (§8). Only allowlisted identifiers, enums, booleans and dates may be **projected** from it; all prices FORBIDDEN |
| `setup_facts.reason` | ALLOWED only as an enum |
| `setup_facts.score` | FORBIDDEN (Q1) |
| `setup_facts.score_reasons` | FORBIDDEN as free text; possible only as enum labels with no numeric content, subject to Q4 |
| `setup_facts.entry_ts` | Date only (Q5) |
| `sharia_decision` | FORBIDDEN (Q7) |
| `evidence_context` | Hashes, versions and status enums ALLOWED; numeric evidence statistics FORBIDDEN (Q6) |
| `bundle_meta.assembled_at` | Date only in the external payload (Q5); the full timestamp stays in private audit metadata (§9) |

The v1.1 contract must replace AI-OPEN-03 (the 60-bar window), which is superseded by these decisions.

## 8. R5 — Egress enforcement architecture (approved design; not implemented)

```text
ExecutionRecord
      ↓
Explicit AI Projection
      ↓
Allowlist Validator
      ↓
Non-Reversibility Validator
      ↓
Canonical Serialization
      ↓
External AI Adapter
```

| Stage | Responsibility |
|---|---|
| Explicit AI Projection | Builds a dedicated safe-projection type, field by field, from private inputs. No pass-through of nested objects, no generic copying |
| Allowlist Validator | Every key, type and value domain must match the v1.1 allowlist; unknown keys are rejected (default-deny) |
| Non-Reversibility Validator | Applies §5.2: no numeric market-derived values, no time of day, no free text, no embedded numbers, at most one session, no forbidden groups |
| Canonical Serialization | Deterministic bytes; the payload hash is computed over these bytes |
| External AI Adapter | Sends only the validated canonical safe payload |

**Architectural rule:** the external AI adapter **MUST NOT** accept as its input contract:
- a raw `ExecutionRecord`;
- raw market-data objects;
- generic unrestricted dictionaries.

The provider-facing boundary receives **only the explicitly approved safe projection**. Any validation failure fails
closed: nothing is sent, and the rejection is audited (§9).

## 9. R6 — Audit logging (approved design; not implemented)

Ordinary logs do **not** store the raw external payload, the raw `ExecutionRecord`, or raw market data.

**Minimum audit metadata per attempt:**
- contract version;
- schema version;
- payload hash;
- validation result;
- validation policy version;
- timestamp;
- provider identifier;
- request identifier;
- rejection reason, when applicable.

**Retention classes:**

| # | Data | Rule |
|---|---|---|
| 1 | Raw / private market data | **FORBIDDEN** in external and audit logs |
| 2 | Raw `ExecutionRecord` | **FORBIDDEN** in audit logs |
| 3 | Canonical safe payload that has already passed validation | **Potentially retainable** in private audit storage, subject to later implementation and security review |

This replaces the v1 requirement to log "the bundle bytes" (`ai-agent-v1-contract.md` §9) for v1.1. The v1 text is
not edited.

## 10. Still required before implementation

1. Create the **AI Agent v1.1 contract** from these decisions (named allowlist with fields and domains, safe
   projection type, validator rules, audit schema) and get it explicitly approved.
2. Only then: implementation and tests.
3. Akinda permission (Q7) stays a separate verification. It does not block v1.1, because v1.1 does not transmit
   Sharia data.
