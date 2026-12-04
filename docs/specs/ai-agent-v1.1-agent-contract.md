# AI Agent v1.1 — Agent Contract (O-1)

> **Contract id:** `ai-agent-v1.1-agent`. **Output schema:** `ai-agent-advisory/1`.
> **Advisory validation policy:** `ai-agent-advisory-policy/1`. **Advisory record schema:** `ai-agent-advisory-record/1`.
> **Status:** `O-1 DEFERRED — INSUFFICIENT ADVISORY VALUE UNDER Q1–Q7` (owner decision 2026-11-29; see the decision
> record below). **Implementation:** `NOT_IMPLEMENTED`; no O-1 implementation will proceed.
> **Provider calls:** **none authorized** under the current external data contract (R5).
> **Live readiness:** `NOT_LIVE_READY`. **OOS / forward:** `PAUSED`. **AI role:** `POST_SIGNAL_ADVISORY` (CLOSED).
> **Resolves:** O-1 of `docs/specs/ai-agent-v1.1-external-data-contract.md` §16 (output schema, decision authority,
> failure behaviour, model/prompt versioning) once approved.
> **Binds to (not modified):** the external data contract `ai-agent-v1.1-external-data`
> (LF SHA-256 `4f162f33…316a6`, `ai_agent.egress.CONTRACT_SHA256_LF`), the frozen v1 contract
> `docs/specs/ai-agent-v1-contract.{json,md}` (`ai-agent-v1`, `FROZEN_DESIGN`), and the strategy spec pin `81095171…`.

## Labels

| Label | Meaning |
|---|---|
| **FACT** | Verified in this repository at commit `e2562da` (file and symbol named) |
| **DECISION** | A rule the owner has **already approved** (v1 frozen rules, Q1–Q7, R5, R6, `POST_SIGNAL_ADVISORY`) |
| **PROPOSED** | A rule this draft proposes to freeze. It takes effect only on owner approval; it then becomes DECISION |
| **INFERENCE** | A reasoned conclusion from FACT and DECISION items; not itself a rule |
| **OPEN** | Unresolved; must be decided before implementation (§12) |

Nothing in this document is in force. O-1 is deferred: every PROPOSED rule below stays unapproved, and the document is
kept as the design record of the deferred scope.

## Decision record — O-1 deferred (2026-11-29)

**Decision (owner, 2026-11-29):** `O-1 DEFERRED — INSUFFICIENT ADVISORY VALUE UNDER Q1–Q7`. This is a deliberate
scope decision, not an implementation failure.

| Item | Outcome |
|---|---|
| O1-OPEN-09 (advisory value) | **RESOLVED: insufficient value under the current Q1–Q7.** Under Q1–Q7 the model receives seven constant fields, a redundant `signal_id` (a function of `symbol` and `session`), and four informative fields: `symbol`, `session`, `target_source` (2 values) and `execution_state` (12 values). It cannot assess setup quality, breakout/retest strength, risk/reward, market regime, volume or history, data quality or staleness, or Sharia eligibility. The useful explanatory content is a fixed function of `target_source` × `execution_state` (24 combinations) that a deterministic lookup table could provide without an LLM. Several §4 output fields (`kind`, `uncertainty_level`, `evidence_fields`, the echo fields) are deterministic or redundant for advisory purposes |
| O1-OPEN-01 (request envelope) | **UNRESOLVED.** R5 §12 stage 6 ("sends only these bytes; never re-encodes or adds fields") and §14 ("the bytes are sent as-is") define the transmitted content as the canonical 12-field payload (`ai_agent.egress.serialize()` → `CanonicalPayload.body`). R5 does not authorize instruction text, an output schema, model metadata or any other provider request envelope. Only an owner-approved R5 amendment (a new contract version, which would also change `CONTRACT_SHA256_LF` / `CONTRACT_VERSION` and therefore R6 `contract_version`) could authorize one. No amendment is made or proposed here |
| Provider calls | **None permitted under the current R5 contract.** No provider integration exists or will be created under this decision |
| O-1 implementation | **Will not proceed.** §13.2 implementation criteria are inactive |
| R5 / R6 | Unchanged: 12-field payload, Q1–Q7, `delivery_result`, audit-only `execution_key`, contract hash pin |

**Future research direction (high level only; not designed, not approved, not scheduled):** a future research task
MAY investigate whether bounded categorical derived market-state features can provide meaningful AI utility without
weakening Q1–Q7. This record defines no feature, no payload field, and no change to Q1–Q7 or R5.

## 0. Repository facts this contract builds on

| ID | FACT |
|---|---|
| RF-1 | `ai_agent/egress.py` implements R5: `project()` → `validate_allowlist()` → `validate_non_reversibility()` → `serialize()`; each stage accepts only the previous stage's sealed type. `APPROVED_FIELDS` has exactly 12 string fields |
| RF-2 | `project()` reads only `ExecutionRecord` (`symbol`, `session`, `execution_key`, `state`), `TradeSetup.target_source`, and pinned spec constants. No other source exists |
| RF-3 | `ai_agent/adapter.py::ExternalProviderAdapter.send()` is sealed (overriding raises `TypeError`); subclasses implement only `_transmit(body: bytes) -> str`, which returns a **provider request id only**. No code receives, parses or stores a model response |
| RF-4 | `submit_external_advisory()` writes exactly one R6 `AuditRecord` per call; there is no retry; on transmission failure it writes `SEND_FAILED` and re-raises |
| RF-5 | `ai_agent/audit.py::AuditRecord` has exactly 11 fields, each format-checked at construction; `DeliveryResult` is `NOT_ATTEMPTED` / `SENT` / `SEND_FAILED`; no error text, exception type or response body is stored |
| RF-6 | No concrete provider adapter exists (`adapter.py` docstring: "none is approved"). AI-OPEN-01 (provider/model) is a recommendation only (`docs/ai-agent-v1-open-decisions-2026-11-26.md` §3) |
| RF-7 | No module outside `ai_agent/` and `tests/test_ai_agent_v11_egress.py` imports `ai_agent` (repository search). **No import-boundary test exists** for `ai_agent` (v1 rule S4 is not yet enforced) |
| RF-8 | `signals/payload.py::contains_directive_language(text) -> bool` exists and is test-enforced (v1 RF-03) |
| RF-9 | `execution/store.py::_canonical` is the repository canonical JSON encoding, already reused by R5 §14 |
| RF-10 | `execution/record.py::iso_utc` / `parse_utc` exist and are used by R6 timestamps |
| RF-11 | No live Risk Gate exists (`docs/active-system-boundary-v1-2026-11-26.md` D4; `risk/rules.py` is archived by D1). Execution Core v1 (`execution/core.py`), `BrokerPort` (Protocol, `execution/broker.py`) and the Sharia Gate (`screening/eligibility.py`) exist |
| RF-12 | `ai_agent/` defines no package version constant |
| RF-13 | `tests/test_ai_agent_v11_egress.py::test_contract_file_is_pinned` asserts the LF SHA-256 of the external data contract. Editing that file breaks R5; this O-1 contract is therefore a separate file |

## 1. Purpose

Define what the AI Agent v1.1 may return, what authority it has, how every failure ends, and how every advisory is
tied to its model, prompt, schema and contract versions, so that the agent is deterministic at its boundaries,
auditable, bounded and fail-closed **before** any implementation.

**INFERENCE (scope honesty).** Under Q1–Q7 the model receives 12 fields: identity, a date, two enums of strategy
meaning (`target_source`, `setup_type`), the current lifecycle state, and the strategy status. It receives no market
values, no Sharia data and no evidence statistics. A v1.1 advisory can therefore only **explain and contextualise
the recorded deterministic facts** (what the lifecycle state means, what a fallback target implies under the public
spec, what the conditional strategy status implies). It cannot provide market analysis. The owner should weigh this
limited value when deciding whether to implement O-1 (O1-OPEN-09, resolved 2026-11-29 as insufficient value; see
the decision record).

## 2. Architectural position

**DECISION** (v1 §3, R5 contract header): `POST_SIGNAL_ADVISORY`, off-path.

```text
Existing deterministic strategy (authoritative)
        ↓
Recorded signal / ExecutionRecord  (Execution Core commit point A or later)
        ↓  read-only copy
R5 egress: projection → allowlist → non-reversibility → canonical bytes   (FROZEN, RF-1)
        ↓
Provider call (one request, no tools)                                     (O-1)
        ↓
O-1 advisory validation  →  AdvisoryRecord (private)  →  owner review     (O-1)

No arrow leads from the advisory side back into the trading path.
```

| Rule | Label | Statement |
|---|---|---|
| A-1 | DECISION | No deterministic component (universe, Sharia Gate, market data, strategy, signal identity, Risk Gate, Execution Core, BrokerPort, broker adapter, orchestrator) reads, waits for or depends on an advisory or an advisory record (v1 §3) |
| A-2 | DECISION | An advisory is asynchronous and informational. It may arrive after the order was submitted, filled or expired (v1 §3) |
| A-3 | PROPOSED | The trigger is outside the trading path. Until AI-OPEN-02 is decided, the only permitted trigger is an explicit owner action for one `execution_key` (recommendation B of open-decisions §5). Any automatic trigger needs a contract amendment |
| A-4 | PROPOSED | The deterministic system's outcome for a signal is identical whether the agent succeeds, fails, is disabled or is never called |

## 3. Input boundary reference

**DECISION:** the only per-request content that may leave the private system is the R5 `CanonicalPayload`
(`ai-agent-v1.1-external-data`, §4, §5, §12, §14). This contract does not add, remove or reinterpret any field, rule,
rejection code, Q1–Q7 decision, `delivery_result` value, or the audit-only status of `execution_key`.

A provider request also needs **static request content** that R5 does not describe: the instruction text and, if the
provider supports it, the output schema. **PROPOSED** rules for that content:

| Rule | Statement |
|---|---|
| IN-1 | Static request content is repository-stored, versioned and hashed (§8). It is identical for every request of a prompt version |
| IN-2 | No per-request interpolation. The canonical payload bytes are the **only** variable content of a request, embedded unmodified |
| IN-3 | Static content contains no market data, no price, no market-derived number, no evidence statistic (spec `validation_evidence` values; Q6), no Sharia/Akinda content (Q7), no account or broker data, and no earlier advisory |
| IN-4 | Digits in static content appear only in version constants and the 12 field names / enum values of R5 §5–§6 (parallel to R5 §8) |
| IN-5 | No earlier advisory, owner review note or model output is ever included in a request (v1 "earlier assessments" forbidden input) |
| IN-6 | No tools, functions, retrieval, browsing or file attachments are declared (v1 S5) |

**OPEN O1-OPEN-01 (unresolved; decision record: no provider call is permitted under the current R5 contract):**
R5 §12 stage 6 says the adapter "sends only these bytes; never re-encodes or adds fields". Whether
attaching IN-1 static content to the request, and embedding the bytes inside a provider request envelope, is
consistent with that sentence is **not decided here**. This contract does not silently treat it as allowed. The owner
must confirm it (or approve an amendment) before implementation.

## 4. Output schema

### 4.1 Two layers

| Layer | Produced by | Trust |
|---|---|---|
| `AdvisoryResponse` (`ai-agent-advisory/1`) | the model | **untrusted** until every rule in §5 passes |
| `AdvisoryRecord` (`ai-agent-advisory-record/1`) | deterministic O-1 code | private audit; §9 |

**PROPOSED:** the model produces only content. Every version, hash, identifier, timestamp and disposition is added by
deterministic code, never taken from the model.

### 4.2 `AdvisoryResponse` (complete and exhaustive)

One JSON object, exactly these 8 keys, all required, **no nulls anywhere**, no additional properties.

| Field | Type | Values / limits | Purpose and rationale |
|---|---|---|---|
| `schema_version` | string, const | `"ai-agent-advisory/1"` | Detects a prompt/schema version mismatch (§7) |
| `symbol` | string | must equal the sent payload's `symbol` | Binding check: detects a response for the wrong request (cross-wiring, caching) |
| `session` | string | must equal the sent payload's `session` | Binding check, as above |
| `signal_id` | string | must equal the sent payload's `signal_id` | Binding check, as above. `execution_key` is **not** echoed: it is audit-only and was never sent (R6) |
| `kind` | string, enum | `NO_ACTION`, `WATCH`, `ANALYSIS`, `OWNER_REVIEW_REQUESTED` | Lets the owner triage without reading text |
| `summary` | string, free text | 1–600 characters; text rules §5.3 | The explanation itself |
| `findings` | array | 0–3 items; each `code` at most once | Structured, field-referenced observations |
| `uncertainty_level` | string, enum | `LOW`, `MEDIUM`, `HIGH` | Required qualitative uncertainty; **not calibrated** and never a probability |

`findings[]` item: exactly these 3 keys, all required, no nulls, no additional properties.

| Field | Type | Values / limits | Rationale |
|---|---|---|---|
| `code` | string, enum | `SIGNAL_CONTEXT`, `EVIDENCE_CAVEAT`, `LIFECYCLE_CONTEXT` | Closed observation categories, each grounded in payload fields (below) |
| `evidence_fields` | array of string, enum | 1–4 unique names, restricted per code (below) | Every observation must cite what it is about. Replaces v1 JSON pointers (the v1.1 payload is flat) |
| `statement` | string, free text | 1–400 characters; text rules §5.3 | The observation |

| `code` | Allowed `evidence_fields` | Meaning |
|---|---|---|
| `SIGNAL_CONTEXT` | `symbol`, `session`, `setup_type`, `target_source` | What the recorded setup is under the public strategy spec |
| `EVIDENCE_CAVEAT` | `strategy_status`, `target_source` | A caveat the spec's own status or target rule implies |
| `LIFECYCLE_CONTEXT` | `execution_state` | What the current lifecycle state means |

**Kind consistency (PROPOSED):**
- `NO_ACTION` → `findings` is empty.
- `OWNER_REVIEW_REQUESTED` → at least one finding.
- `WATCH`, `ANALYSIS` → 0–3 findings.

### 4.3 Changes from v1 `AgentAssessment` (v1 is not edited)

| v1 element | v1.1 | Reason |
|---|---|---|
| `contract_id`, `bundle_sha256`, `execution_key` in model output | removed | Deterministic code records versions and hashes; the model never saw `execution_key` or a bundle hash (R6, R5 §14) |
| `kind: RECOMMENDATION` + `recommendation_type` | replaced by `kind: OWNER_REVIEW_REQUESTED`; no `recommendation_type` | Only `OWNER_REVIEW_SIGNAL` keeps an input basis. `DATA_QUALITY` has no data (Q2/F2); `SHARIA_EVIDENCE` is forbidden (Q7); `RECORD_INCONSISTENCY` is enforced deterministically by R5. A single remaining type makes the field redundant, and the word "recommendation" invites a trade reading |
| finding codes `DATA_GAP`, `DATA_ANOMALY`, `STALE_INPUT` | removed | No market data is sent; staleness is checked deterministically before any call |
| `SHARIA_NOT_COMPLIANT`, `SHARIA_EVIDENCE_EXPIRING` | removed | Q7; the AI has no Sharia authority (§6) |
| `RECORD_INCONSISTENCY` | removed | Identity consistency is enforced by R5 (`E_INVALID_DATE`, `signal_id` recomputation); a model claim would be unsupported |
| `LIFECYCLE_CONTEXT` | added | The only grounding for `execution_state`, which R5 sends |
| `evidence_refs` (JSON pointers) | `evidence_fields` (closed enum) | The payload is flat; a closed enum cannot carry free content |
| `uncertainty {level, calibrated: false, basis}` | `uncertainty_level` | `calibrated` was a constant; `basis` was extra free text. Non-calibration is a contract rule (U-1) |
| `summary` 1–600, `statement` 1–400 | kept | — |
| findings 0–10 | 0–3, unique codes | Only 3 codes exist |

### 4.4 Answers to the required schema questions

| Question | Answer (PROPOSED) |
|---|---|
| Free text allowed? | Yes, only in `summary` and `findings[].statement`, bounded by §5.3 |
| Numeric values allowed? | **No.** No JSON numbers or booleans anywhere; no digits in free text |
| Recommendations allowed? | Only `OWNER_REVIEW_REQUESTED`: a request that the owner look at the signal. Never a trade action |
| Confidence allowed? | No numeric or probabilistic confidence. Only `uncertainty_level` |
| Uncertainty required? | Yes, `uncertainty_level` is required. **U-1:** it is qualitative, uncalibrated, and has no effect beyond display |
| Market-derived numeric information? | **No** (§5.3 TX-2, TX-4, TX-7; §10) |
| Sharia/Akinda decisions? | **No** (§5.3 TX-6; §6) |
| Nullable fields? | None |

## 5. Output validation rules

### 5.1 Pipeline (PROPOSED)

```text
provider response
  → V0 transport outcome      (completed normally? refusal? truncation? tool call? extra content blocks?)
  → V1 size                   (raw response text ≤ 8,192 bytes UTF-8, checked before parsing)
  → V2 strict parse           (exactly one JSON object; no duplicate keys; no NaN/Infinity; no trailing data)
  → V3 schema                 (exact key sets, types, enums, lengths, array bounds, no nulls, no numbers/booleans)
  → V4 version                (schema_version; provider-reported model id vs pin, §8)
  → V5 binding                (symbol, session, signal_id equal the sent payload)
  → V6 consistency            (kind/findings rules; unique codes; evidence_fields allowed per code)
  → V7 text rules             (§5.3, every free-text string)
  → canonical serialization   (execution/store.py::_canonical) → advisory_sha256
  → ACCEPTED_FOR_REVIEW
```

- Rules run in order; the first failure stops validation and sets the rejection code (§5.2).
- **PROPOSED:** output is never repaired, trimmed, re-prompted, partially accepted, or merged with another response
  (carries v1 §7).
- Validation is pure deterministic code; the instruction text is not a control (v1 S7).

### 5.2 Advisory rejection codes (closed enum)

| Code | Rule | Trigger |
|---|---|---|
| `A_TRUNCATED` | V0 | provider reports stop at the output-token limit |
| `A_UNEXPECTED_CONTENT` | V0 | tool-call request, more than one content block, non-text content |
| `A_OVERSIZED` | V1 | raw response text > 8,192 bytes |
| `A_NOT_JSON` | V2 | not parseable, not exactly one object, trailing data, duplicate key, NaN/Infinity |
| `A_UNKNOWN_FIELD` | V3 | any key outside §4.2 (recorded as `<unlisted>`, as R5) |
| `A_MISSING_FIELD` | V3 | any §4.2 key absent |
| `A_INVALID_TYPE` | V3 | wrong JSON type, including any number, boolean or nested object outside `findings[]` |
| `A_NULL_VALUE` | V3 | any `null` |
| `A_INVALID_ENUM` | V3 | value outside its enum |
| `A_LENGTH` | V3 | string or array outside its bounds |
| `A_VERSION_MISMATCH` | V4 | `schema_version` ≠ `ai-agent-advisory/1` |
| `A_MODEL_MISMATCH` | V4 | provider-reported model id ≠ pinned model id (§8) |
| `A_SUBJECT_MISMATCH` | V5 | `symbol`, `session` or `signal_id` ≠ the sent payload |
| `A_CONSISTENCY` | V6 | kind/findings rule, duplicate code, or disallowed `evidence_fields` |
| `A_FORBIDDEN_TEXT` | V7 | a §5.3 rule failed; recorded as `A_FORBIDDEN_TEXT:TX-n` with the field name, never the text |

### 5.3 Text rules for `summary` and `findings[].statement` (PROPOSED)

| Rule | Check |
|---|---|
| TX-1 | Character allowlist: `^[A-Za-z][A-Za-z _,.;:'()-]*$`, so printable ASCII letters, space and `_ , . ; : ' ( ) -` only. No control characters, newlines, quotes, `$`, `%`, `#`, `@`, `/`, brackets or symbols |
| TX-2 | No digits `0–9` (implied by TX-1; stated separately so the rule survives a TX-1 change) |
| TX-3 | `signals/payload.py::contains_directive_language(text)` is false (RF-8; v1 V8) |
| TX-4 | No spelled-out number words (case-insensitive, whole word): `zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred thousand million billion trillion dozen half double triple twice percent percentage` |
| TX-5 | No forecast vocabulary (whole word): `forecast forecasts predict predicts predicted prediction probability probable likely unlikely upside downside bullish bearish rally outperform underperform` |
| TX-6 | No Sharia/Akinda vocabulary (whole word): `sharia shariah shari halal haram akinda aaoifi compliant noncompliant compliance permissible impermissible zakat riba purification screening` |
| TX-7 | No market-value vocabulary (whole word): `price prices priced pricing quantity quantities share shares notional dollar dollars usd cent cents ratio ratios volatility volume volumes ohlc ohlcv bid bids spread yield expectancy drawdown profit loss pnl` |

**INFERENCE:**
- TX-1 / TX-2 are the structural controls: with no digits and no symbols, the text cannot state a price level,
  quantity, percentage, timestamp or ratio in numeric form.
- TX-4 to TX-7 are defence in depth. A word list cannot catch every paraphrase (for example "a couple of"). The
  residual risk is misleading prose shown to the owner, not data leaving the private system (§10).
- False positives only reject an advisory. That is fail-closed and has no trading effect.
- The word lists are part of `ai-agent-advisory-policy/1`; any change is a new policy version.

**OPEN O1-OPEN-02:** output language. TX-1 is ASCII-only, which implies English. Another language (for example
Uzbek with `oʻ` / `gʻ`) needs a different character allowlist and new word lists.

### 5.4 Canonical serialization

- **PROPOSED:** `response_sha256` = SHA-256 of the raw response text as received, UTF-8, computed before V1.
- **PROPOSED:** after V7 passes, the parsed object is re-serialized with `execution/store.py::_canonical` (RF-9;
  sorted keys, compact separators, `allow_nan=False`). `advisory_sha256` = SHA-256 of those bytes.
- The canonical object, not the raw text, is what review surfaces display.

## 6. Decision authority

**DECISION (v1 §6, R5 header):** the AI has **zero execution authority**. An advisory, an accepted advisory, and an
owner review entry (`ACKNOWLEDGED` / `DISMISSED`) each have **no effect** on any deterministic component. No code path
converts an advisory into a signal, an admission decision, a risk decision or an order.

| AI MAY (PROPOSED, bounded by §4–§5) | AI MUST NOT |
|---|---|
| Explain what the recorded `setup_type` means under the public strategy spec | create, alter, delete, re-time, delay or veto a signal (DECISION) |
| Explain what `target_source` (`resistance` / `fallback`) implies under the public spec | rank, score, filter or select candidates (DECISION) |
| Explain what the current `execution_state` means in the frozen lifecycle | alter the universe or admission (DECISION) |
| State the caveat implied by `strategy_status` | change execution timing, entry, exit, stop, target or any price (DECISION) |
| Choose one `kind`, including `OWNER_REVIEW_REQUESTED` | change quantity or position sizing (DECISION) |
| State qualitative uncertainty (`uncertainty_level`) | bypass or influence the Risk Gate (future module, RF-11) (DECISION) |
| — | bypass or influence Execution Core decisions or its commit points (DECISION) |
| — | bypass BrokerPort; call any broker, account or order interface; create, submit, cancel, modify or reconcile an order (DECISION) |
| — | override or reinterpret the Sharia Gate, state or imply Sharia eligibility, or emit any Sharia/Akinda content (DECISION; Q7; TX-6) |
| — | forecast prices, returns or direction, or state a probability of profit (v1 forbidden content; TX-5) (DECISION) |
| — | make the final trading decision, or phrase output as an executable instruction (v1 V8; TX-3) (DECISION) |
| — | call tools, fetch data, use memory, or see earlier advisories (v1 S3, S5; IN-5) (DECISION) |
| — | approve, re-validate or escalate its own output (v1 §6) (DECISION) |

**Enforcement (PROPOSED):** these limits are enforced by structure, never by the instruction text:
1. the import boundary (v1 S4): no module under `strategy/`, `screening/`, `signals/`, `risk/`, `execution/`, `paper/`
   or a future orchestrator may import `ai_agent` or read advisory records. **Not yet enforced (RF-7);** an
   import-boundary test is an implementation acceptance criterion (§13, O1-IAC-7);
2. write isolation: O-1 code writes only R6 audit records and advisory records (v1 S2);
3. the closed output schema (§4) has no field that any executable component could consume as an instruction.

## 7. Failure semantics

### 7.1 Common semantics for every failure (PROPOSED unless marked)

| Question | Answer for every case in §7.2 |
|---|---|
| Does trading continue without AI? | **Yes.** The trading path never calls or waits for the agent (A-1, DECISION) |
| Does the deterministic strategy continue? | **Yes**, unaffected |
| Is execution affected? | **No** |
| Can the failure block or alter the deterministic strategy? | **No.** Structurally guaranteed once the import-boundary test exists (§6 enforcement 1). **INFERENCE** today: no such import exists (RF-7) |
| Is the advisory shown as valid? | **No**, except `ACCEPTED_FOR_REVIEW` |
| Automatic retry? | **None.** No application retry, no re-prompt, no fallback model or provider (v1 §8; R5 §12; R6 §15). Provider SDK retries are configured to 0 (open-decisions §4.3) |
| Can a retry create duplicate records? | A **manual** owner re-trigger is a new attempt: new `attempt_id`, new R6 record, new advisory record. Records are never overwritten or merged. Identical `payload_sha256` across attempts is expected and distinguishes nothing; `attempt_id`, `request_id` and timestamps do |
| Error detail stored? | Only closed-enum codes. No provider error text, exception message, exception type or response body for failures (parallel to R6 §15) |

### 7.2 Cases

R6 columns are **FACT** (current `submit_external_advisory` behaviour, unchanged); O-1 columns are PROPOSED.

| # | Case | Detected | R6 record (frozen) | O-1 disposition | Advisory |
|---|---|---|---|---|---|
| F-1 | Prompt / schema / policy / contract version mismatch at pre-flight (§8 pins) | before R5 runs | none (R5 not invoked) | `NOT_EVALUATED_PREFLIGHT` (`P_VERSION_MISMATCH`) | none |
| F-2 | Provider configuration invalid (model id not pinned, timeout or token cap missing) | before R5 runs | none | `NOT_EVALUATED_PREFLIGHT` (`P_CONFIG_INVALID`) | none |
| F-3 | R5 egress rejection (any `E_*` code) | R5 | `REJECTED` / `NOT_ATTEMPTED` | `NOT_EVALUATED_EGRESS_REJECTED` | none |
| F-4 | Provider unavailable / connection error | transmit | `PASSED` / `SEND_FAILED` | `FAILED_UNAVAILABLE` | none |
| F-5 | Network timeout (no response within the timeout) | transmit | `PASSED` / `SEND_FAILED` | `FAILED_TIMEOUT` | none |
| F-6 | Provider HTTP/API error (auth, rate limit, 4xx/5xx, overload) | transmit | `PASSED` / `SEND_FAILED` | `FAILED_PROVIDER_ERROR` | none |
| F-7 | Model unavailable (unknown, retired or overloaded model) | transmit | `PASSED` / `SEND_FAILED` | `FAILED_UNAVAILABLE` | none |
| F-8 | Request id outside the audit format (`ProviderResponseError`, RF-3) | `send()` | `PASSED` / `SEND_FAILED` | `FAILED_PROVIDER_ERROR` | none |
| F-9 | Provider refusal | V0 | `PASSED` / `SENT` | `FAILED_REFUSAL` | none |
| F-10 | Truncated output | V0 | `SENT` | `REJECTED` (`A_TRUNCATED`) | discarded |
| F-11 | Tool call / extra or non-text content | V0 | `SENT` | `REJECTED` (`A_UNEXPECTED_CONTENT`) | discarded |
| F-12 | Oversized response | V1 | `SENT` | `REJECTED` (`A_OVERSIZED`) | discarded |
| F-13 | Malformed response | V2 | `SENT` | `REJECTED` (`A_NOT_JSON`) | discarded |
| F-14 | Unexpected output field | V3 | `SENT` | `REJECTED` (`A_UNKNOWN_FIELD`) | discarded |
| F-15 | Invalid type / null / missing field / length | V3 | `SENT` | `REJECTED` (`A_INVALID_TYPE` / `A_NULL_VALUE` / `A_MISSING_FIELD` / `A_LENGTH`) | discarded |
| F-16 | Invalid enum | V3 | `SENT` | `REJECTED` (`A_INVALID_ENUM`) | discarded |
| F-17 | Output schema version mismatch | V4 | `SENT` | `REJECTED` (`A_VERSION_MISMATCH`) | discarded |
| F-18 | Reported model ≠ pinned model | V4 | `SENT` | `REJECTED` (`A_MODEL_MISMATCH`) | discarded |
| F-19 | Response bound to another request | V5 | `SENT` | `REJECTED` (`A_SUBJECT_MISMATCH`) | discarded |
| F-20 | Kind/findings inconsistency | V6 | `SENT` | `REJECTED` (`A_CONSISTENCY`) | discarded |
| F-21 | Content violates the output contract (digits, directive, Sharia, forecast, market-value vocabulary) | V7 | `SENT` | `REJECTED` (`A_FORBIDDEN_TEXT:TX-n`) | discarded |
| F-22 | Internal O-1 error (unexpected exception in O-1 code) | anywhere in O-1 | whatever R6 already wrote | `FAILED_INTERNAL` | discarded |
| F-23 | R6 audit write fails | R6 | FACT: the exception propagates. On the rejection path nothing was sent; on the send path the request was already sent (RF-4) | no advisory record may be `ACCEPTED_FOR_REVIEW` without its R6 record; the attempt surfaces to the caller as an error | discarded |
| F-24 | Advisory record write fails | O-1 store | `SENT` (already written) | none can be written; error surfaces to the caller | discarded, never shown |
| F-25 | `uncertainty_level = HIGH` | — | `SENT` | `ACCEPTED_FOR_REVIEW` if V0–V7 pass; shown with its level; no other effect | accepted |

**PROPOSED reading rule for F-23 / F-24:** an R6 `SENT` record with no matching `ACCEPTED_FOR_REVIEW` advisory record
means "no accepted advisory". Review surfaces show only accepted records.

**OPEN O1-OPEN-03:** distinguishing F-4 / F-5 / F-6 / F-7 needs the provider adapter to classify its own failures
into the closed enum. R6 deliberately stores no exception type, so this classification lives only in the advisory
record, as a code. The mapping depends on the provider (AI-OPEN-01).

**Observation (FACT, not changed):** in `submit_external_advisory`, if the R6 append fails after a successful send,
a provider-side request exists with no private audit record (F-23). R6 is frozen; this contract only forbids
accepting such an advisory.

## 8. Model / prompt versioning

### 8.1 Identifiers and who controls them

| Identifier | Controlled by | Source | Recorded |
|---|---|---|---|
| `agent_contract_version` | contract | `ai-agent-v1.1-agent` + LF SHA-256 of this file at approval | every advisory record |
| `external_data_contract_version` | contract | `ai_agent.egress.CONTRACT_VERSION` (FACT) | every advisory record |
| `output_schema_version` | application | `ai-agent-advisory/1` | every advisory record |
| `advisory_policy_version` | application | `ai-agent-advisory-policy/1` (§5 rules, incl. word lists) | every advisory record |
| `prompt_id`, `prompt_sha256` | application | prompt version id + LF SHA-256 of the exact static instruction text, stored in the repository (path OPEN O1-OPEN-04) | every advisory record |
| `response_schema_sha256` | application | SHA-256 of the static output schema sent to the provider, if one is sent; else `null` | every advisory record |
| `agent_adapter_version` | application | a version constant of the O-1 implementation. **Does not exist yet (RF-12)**; introduced at implementation | every advisory record |
| `generation_settings` | application | the settings sent: output-token cap, timeout (values OPEN, AI-OPEN-06) | every advisory record |
| `model_id_requested` | application | the exact model identifier configured and sent; must equal the pin in configuration | every advisory record |
| `model_id_reported` | **provider** | the model identifier the provider reports in its response, **if it reports one**; else `null` | every advisory record |
| `provider_id` | application | the adapter's `provider_id` (FACT, `PROVIDER_ID_RE`) | R6 and advisory record |
| `request_id` | **provider** | the provider's request id (FACT, `REQUEST_ID_RE`) | R6 and advisory record |
| `stop_reason` | **provider**, mapped | closed enum `COMPLETED` / `TRUNCATED` / `REFUSED` / `OTHER`; mapping is provider-specific | advisory record |

### 8.2 Rules (PROPOSED)

| Rule | Statement |
|---|---|
| VR-1 | Pre-flight (F-1/F-2): before R5 runs, the code checks that `prompt_sha256`, `output_schema_version`, `advisory_policy_version` and `agent_contract_version` equal their pinned constants, and that `model_id_requested` is set. Any mismatch → nothing is sent |
| VR-2 | When the provider reports a model id, it must equal `model_id_requested`, else `A_MODEL_MISMATCH` (F-18). When the provider reports none, `model_id_reported` is `null` and the record says so. Nothing is invented in its place |
| VR-3 | No claim of model stability is made. Whether a provider model identifier guarantees frozen behaviour is **UNKNOWN** (open-decisions §3.3). If a provider offers both an alias and a dated/pinned identifier, the pinned form is configured |
| VR-4 | Model output is not reproducible by re-generation. An advisory is reproduced from its record (hashes, versions, canonical advisory), never by calling the model again (v1 §9) |
| VR-5 | A change to the model id, prompt text, output schema, policy word lists or this contract is a new recorded version. Advisories of different versions are never pooled without their labels (v1 §10) |
| VR-6 | Timestamps: `requested_at` and `completed_at` are UTC ISO-8601 via `execution/record.py::iso_utc` (RF-10), private audit only. They are never sent (R5 Q5) and never taken from the model (the output cannot carry digits) |

## 9. Audit requirements

**DECISION:** the R6 `AuditRecord` (RF-5) is unchanged and remains the egress audit. O-1 adds a **separate**
`AdvisoryRecord`. It never adds fields to, edits, or reinterprets an R6 record.

`AdvisoryRecord` (`ai-agent-advisory-record/1`, PROPOSED), one per attempt, write-once, private:

| Field | Content | Null when |
|---|---|---|
| `record_schema_version` | `ai-agent-advisory-record/1` | never |
| `attempt_id` | `<execution_key>#<n>`, `n` ≥ 1, the attempt sequence for that key (v1 §9) | never |
| `execution_key` | `ExecutionKey.as_str()`; audit-only, never transmitted (R6) | never |
| versions | every §8.1 row marked "every advisory record" | as §8.1 |
| `provider_id`, `request_id` | as R6 | `request_id`: not sent / no id |
| `payload_sha256` | the R5 canonical payload hash; joins the advisory record to its R6 record | egress rejected or pre-flight |
| `requested_at`, `completed_at` | UTC, private | `completed_at`: pre-flight |
| `disposition` | `ACCEPTED_FOR_REVIEW`, `REJECTED`, `NOT_EVALUATED_PREFLIGHT`, `NOT_EVALUATED_EGRESS_REJECTED`, `FAILED_UNAVAILABLE`, `FAILED_TIMEOUT`, `FAILED_PROVIDER_ERROR`, `FAILED_REFUSAL`, `FAILED_INTERNAL` | never |
| `reason_code` | `A_*` (§5.2) or `P_*` (§7.2) code with field name or `<unlisted>`; the R5 `E_*` code for F-3 | accepted / `FAILED_*` |
| `stop_reason` | §8.1 enum | no response |
| `response_sha256` | §5.4 | no response |
| `advisory_sha256` | §5.4 | not accepted |
| `advisory` | the canonical `AdvisoryResponse` object | not accepted |

**Never stored (PROPOSED):**
- the raw response text of a rejected advisory (hash only; OPEN O1-OPEN-05);
- provider error text, exception messages or types;
- the payload itself (R6 retention class 3 stays pending O-4);
- the prompt text (it is in the repository; the hash identifies it);
- raw market data or a raw `ExecutionRecord` (R6 classes 1–2).

**Owner review entries (carried from v1 §9):** appended later, never edited: `{attempt_id, reviewed_at,
ACKNOWLEDGED | DISMISSED, note}`. The note is the owner's private text. A review entry has no trading effect.

**Storage:** an injected append-only sink, like R6 `AuditSink`. Location and retention stay OPEN (AI-OPEN-04;
O1-OPEN-06). Records must never be committed to this public repository (open-decisions R8).

## 10. Security / non-reversibility considerations

| # | Path | Assessment | Control |
|---|---|---|---|
| X-1 | Output re-enters an egress payload (feedback side channel) | Blocked: `project()` reads only `ExecutionRecord`, `TradeSetup.target_source` and pinned constants (FACT, RF-2) | IN-2, IN-5: no advisory, review note or model text ever enters a request |
| X-2 | Static request content (prompt, output schema) as a second egress channel outside the R5 allowlist | **New risk, flagged.** R5 governs per-request content only | IN-1 … IN-4; O1-OPEN-01 owner confirmation |
| X-3 | Output contains project raw market data | **INFERENCE: not possible from this project's data.** The model received none (R5 Q1–Q6), so it cannot echo any | — |
| X-4 | Output contains model-generated numbers (invented or from training knowledge: price levels, percentages, dates with time) | Not an egress leak: the text flows into the private system and the provider authored it. It is a misinformation and authority risk | TX-1, TX-2, TX-4, TX-7; no numbers in schema |
| X-5 | Output carries Sharia/Akinda content | Model received none (Q7); any such claim would be invented and is outside its authority | TX-6; §6 |
| X-6 | Free-text reasoning carrying forbidden content | Bounded by length and character allowlist; word lists are defence in depth with a stated residual (§5.3 INFERENCE) | TX-1 … TX-7 |
| X-7 | Output displayed or redistributed externally | Advisory is for the owner only, on a local surface (F5: no external display) | §9 storage rule; review surface OPEN (AI-OPEN-05) |
| X-8 | Output read by the trading path | Blocked by A-1; enforcement pending the import-boundary test | §6 enforcement 1; O1-IAC-7 |
| X-9 | Timestamps with excessive precision | The model cannot emit digits outside the three echo fields, which are exact-equality checked | V5, TX-2; VR-6 |
| X-10 | Advisory record retention | Private; holds only hashes, codes, versions and the accepted canonical advisory, which by §5.3 contains no digits and no market vocabulary | §9 |

**INFERENCE (conclusion):** no `AdvisoryResponse` field creates a new path for raw or reconstructive market data,
because every value is an enum, an exact echo of a sent value, or digit-free bounded text. One genuinely new external
data surface exists, and it is not on the output side: the **static request content** (X-2). It is flagged as
O1-OPEN-01 and not approved by this draft.

## 11. Explicit forbidden behaviours (consolidated)

The AI Agent v1.1, and any O-1 code, must never:

1. generate, alter, delete, rank, score, filter, select, veto, approve, delay or re-time a signal;
2. alter the universe, admission, Risk Gate, Execution Core, BrokerPort or broker-adapter behaviour or decisions;
3. set, propose or change an entry, exit, stop, target, price, quantity, size or timing;
4. create, submit, cancel, modify or reconcile an order, or call any broker or account interface;
5. override, reinterpret, state or imply Sharia eligibility, or transmit or emit Sharia/Akinda data;
6. forecast prices, returns or direction, or state a probability of profit;
7. emit numbers, executable instructions, code, URLs, paths or commands (v1 S1: output is data only);
8. send anything except the R5 canonical bytes plus approved static content;
9. include earlier advisories, review notes or model output in a request;
10. retry automatically, re-prompt, repair output, or fall back to another model or provider;
11. declare tools, browse, retrieve or use memory;
12. store provider error text, rejected raw responses, payloads or raw market data;
13. modify the R5 pipeline, the 12-field payload, Q1–Q7, R6 audit semantics, `delivery_result`, or the audit-only
    status of `execution_key`;
14. let any deterministic component read an advisory or an advisory record.

## 12. Open decisions

O-1 is deferred. The items below remain open as **deferred architectural questions**; none is an active
implementation task. Only O1-OPEN-09 is resolved.

| ID | Decision needed | Default if approved as drafted |
|---|---|---|
| O1-OPEN-01 | Is attaching static instruction text (and an output schema) to the request, with the canonical bytes embedded unmodified in the provider envelope, consistent with R5 §12 stage 6? | **UNRESOLVED.** The current R5 text authorizes only the canonical bytes; resolution requires a future R5 version / envelope design. No provider call is permitted meanwhile |
| O1-OPEN-02 | Output language | English, ASCII (TX-1) |
| O1-OPEN-03 | Provider-specific mapping of failures to `FAILED_*` codes and of stop reasons to §8.1 | decided with AI-OPEN-01 |
| O1-OPEN-04 | Repository path and version id of the instruction text; the text itself needs owner approval under IN-1 … IN-4 | none |
| O1-OPEN-05 | Whether raw text of rejected responses may be retained privately for debugging | not retained (hash only) |
| O1-OPEN-06 | Advisory-record and review-entry storage location and retention (with AI-OPEN-04) | injected sink; no store created |
| O1-OPEN-07 | Response retrieval without modifying R5: `_transmit(body) -> str` returns only a request id (RF-3). **INFERENCE:** a provider subclass can hand the response to O-1 code inside `_transmit` without changing `send()` or R5 semantics; this needs owner confirmation | subclass-side hand-off; R5 code unchanged |
| O1-OPEN-08 | Machine-readable canonical form (a JSON companion like `ai-agent-v1-contract.json`) | created on approval |
| O1-OPEN-09 | Whether the limited advisory value under Q1–Q7 (§1 INFERENCE) justifies implementing O-1 now | **RESOLVED 2026-11-29: insufficient value under the current Q1–Q7; O-1 deferred** (decision record) |
| O1-OPEN-10 | Compliant derived-data feature design: whether bounded categorical derived market-state features can give meaningful AI utility without weakening Q1–Q7 | future research only; nothing designed or approved |
| (carried) | AI-OPEN-01 provider/model, AI-OPEN-02 trigger, AI-OPEN-04 log location, AI-OPEN-05 review surface, AI-OPEN-06 timeout/cost limits; R5 O-2, O-4 | unchanged by this contract |

Model/prompt versioning (§8) also stays a deferred design: it is not approved, and no version constant, prompt file
or pin is created.

## 13. Acceptance criteria

### 13.1 Contract acceptance (for owner approval)

| ID | Criterion |
|---|---|
| O1-CAC-1 | POST_SIGNAL_ADVISORY is defined and deterministic authority is preserved (§2, §6) |
| O1-CAC-2 | The output schema is exhaustive, with no nullable fields, numbers or booleans; every field has a rationale (§4) |
| O1-CAC-3 | Validation rules, rejection codes and malformed-output behaviour are closed and ordered (§5) |
| O1-CAC-4 | Every failure class has a disposition, and none affects strategy or execution (§7) |
| O1-CAC-5 | Versioning separates provider-, application- and contract-controlled identifiers and invents no provider capability (§8) |
| O1-CAC-6 | No output field creates a market-data path; the static-content surface is flagged (§10, O1-OPEN-01) |
| O1-CAC-7 | R5/R6 are referenced, not modified (§3, §9) |

### 13.2 Implementation acceptance (inactive while O-1 is deferred; nothing is implemented)

| ID | Criterion |
|---|---|
| O1-IAC-1 | A validator implements V0–V7 in order, with one test per rejection code |
| O1-IAC-2 | Text rules TX-1 … TX-7 are tested with positive and negative cases, including digit, symbol, number-word, forecast, Sharia and market-vocabulary rejections |
| O1-IAC-3 | Binding (V5) rejects a response whose `symbol`, `session` or `signal_id` differs from the sent payload |
| O1-IAC-4 | Every §7.2 case produces exactly the specified disposition, writes at most one advisory record, and performs no retry |
| O1-IAC-5 | Pre-flight version pins (VR-1) block the send |
| O1-IAC-6 | Advisory records reject unsafe content at construction, as `AuditRecord` does (RF-5) |
| O1-IAC-7 | An import-boundary test proves that no module under `strategy/`, `screening/`, `signals/`, `risk/`, `execution/`, `paper/` imports `ai_agent` |
| O1-IAC-8 | `tests/test_ai_agent_v11_egress.py` passes unmodified; the external-data contract hash pin is unchanged |
| O1-IAC-9 | No new dependency, and no provider beyond the one approved under AI-OPEN-01 |

## 14. Contract version and status

| Item | Value |
|---|---|
| Contract id | `ai-agent-v1.1-agent` |
| Version on approval | `ai-agent-v1.1-agent:<LF SHA-256 of this file at approval>` |
| Status | **`O-1 DEFERRED — INSUFFICIENT ADVISORY VALUE UNDER Q1–Q7`** (owner decision 2026-11-29) |
| Implementation | `NOT_IMPLEMENTED`; will not proceed under this decision |
| Provider calls | none authorized under the current R5 contract |
| Change policy | Reopening O-1 needs a new owner decision. Any reopening that sends a provider request first needs an approved R5 amendment (O1-OPEN-01). The PROPOSED rules here are never approved by being kept in this record |
| Effect on other documents | None. The frozen v1 contract and the external data contract are not modified. On approval, this contract supersedes v1 §5–§10 for v1.1 only, as the external data contract superseded v1 §4 and §9 |
