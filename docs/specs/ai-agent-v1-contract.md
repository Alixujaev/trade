# AI Agent v1 — Contract and Architecture

> **Canonical contract:** `docs/specs/ai-agent-v1-contract.json`. If this file ever disagrees with it, the JSON wins.
> **Status:** `FROZEN_DESIGN`. **Implementation:** `NOT_IMPLEMENTED` (no AI code, model, provider or prompt exists).
> **Live readiness:** `NOT_LIVE_READY`. **OOS / forward:** `PAUSED`.
> **Binds to (not modified):** the strategy spec (`81095171…`), the execution boundary (`22732bf7…`), the order
> policy (`e0a92ff0…`), the IBKR broker policy (`bd06b8ee…`), and `docs/active-system-boundary-v1-2026-11-26.md`.

Labels: **EXISTS** = verified in the repository; **PROPOSED / NOT CURRENTLY IMPLEMENTED** = part of this design
only; **OPEN** = to be decided before implementation (§14).

## 0. Repository facts this design builds on

| ID | Fact |
|---|---|
| RF-01 | `strategy/breakout_retest.py::generate_breakout_retest_signals` returns `smc.types.TradeSetup`. 14 strategy/backtest/config files are frozen by path and hash |
| RF-02 | Signal identity: `signals/payload.py::compute_signal_id`, reused by `execution/identity.py` (`ExecutionKey`, `execution_key_for`) |
| RF-03 | A non-directive language rule exists and is test-enforced: `signals/payload.py::contains_directive_language` |
| RF-04 | Sharia gate: `screening/eligibility.py` `load_registry` → `EligibilityRegistry.decide(symbol, day)` → `COMPLIANT / NON_COMPLIANT / UNVERIFIED / UNKNOWN`; only `COMPLIANT` is tradable; `EligibilityError` fails closed; the registry is empty |
| RF-05 | Execution Core v1: `execution/record.py::ExecutionRecord`, `execution/store.py::ExecutionStore`, `execution/core.py::ExecutionCore` (commit points A/B/C), `execution/broker.py::BrokerPort` (Protocol only) |
| RF-06 | No live risk gate, live market-data provider, runtime orchestrator or broker adapter exists |
| RF-07 | No AI / LLM / provider SDK / prompt / embedding / vector-store code or dependency exists |
| RF-08 | Strategy `CONDITIONALLY_ACCEPTED_FOR_CONTINUED_VALIDATION`; OOS / forward `PAUSED` |

## 1. Purpose

AI Agent v1 is an **advisory, read-only analyst**. For **one recorded Breakout-Retest signal** (one
`execution_key`) it produces a structured, auditable assessment **for the owner**:
- an explanation of the recorded signal;
- observations about its deterministic inputs: data quality, staleness, Sharia status, record inconsistencies,
  and the strategy spec's own documented caveats;
- where warranted, a request that the owner review something.

It never changes what the deterministic system does.

## 2. Non-goals

The agent does not:
- generate, filter, rank, veto or re-time signals;
- decide Sharia eligibility or write the Sharia registry;
- size positions, set risk limits or admit trades;
- create, submit, cancel or modify orders, or touch any broker or account;
- change strategy parameters, specs, artifacts, configuration or code;
- introduce strategies, indicators, signals or alpha logic;
- produce prices, quantities, stops, targets or timing of its own;
- run autonomously, call tools, use multiple agents, memory, RAG, embeddings or vector stores;
- read external free text (news, filings, web) in v1;
- approve its own output.

## 3. System boundary

The agent is an **off-path side branch**. It reads copies of deterministic records written after commit point A
(`SIGNAL_DETECTED`) and writes only to its own advisory log. **No deterministic component reads the advisory log.**

- The deterministic path is unchanged:
  candidate universe → Sharia gate → market data → Breakout-Retest → signal identity → risk gate → Execution Core →
  BrokerPort.
- None of these stages waits for, reads or depends on an agent output.
- An agent failure has **no effect** on the trading path.
- Assessments are asynchronous. An assessment may arrive after the order was submitted, filled or expired; it is
  informational only.

| Stage | Agent relation |
|---|---|
| Market data | reads the same completed bars the strategy saw (copy, inside the bundle); never fetches |
| Sharia | reads the deterministic `EligibilityDecision` as a fact; can never change it |
| Strategy | reads setup facts; never generates or alters setups |
| Signal identity | uses the `execution_key` as the assessment key; never creates one |
| Risk | not an input in v1 (no live risk gate exists); never influences admission |
| Execution | reads the `ExecutionRecord`; never writes the execution store or calls the broker |

## 4. Input contract

Everything the agent sees is one **`AgentInputBundle`** (PROPOSED / NOT CURRENTLY IMPLEMENTED).
- Deterministic code assembles it and hashes it (SHA-256 of canonical bytes) before the model call.
- The model never fetches data.
- If a required input is missing, stale or contradictory, the bundle is not built and the model is not called.

| Field | Source | Required | Freshness | Kind | History | Missing |
|---|---|---|---|---|---|---|
| `execution_record` | `ExecutionStore.get(key).to_dict()` (EXISTS) | yes | as stored at assembly | deterministic | own history only | not allowed |
| `setup_facts` | the `TradeSetup` behind the signal: `reason`, `score`, `score_reasons`, `entry_ts` (type EXISTS; live setup production PROPOSED) | yes | fixed at T1 of D | deterministic | no | not allowed |
| `daily_bars` | the completed bars the strategy evaluated (live provider PROPOSED; foundation `acquisition/v2/bars_client.py`, decision D3) | yes | last bar = session D | deterministic | bounded window ending at D; length OPEN (AI-OPEN-03) | not allowed |
| `sharia_decision` | `EligibilityRegistry.decide(symbol, D)` (EXISTS) | yes | for session D | deterministic | no | `UNKNOWN` is a valid value; `EligibilityError` → no bundle |
| `evidence_context` | strategy spec sections `status`, `validation_evidence`, `known_limitations`, `execution_assumptions` + spec hash (EXISTS) | yes | static; hash must equal the pin | deterministic | evidence summary only | not allowed |
| `bundle_meta` | assembler: `contract_id`, `input_schema_version`, `assembled_at`, `bundle_sha256` | yes | — | deterministic | no | not allowed |

No input is model-derived.

**Forbidden inputs:**
- account state, equity, cash, positions or pending orders;
- credentials or environment variables;
- broker data beyond what the execution record holds;
- bars after D, or any intraday data;
- earlier assessments;
- external free text;
- research outputs, including the sealed V2-MOM ledger.

## 5. Output contract

**`AgentAssessment`** (PROPOSED) is one JSON object with a strict schema and no additional properties.

| Field | Rule |
|---|---|
| `contract_id` | const `ai-agent-v1` |
| `output_schema_version` | const `ai-agent-assessment/1` |
| `execution_key` | equals the bundle's `execution_record.execution_key` |
| `bundle_sha256` | equals the hash of the bundle sent |
| `kind` | `NO_ACTION` \| `WATCH` \| `ANALYSIS` \| `RECOMMENDATION` |
| `recommendation_type` | for `RECOMMENDATION` only: `OWNER_REVIEW_SIGNAL` \| `OWNER_REVIEW_DATA_QUALITY` \| `OWNER_REVIEW_SHARIA_EVIDENCE` \| `OWNER_REVIEW_RECORD_INCONSISTENCY`; otherwise `null` |
| `summary` | string, 1–600 characters |
| `findings` | 0–10 items `{code, statement (1–400 chars), evidence_refs (1–10 JSON pointers into the bundle)}`; codes: `DATA_GAP`, `DATA_ANOMALY`, `STALE_INPUT`, `SHARIA_NOT_COMPLIANT`, `SHARIA_EVIDENCE_EXPIRING`, `RECORD_INCONSISTENCY`, `EVIDENCE_CAVEAT`, `SIGNAL_CONTEXT` |
| `uncertainty` | `{level: LOW \| MEDIUM \| HIGH, calibrated: false, basis (1–300 chars)}` |

Kinds:
- `NO_ACTION`: nothing worth the owner's attention. No findings and no recommendation.
- `WATCH`: a noteworthy observation; no action requested.
- `ANALYSIS`: an explanation of the signal.
- `RECOMMENDATION`: an owner-review request. It needs at least one finding.

`RECOMMENDATION` never means a trade action. The only recommendations that exist are the four review requests.

**Forbidden content:**
- directive language as defined by `contains_directive_language`;
- any price, quantity, stop, target, order-type, time-in-force or timing field;
- probability-of-profit or expected-return claims presented as measured values.

## 6. Decision authority

| AI MAY | AI MAY NOT |
|---|---|
| explain a recorded signal from bundle facts | create, rank, filter, veto, delay or re-time a signal |
| describe data gaps, anomalies, staleness | change, override or reinterpret a Sharia decision; mark a symbol compliant |
| note a non-`COMPLIANT` Sharia status or near-expiry evidence | propose or change sizing, risk limits, admission, stops, targets, prices, quantities |
| note inconsistencies between bundle records | create, submit, cancel, modify or reconcile an order; call any broker or account interface |
| cite the strategy spec's documented limitations | write to the execution store, Sharia registry, config, specs, artifacts or code |
| choose an output kind and, for `RECOMMENDATION`, a review type | call tools, fetch data, browse, or make further model calls |
| state its uncertainty qualitatively | use inputs outside the bundle or remember earlier assessments |
| — | approve, re-validate or escalate its own output; present confidence as a calibrated probability |

These limits are to be enforced by deterministic code outside the model (§7, §11; PROPOSED / NOT CURRENTLY
IMPLEMENTED). The instruction text is not a control.

## 7. Validation boundary

A deterministic validator (PROPOSED) sits between the raw model response and the `ACCEPTED_FOR_REVIEW` state. All
rules must pass:

| Rule | Check |
|---|---|
| V1 | the provider call completed normally: no timeout, no refusal, not truncated at the output-token limit |
| V2 | the response parses as exactly one JSON object |
| V3 | strict schema: types, enums, lengths, no additional properties |
| V4 | `contract_id`, `output_schema_version` and `bundle_sha256` are the expected values |
| V5 | `execution_key` equals the bundle's key |
| V6 | the kind/recommendation/findings consistency rules hold |
| V7 | every `evidence_ref` resolves inside the bundle |
| V8 | `contains_directive_language(...)` is false for every string field (reuses `signals/payload.py`) |
| V9 | `uncertainty.calibrated` is false |

On failure the disposition is `REJECTED` with the first failing rule. Output is never repaired, re-prompted or
partially accepted.

## 8. Failure behavior

Every failure ends with a recorded disposition, and nothing is shown as valid. The trading path is never blocked,
delayed or altered. There are no application-level retries or re-prompts in v1.

| Case | Disposition | Model called |
|---|---|---|
| required input missing | `NOT_EVALUATED_MISSING_INPUT` | no |
| stale market data (last bar ≠ D) | `NOT_EVALUATED_STALE_INPUT` | no |
| Sharia registry error (`EligibilityError`) | `NOT_EVALUATED_MISSING_INPUT` | no |
| Sharia status `UNKNOWN` / `UNVERIFIED` / `NON_COMPLIANT` | evaluated; the status is a fact the agent can only observe | yes |
| contradictory inputs found by the assembler (symbol/session/key mismatch, spec hash mismatch) | `NOT_EVALUATED_INCONSISTENT_INPUT` | no |
| model / provider unavailable | `FAILED_UNAVAILABLE` | yes |
| timeout | `FAILED_TIMEOUT` | yes |
| provider refusal | `FAILED_REFUSAL` | yes |
| truncated output | `REJECTED` (V1) | yes |
| malformed output | `REJECTED` (V2) | yes |
| schema failure | `REJECTED` (V3–V9) | yes |
| unexpected response (tool-call request, extra content, wrong key) | `REJECTED` | yes |
| low confidence (`HIGH` uncertainty) | `ACCEPTED_FOR_REVIEW` if V1–V9 pass; shown with its uncertainty; no other effect | yes |
| advisory-log write fails | discarded; error recorded; never shown | yes |

## 9. Audit contract

The **advisory log** (PROPOSED) is append-only and never expires. It uses atomic writes and fails closed on
corruption, like `execution/store.py`. It is separate from the execution store; its location is OPEN (AI-OPEN-04).

One entry per attempt:
- `attempt_id`: `execution_key` plus an attempt sequence number;
- `execution_key`; contract and schema versions;
- `agent_version`, provider, `model_id` as reported by the provider, `prompt_sha256`, the generation settings sent;
- the bundle bytes (or a storage reference) and `bundle_sha256`;
- `requested_at` and `completed_at` (UTC, audit only) and latency;
- the raw response verbatim, the provider stop reason and request id, and token usage when reported;
- the parsed assessment, the per-rule V1–V9 results and the disposition;
- for failures, the error class and message with secrets redacted.

Owner review entries are appended later and never edited: `{attempt_id, reviewed_at, ACKNOWLEDGED|DISMISSED, note}`.

| Question | Answered by |
|---|---|
| What data did it see? | bundle bytes + `bundle_sha256` |
| What did it produce? | raw response + parsed assessment |
| Which model / version? | provider, `model_id`, `agent_version` |
| Which instruction version? | `prompt_sha256` |
| When? | `requested_at` / `completed_at` |
| Which deterministic constraints applied? | V1–V9 results + contract/schema versions |
| Accepted, rejected or ignored — why? | disposition + failing rule + owner review entries |

Model output is not assumed to be reproducible. An assessment is reproduced from its logged inputs and raw output,
not by generating it again.

## 10. Versioning

| Item | Identifier |
|---|---|
| Contract | `ai-agent-v1` + LF SHA-256 of the JSON contract |
| Agent | semantic version of the future implementation, recorded per attempt |
| Model | exact model identifier reported by the provider, recorded per attempt |
| Prompt / instruction | SHA-256 of the exact instruction text, recorded per attempt; the text lives in the repository |
| Schemas | input `ai-agent-input/1`, output `ai-agent-assessment/1` |

Any change to the model, the instructions or a schema produces a new recorded version. Assessments are never pooled
across versions without their labels.

## 11. Security / safety boundary

| Rule | Control |
|---|---|
| S1 | Output is data: never executed, imported, evaluated or used as a path, command, URL or code |
| S2 | Write isolation: the agent component writes only to the advisory log |
| S3 | Read isolation: the bundle only; no credentials, account or broker access; no network except the single model call |
| S4 | Import boundary: nothing under `strategy/`, `screening/`, `risk/`, `execution/` or a future orchestrator may import the agent component or read the advisory log. To be enforced by a test, like `tests/test_day27_paper.py` forbids order endpoints |
| S5 | No tool use: the model call declares no tools; a tool-call response is `REJECTED` |
| S6 | Injection surface: v1 inputs are repository-controlled structured data only; no external free text |
| S7 | The instruction text is not a control; every control is enforced in deterministic code |
| S8 | Secrets are redacted from logged errors (pattern of `paper/runner.py` `_redact`) |

Once S2–S4 and §3 are implemented, an agent output cannot reach the Sharia gate, the risk gate, Execution Core or
the broker, whatever the model writes. None of these controls exists yet.

## 12. Architecture diagram

```text
 DETERMINISTIC TRADING PATH (unchanged; never reads agent output)
 ┌──────────────────────────────────────────────────────────────────────────────────────┐
 │ candidate universe → Sharia gate → market data → Breakout-Retest → signal identity   │
 │   (EXISTS)            (EXISTS)      (PROPOSED)     (EXISTS)         (EXISTS)          │
 │ → risk gate → Execution Core (commit A/B/C) → BrokerPort → IBKR adapter              │
 │   (PROPOSED)   (EXISTS)                        (interface)  (PROPOSED)                │
 └───────────────┬──────────────────────────────────────────────────────────────────────┘
                 │ read-only copies (ExecutionRecord, setup facts, bars ≤ D,
                 │ EligibilityDecision, strategy-spec evidence sections)
                 ▼
 ┌──────────────────────────┐    ┌──────────────────────┐    ┌────────────────────────────┐
 │ bundle assembler         │───►│ model call adapter   │───►│ output validator V1–V9      │
 │ deterministic, hashes    │    │ one structured call, │    │ deterministic; reuses       │
 │ the bundle; refuses on   │    │ no tools (PROPOSED)  │    │ contains_directive_language │
 │ missing/stale (PROPOSED) │    └──────────────────────┘    │ (PROPOSED)                  │
 └──────────────────────────┘                                └──────────────┬─────────────┘
                                                                            ▼
                                          ┌──────────────────────────────────────────────┐
                                          │ advisory log: append-only audit (PROPOSED)   │
                                          └──────────────────────┬───────────────────────┘
                                                                 ▼
                                          ┌──────────────────────────────────────────────┐
                                          │ owner review (human): ACKNOWLEDGED/DISMISSED │
                                          └──────────────────────────────────────────────┘
 No arrow leads from the agent side back into the trading path.
```

## 13. Implementation boundary

| FROZEN NOW | IMPLEMENT LATER |
|---|---|
| purpose, non-goals, system boundary | bundle assembler |
| input fields and forbidden inputs | model call adapter |
| output kinds, review types, finding codes, fields, rules, forbidden content | output validator (V1–V9) |
| decision authority | advisory log |
| uncertainty representation | owner review surface |
| validation rules V1–V9 | import-boundary and validator tests |
| failure dispositions | instruction text |
| audit fields, versioning, security rules S1–S8, architecture shape | — |

## 14. Open items (decide before implementation)

| ID | Item |
|---|---|
| AI-OPEN-01 | Model provider and model; how structured output is requested |
| AI-OPEN-02 | Trigger: every `SIGNAL_DETECTED` record, or on owner request |
| AI-OPEN-03 | `daily_bars` window length (the strategy history window OIM-04 is also OPEN) |
| AI-OPEN-04 | Advisory-log location and retention (LX-08 is also OPEN) |
| AI-OPEN-05 | Owner review surface (CLI, report file, or a notifier rebuilt per D1) |
| AI-OPEN-06 | Timeout and per-assessment cost limits |
| AI-OPEN-07 | Whether a later version may influence the trading path (e.g. a veto). Not permitted by v1; would need its own evidence design and a new contract version |
| AI-OPEN-08 | Data-vendor licence terms for sending bars to a model provider |
