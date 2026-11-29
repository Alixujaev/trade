# AI Agent v1.1 — External Data Contract

> **Contract id:** `ai-agent-v1.1-external-data`. **Payload schema:** `ai-agent-external-payload/1`.
> **Validation policy:** `ai-agent-egress-policy/1`.
> **Status:** `OWNER APPROVED — IMPLEMENTED` (owner approval granted 2026-11-28). **Implementation:** R5 / R6 in
> `ai_agent/egress.py`, `ai_agent/audit.py`, `ai_agent/adapter.py`; tests `tests/test_ai_agent_v11_egress.py`. This
> document is authoritative for the implemented boundary; the implementation pins its LF SHA-256
> (`ai_agent.egress.CONTRACT_SHA256_LF`).
> **Live readiness:** `NOT_LIVE_READY`. **OOS / forward:** `PAUSED`. **AI role:** `POST_SIGNAL_ADVISORY` (CLOSED).

## 1. Authority

| Item | Statement |
|---|---|
| What this is | The **AI Agent v1.1 external data contract**. It is the authoritative specification of the payload that may leave the private system for an external AI provider |
| Approved basis | Owner decisions **Q1–Q7, dated 2026-11-28**, and the approved R5 (egress) and R6 (audit) designs, recorded in `docs/ai-agent-v1.1-non-reversibility-policy-draft-2026-11-28.md` §6, §8, §9 |
| Provider data-use basis | `docs/alpaca-data-use-verification-2026-11-28.md` F1–F6 (raw data stays private; only non-reconstructive derived outputs may be sent) |
| Frozen v1 contract | `docs/specs/ai-agent-v1-contract.json` / `.md` (`ai-agent-v1`, `FROZEN_DESIGN`) is **not modified**. It stays frozen historical evidence. For future implementation it is superseded only in the areas this contract covers: the provider input (v1 §4 `AgentInputBundle` as sent to the provider) and the audit content (v1 §9 "bundle bytes"), and only once this contract is approved |
| Scope | The external payload, its construction, validation, serialization, rejection, and audit metadata. The agent's output schema, decision authority and failure behaviour are **not** redefined here (see §16, O-1) |
| Precedence | If this contract conflicts with the policy document, the stricter rule applies until the owner resolves the conflict |

Repository terms used below:
- **Session D:** the XNYS session of the signal. `ExecutionRecord.session` (ISO date string, `execution/record.py`).
- **`execution_key`:** `(contract_id, spec_id, signal_id)` (`execution/identity.py`).
- **`signal_id`:** `signals/payload.py::compute_signal_id(symbol, setup_type="breakout_retest",
  entry_ts=D.isoformat(), mode="SWING")`. The first 16 hex characters of SHA-256; no price component.

## 2. Core eligibility rule

> **derived + bounded + allowlisted + non-reconstructive = eligible to send**

All four conditions must hold for each field **and** for the payload as a whole. Derived data is **not** safe by
default.

Engineering interpretation:

> **Non-reversible from the external payload alone, within the declared threat model (§3).**

This is an engineering standard, **not** a mathematical proof that reconstruction is impossible. v1.1 meets it
mainly by structure: the payload carries **no numeric market-derived value** (Q1), and every string has a closed
domain.

### 2.1 Approved decisions (2026-11-28) and their enforcement here

| # | Approved decision | Enforced by |
|---|---|---|
| Q1 | No numeric market-derived values are externally transmitted in v1.1. Allowed candidates are limited to booleans, enums, bounded categorical states, identifiers, hashes, versions and date-only metadata. Any future numeric field requires a new explicit review. | §5 (string-only allowlist), §7, §8, §12 `E_NUMERIC_VALUE` / `E_NUMERIC_STRING`, §17 |
| Q2 | Maximum: one session per external AI payload. Multi-session sequential market observations are forbidden in v1.1. | §9, §7, §12 `E_UNEXPECTED_ARRAY` |
| Q3 | No ratios or percentage-derived market values in v1.1 (R:R, return %, volume ratios, EMA separation percentages, risk percentages and similar). | §7, §8, §12 |
| Q4 | Correlated derived feature groups are forbidden in v1.1. A derived field must not be approved merely because it is individually non-raw if combinations can increase reconstruction risk. | §13 (set level), §12 `E_CORRELATED_COMBINATION`, §17 |
| Q5 | Date-only metadata is allowed. Time-of-day timestamps are forbidden in v1.1. | §10, §12 `E_TIMESTAMP` / `E_INVALID_DATE` |
| Q6 | Historical aggregate market statistics (rolling return, volatility, average volume, historical win rate and similar) are not transmitted in v1.1. | §7, §9 |
| Q7 | Sharia/Akinda-derived data is NOT transmitted to the external AI provider in v1.1; blocked pending separate verification of Akinda licensing/data-use permission; no permission is inferred or assumed. | §11, §7, §12 `E_FORBIDDEN_SHARIA_FIELD` |

## 3. Threat model

**Attacker:** whoever holds a transmitted payload. That is the provider, its staff, or anyone with access to its
retained copies. Assume the attacker:
- **retains every payload** sent for this project, indefinitely;
- **has public market data**, so it knows the symbol's prices for any date.

Payload fields must therefore not let the attacker recover the project's raw data or check it precisely. They must
also not reveal price levels the project derived (zones, stops, targets).

| # | Leakage path | Control in this contract |
|---|---|---|
| T1 | Single-field reconstruction | No raw values or price levels (§6, §7); no numbers at all in the payload (§8) |
| T2 | Multi-field reconstruction | No numbers, so no arithmetic between fields; fixed field set (§5) |
| T3 | Correlated features | Set-level rule (§13); no derived feature groups (Q4) |
| T4 | Precision leakage | No numeric fields; no digits in enum or free-standing strings (§8, §12 R-NS) |
| T5 | Sequential observation leakage | Exactly one session per payload; no history, windows or aggregates (§9) |
| T6 | Anchor / reference leakage | No prices, returns, ratios, benchmarks; no anchor values (§7) |
| T7 | Timestamp correlation | Date-only `session`; no time-of-day anywhere in the payload (§10) |
| T8 | Free-text leakage | No free-form strings; `TradeSetup.reason` and `score_reasons` excluded (§7) |
| T9 | Serialization leakage | Explicit projection type; exact key set; canonical serializer only after validation (§11, §14) |
| T10 | Provider-side retention | Assume retention. Payloads may accumulate into a per-symbol event series of dates and enums; none of them contain market values (§13 S-3) |

## 4. Safe projection

The external payload is **`ExternalAdvisoryPayload`**: a dedicated, explicitly constructed type. "Explicitly
constructed" means:
- The projection reads named source attributes **one by one** and writes each allowlisted field (§5).
- It never copies, spreads, filters, or serializes a source object (e.g. `ExecutionRecord.to_dict()`,
  `dataclasses.asdict(setup)`, `vars(x)`, `{**d}`, `json.dumps(record)`, `JSON.stringify(executionRecord)` or any
  equivalent).
- A field it cannot fill from its named source is a missing field. The projection fails (§12 `E_SOURCE_INVALID` /
  `E_MISSING_FIELD`); it does not substitute defaults.

**Sources (read-only):**
- `ExecutionRecord`: `symbol`, `session`, `execution_key`, `state`;
- the `TradeSetup` behind the signal: `target_source`;
- the frozen strategy spec: `spec_identity.spec_id`, `status.strategy_status`;
- the LF SHA-256 pin of the strategy spec already recorded in `ai-agent-v1-contract.json` `binds_to.strategy_spec`.

**The provider adapter's input contract is `ExternalAdvisoryPayload` in validated, canonically serialized form
(§14) and nothing else.** The adapter MUST NOT accept:
- a raw `ExecutionRecord` or its dict;
- a `TradeSetup`, bars, quotes, trades, or any other market-data object;
- unrestricted dictionaries / maps;
- arbitrary JSON or bytes that did not come from the canonical serializer after a `PASSED` validation.

## 5. Field allowlist (complete and exhaustive)

The payload is a single flat JSON object with **exactly** these 12 keys. All are required. There are no optional
fields and no nulls.

| Field | Type | Required | Allowed values | Meaning | Risk | Validation |
|---|---|---|---|---|---|---|
| `contract_id` | string, constant | yes | `"ai-agent-v1.1-external-data"` | Contract the payload conforms to | none | exact equality; else `E_VERSION_MISMATCH` |
| `schema_version` | string, constant | yes | `"ai-agent-external-payload/1"` | Payload schema | none | exact equality; else `E_VERSION_MISMATCH` |
| `symbol` | string, enum | yes | the 25 tickers of `config.day_universe.FROZEN_DAY_UNIVERSE` (§6.1) | Instrument identity | low: identity only | membership; else `E_INVALID_ENUM` |
| `session` | string, date | yes | `YYYY-MM-DD` (§10) | Session D of the signal | low: calendar date; T7 controlled | regex + real calendar date + equals `ExecutionRecord.session`; else `E_INVALID_DATE` / `E_TIMESTAMP` |
| `execution_contract_id` | string, constant | yes | `"breakout-retest-live-execution-boundary-v1"` | `execution_key.contract_id` | none | exact equality |
| `strategy_spec_id` | string, constant | yes | `"breakout-retest-strategy-v1"` | `execution_key.spec_id` | none | exact equality |
| `signal_id` | string, identifier | yes | regex `^[0-9a-f]{16}$` | `execution_key.signal_id` | low: SHA-256 prefix of (symbol, setup type, D, mode); no price input | regex **and** equals `compute_signal_id(symbol, "breakout_retest", session, "SWING")`; else `E_FORBIDDEN_STRING` |
| `strategy_spec_sha256` | string, hash | yes | `"81095171fdffdd488cc4c32f50a9efb766edf22fded3a6758dde5158654f3774"` | LF SHA-256 pin of the frozen strategy spec | none | exact equality with the pin |
| `setup_type` | string, enum | yes | `"breakout_retest"` | Setup kind (`execution/identity.py` `SETUP_TYPE`) | none | membership |
| `target_source` | string, enum | yes | `"resistance"`, `"fallback"` | Which rule chose the target (`strategy/breakout_retest.py`; `TradeSetup.target_source`) | low: see §13 S-2 | membership; `None` source → `E_SOURCE_INVALID` |
| `execution_state` | string, enum | yes | the 12 `ExecState` values (§6.2) | Current lifecycle state of the execution record (current value only, no history) | low: lifecycle status, no values | membership |
| `strategy_status` | string, enum | yes | `"CONDITIONALLY_ACCEPTED_FOR_CONTINUED_VALIDATION"` | `status.strategy_status` of the frozen spec | none | membership |

The key-set check in §12 and the set-level rule in §13 use exactly these 12 names.

**Booleans:** v1.1 allows **no boolean fields**. No repository-sourced boolean meets the policy. Every
`TradeSetup` is by definition a confirmed breakout-retest, so confirmation flags carry no information. No boolean
is invented here.

## 6. Exact value sets

### 6.1 `symbol` value set

`AAPL, ADBE, AMAT, AMD, AMZN, AVGO, COST, CRM, CSCO, GOOGL, INTC, JNJ, JPM, KO, META, MSFT, MU, NFLX, NVDA, ORCL,
PEP, QCOM, TSLA, WMT, XOM`

Source: `config.day_universe.FROZEN_DAY_UNIVERSE`. Its hash is pinned in the strategy spec `universe.hash`
(`10689b63…`). Other universes are unsupported by the evidence (spec `universe.other_universes`), so they are not
allowed here.

### 6.2 `execution_state` value set

`SIGNAL_DETECTED, SIGNAL_NOT_ADMITTED, SIGNAL_EXPIRED, ORDER_SUBMISSION_PENDING, ORDER_SUBMITTED,
ORDER_SUBMISSION_UNKNOWN, ORDER_ACKNOWLEDGED, PARTIALLY_FILLED, FILLED, REJECTED, CANCELLED, EXPIRED`

Source: `execution/states.py::ExecState`, which mirrors the frozen execution boundary `state_model`. A drift
between them is a `E_VERSION_MISMATCH`.

## 7. Forbidden content

Never in the payload, under any key, nested or embedded in a string:

| Category | Specific items (source) | Basis |
|---|---|---|
| Raw market data | open, high, low, close, volume, bid, ask, trade-level observations, candle arrays / `daily_bars` | Alpaca F2 |
| Price levels | `signal_price`, `stop_price`, `target_price`, entry price (`TradeSetup.entry_price`), fill price (`Fill.price`), zone top / bottom (`Zone.top/bottom`) | F2, T1 |
| Monetary values | P&L, notional, position value, risk in currency | T1 |
| Scores and counts | `setup_facts.score` (`TradeSetup.score`, 0–100), any bounded market-derived integer score, bounded event counts | **Q1** |
| Quantities | `intended_quantity`, fill quantities, `filled_quantity` | Q1 (account-sized numeric) |
| Ratios / percentages | R:R, return %, volume ratio, EMA separation %, risk %, band width %, any percentage | **Q3** |
| Multi-session data | previous-session values, rolling windows, sequential feature bundles, `history` | **Q2** |
| Historical aggregates | returns, volatility, average volume, historical win rate, expectancy, any rolling or evidence statistic (`validation_evidence` numbers) | **Q6** |
| Correlated feature groups | any group of derived market features | **Q4** |
| Timestamps | `detected_at`, `history[].at`, `Fill.at`, `entry_ts` with time, `assembled_at`, any time-of-day, seconds, ms, offsets | **Q5** |
| Sharia / Akinda | `sharia_decision`, screening status (COMPLIANT / NON_COMPLIANT / UNVERIFIED / UNKNOWN), methodology, `source_ref`, validity dates, halal/haram labels, Sharia scores, any Akinda output, licensing metadata | **Q7** |
| Free text | `TradeSetup.reason` (format `BREAKOUT_RETEST@{bottom:.2f}-{top:.2f}`, embeds zone prices), `score_reasons` (embed values such as `"({ratio:.2f}x)"`, `"R:R = {rr:.2f}"`), `history[].note`, `terminal_reason`, any description / analysis / notes string | T8 |
| Broker / account | `broker_ref`, account state, equity, cash, positions, orders, credentials | v1 forbidden inputs; T9 |
| Other excluded identity | `target_session` (a second session date; Q2), `direction` (constant), `signal mode` (inside `signal_id`) | minimality |

## 8. Numeric rule

The v1.1 external payload contains **no JSON numbers at all**: no integers, decimals, percentages, ratios, bounded
scores, or counts. There are no exceptions. Any JSON number anywhere → `E_NUMERIC_VALUE`.

Digits may appear **only** in:
- the `session` date;
- the `signal_id` and `strategy_spec_sha256` hex values;
- the exact constants `contract_id`, `schema_version`, `execution_contract_id`, `strategy_spec_id` (version suffixes).

Each of these is validated by exact equality or a field-specific pattern. Any other string containing a digit →
`E_NUMERIC_STRING` (§12 R-NS).

## 9. Session boundary (Q2)

- One payload describes **exactly one session D** (`session`), of one `execution_key`.
- No previous-session values, no D+1 values (`target_session` excluded), no rolling windows, no multi-session
  statistics, no historical aggregates, no sequential feature bundles.
- `execution_state` is the **current** state only. The state `history` is excluded.

## 10. Date boundary (Q5)

- Canonical date form: `YYYY-MM-DD`, regex `^\d{4}-\d{2}-\d{2}$`, and it must parse as a real calendar date.
- Forbidden: time of day, `T`, `:`, seconds, milliseconds, `Z`, timezone offsets, epoch values, and any
  high-precision timestamp. Any date-like string with a time component → `E_TIMESTAMP`.
- `entry_ts` and `assembled_at` (v1 fields) are **not transmitted**. Session D already carries the date, and the
  assembly time is private audit metadata (§15).

## 11. Sharia / Akinda boundary (Q7)

**No Sharia or Akinda information is part of v1.1.** That means:
- no `sharia_decision`;
- no screening result;
- no halal/haram classification;
- no Sharia score;
- no Akinda output;
- no licensing metadata.

This contract does not infer or assume any Akinda permission. That question stays unresolved and **outside** this
contract. A known Sharia field name anywhere in the payload → `E_FORBIDDEN_SHARIA_FIELD`.

Not transmitting Sharia data does **not** change the Sharia Gate. It still applies inside the private system,
unchanged.

## 12. R5 validation pipeline

```text
Source Record
    ↓
Explicit Safe Projection
    ↓
Allowlist Validator
    ↓
Non-Reversibility Validator
    ↓
Canonical Serialization
    ↓
External Provider Adapter
```

| Stage | Input | Output | Responsibility |
|---|---|---|---|
| 1 Source Record | `ExecutionRecord`, `TradeSetup`, frozen spec (private) | same | read-only; never leaves the private system |
| 2 Explicit Safe Projection | private sources | `ExternalAdvisoryPayload` | field-by-field construction (§4) |
| 3 Allowlist Validator | payload | payload or rejection | key set, types, constants, enums, patterns (field level, §5) |
| 4 Non-Reversibility Validator | payload | payload or rejection | numeric, string, date, forbidden-name and set-level rules (§8–§11, §13) |
| 5 Canonical Serialization | validated payload | bytes + SHA-256 | §14 |
| 6 External Provider Adapter | canonical bytes | provider request | sends only these bytes; never re-encodes or adds fields |

**Rejection codes.** This is a closed enum; the first failure stops the pipeline.

| Code | Trigger |
|---|---|
| `E_SOURCE_INVALID` | Source missing, unreadable, inconsistent (e.g. `target_source` is `None`, `ExecutionRecord` invariants fail) |
| `E_UNKNOWN_FIELD` | Any key not in §5 |
| `E_MISSING_FIELD` | Any §5 key absent |
| `E_INVALID_ENUM` | Enum or constant value not in its set |
| `E_NUMERIC_VALUE` | Any JSON number, boolean-as-number, NaN or Infinity |
| `E_NUMERIC_STRING` | **R-NS:** a digit in any string that is not a date, hash, identifier or exact constant (§8) |
| `E_FORBIDDEN_STRING` | String fails its field pattern; string longer than its field allows; non-ASCII in an ASCII-only field |
| `E_TIMESTAMP` | Any time-of-day component, offset or epoch form |
| `E_INVALID_DATE` | `session` is not canonical, not a real date, or does not equal the source `session` |
| `E_NESTED_OBJECT` | Any value that is a JSON object |
| `E_UNEXPECTED_ARRAY` | Any value that is a JSON array |
| `E_NULL_VALUE` | Any `null` value |
| `E_FORBIDDEN_MARKET_FIELD` | A key in the market-field deny list (§7: e.g. `open`, `high`, `low`, `close`, `volume`, `bid`, `ask`, `price`, `*_price`, `score`, `score_reasons`, `reason`, `fills`, `history`, `daily_bars`, `zone_*`) |
| `E_FORBIDDEN_SHARIA_FIELD` | A key in the Sharia deny list (`sharia_decision`, `sharia_*`, `compliance*`, `akinda*`, `screening*`, `methodology`) |
| `E_CORRELATED_COMBINATION` | Set-level rule violated (§13) |
| `E_VERSION_MISMATCH` | `contract_id`, `schema_version` or the validation policy version differs from what this contract defines; `ExecState` drifts from the frozen boundary |
| `E_SERIALIZATION` | The serializer fails, or the bytes do not round-trip to the same validated object |

**Send-blocking:**
- **Any** rejection stops the external send. Nothing reaches the adapter.
- There is no partial send, no field dropping or "sanitize and continue", no automatic retry with a modified
  payload, and no fallback provider path.
- The rejection is audited (§15). The advisory simply does not exist for that attempt. Trading is unaffected
  (`POST_SIGNAL_ADVISORY`).
- Rejection records hold the **code** and the **allowlisted field name** only. For an unknown or forbidden key,
  the record says `<unlisted>` instead of the key name, because a key name could itself carry data. Offending values
  are never recorded.

## 13. Set-level rule (Q4)

The allowlist is enforced at two levels.

- **Field level:** each field individually meets §5.
- **Set level:** the **whole key set** must equal the approved set in §5. Any combination outside it is rejected
  (`E_UNKNOWN_FIELD` / `E_CORRELATED_COMBINATION`), even if every added field would pass on its own. The approved
  set was reviewed as a whole:

| ID | Combination reviewed | Assessment |
|---|---|---|
| S-1 | `symbol` + `session` + public market data | Identifies a public bar the attacker already has. Nothing else in the payload refers to a price in it: no zone, stop, target or entry level is sent. Accepted |
| S-2 | `target_source = "fallback"` + `strategy_spec_sha256` (public repository spec with the fallback R multiple) | Reveals that the target followed the spec's fixed-multiple rule. No entry, stop or risk value is sent, so no price level can be derived. Accepted; this is the reason no risk or price field may ever join this set without a new version |
| S-3 | Many payloads over time (T10) | Forms a per-symbol series of (date, setup type, target source, lifecycle state): event occurrence, not market values. Accepted within v1.1. The set rule forbids adding any field that would turn this series into a value series |

Any future field is assessed against this table together with all current fields, never on its own (§17).

## 14. Canonical serialization

Serialization happens **only after** a `PASSED` validation. It reuses the encoding already used in the repository,
`execution/store.py::_canonical`:

```text
json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
```

Rules:
- the result is a flat object of 12 string values;
- no trailing newline, no BOM;
- the bytes are sent as-is;
- the adapter never re-serializes.

**`payload_sha256`:** lowercase hex SHA-256 of exactly these bytes. SHA-256 is already used for repository pins and
identity. It is **audit metadata** (§15); it does not replace or expose the payload content.

## 15. R6 audit schema

One audit entry per attempt, in private storage. These are the **minimum required fields**:

| Field | Content |
|---|---|
| `contract_version` | `"ai-agent-v1.1-external-data"` + LF SHA-256 of this file at approval |
| `schema_version` | `"ai-agent-external-payload/1"` |
| `payload_sha256` | §14 hash; `null` if rejected before serialization |
| `validation_result` | `PASSED` or `REJECTED` |
| `validation_policy_version` | `"ai-agent-egress-policy/1"` |
| `timestamp` | UTC ISO-8601 of the attempt. Private audit only; Q5 governs the external payload, not private audit |
| `provider_id` | Provider identifier as configured |
| `request_id` | Provider request id as returned; `null` if not sent |
| `rejection_reason` | §12 code (+ allowlisted field name or `<unlisted>`), when applicable; else `null` |

Two additions beyond the minimum, both owner-approved 2026-11-28:

| Field | Content |
|---|---|
| `delivery_result` | `NOT_ATTEMPTED` (validation rejected; nothing sent), `SENT` (validation passed and the provider returned a request id), `SEND_FAILED` (validation passed; transmission failed or the provider response was unusable) |
| `execution_key` | `ExecutionKey.as_str()` of the source record, or `null` if the source was not an `ExecutionRecord` |

**Why `delivery_result` exists.** `validation_result` says only whether the payload may leave; it does not say
whether it did. Inferring delivery from `request_id = null` would make the record implicit, so delivery state is a
separate field. It is limited to delivery state. The allowed combinations are exactly:

| `validation_result` | `delivery_result` | `request_id` | `rejection_reason` | `payload_sha256` |
|---|---|---|---|---|
| `REJECTED` | `NOT_ATTEMPTED` | `null` | code | `null` |
| `PASSED` | `SENT` | provider id | `null` | hash |
| `PASSED` | `SEND_FAILED` | `null` | `null` | hash |

A send failure is audited, then raised to the caller; it is not retried. No provider error text, exception
message, response body or exception type is stored.

**`execution_key` is an audit-only internal correlation key; not transmitted to the external AI provider.** It is
not part of the 12-field payload (§5). Its form is `execution contract id | strategy spec id | signal_id`, where
`signal_id` is a 16-hex SHA-256 prefix of (symbol, setup type, session date, mode). It does not encode price,
quantity, timestamps or market-derived values. It is used only to correlate an audit attempt with the internal
execution record. It is not anonymous: with internal repository data it can be linked back to a symbol and session
date. That linkability is internal and does not make it an external-data field.

**Never logged** (ordinary, external or audit logs):
- raw market data;
- the raw `ExecutionRecord` or its dict;
- a rejected payload, raw or partial;
- unrestricted source objects (`TradeSetup`, bars, spec sections);
- offending values from a rejection.

**Retention classes:**
1. raw / private market data: **FORBIDDEN**;
2. raw `ExecutionRecord`: **FORBIDDEN**;
3. the canonical safe payload **that passed validation**: **potentially retainable in private audit storage
   only**, subject to the future implementation and security review. Until that review, only `payload_sha256` is
   kept.

## 16. Open issues

| ID | Issue |
|---|---|
| O-1 | The rest of the v1.1 agent contract (output schema, decision authority, failure behaviour, model/prompt versioning) still follows v1 and is not restated here. A v1.1 agent contract must reference this file before implementation |
| O-2 | `strategy_status` and `strategy_spec_sha256` are pinned to the current frozen spec. A new spec version requires a new version of this contract |
| O-3 | RESOLVED 2026-11-28: `execution_key` approved as audit-only internal correlation metadata (§15) |
| O-4 | Security review of retention class 3 (§15) |

## 17. Versioning

`contract_version` = contract id + LF SHA-256 of this file. Any of the following requires a **new owner review and
a new contract version**; the existing version is never edited in place once approved:
- adding any numeric market-derived field;
- adding historical or multi-session data;
- adding ratios or percentages;
- changing, adding or removing an enum value (incl. the universe or `ExecState` set);
- changing session semantics;
- changing date / time semantics;
- adding a field, or any correlated feature group (set-level review §13);
- adding Sharia / Akinda data;
- weakening, reordering or bypassing any validator stage or rejection code;
- changing canonical serialization;
- changing the audit boundary or retention classes.
