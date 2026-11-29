# AI Agent v1 — Open Decisions Research (2026-11-26)

> Decision research for AI-OPEN-01 … AI-OPEN-08 of `docs/specs/ai-agent-v1-contract.json` (commit `f140fc5`).
> Documentation only: no AI code, provider integration, prompt, dependency, model call or data acquisition.
> The frozen contract is not modified; where this document recommends something, the contract still governs until an
> owner-approved amendment says otherwise.

Labels: **FACT** (verified from the repository or a quoted official source), **UNKNOWN**, **DECISION** (owner
decision already recorded), **RECOMMENDATION** (proposal; not adopted), **ESTIMATE** (computed from stated
assumptions).

## 1. Executive decision summary

| Item | STATUS | EVIDENCE | DECISION | IMPLEMENTATION IMPACT |
|---|---|---|---|---|
| AI-OPEN-08 data licensing | **UNKNOWN-PENDING-TERMS** | Exchange agreements listed by Alpaca forbid furnishing market data, including derived data, to any other person or entity (§2); Akinda licence restricts redistribution / partner integration; repo already records "the Alpaca permission question needs written confirmation" | none possible from the documents read | **Blocks** the bundle assembler and any model call that carries bars, prices or Sharia verdicts |
| AI-OPEN-01 provider / model | RECOMMENDATION (conditional on AI-OPEN-08) | Official Anthropic docs (§3) | default candidate `claude-opus-5-5`; other providers not evaluated | adapter design only after AI-OPEN-08 clears |
| AI-OPEN-06 timeout / cost | RECOMMENDATION + ESTIMATE | official prices; measured bundle sizes (§4) | 120 s timeout, no retries, output cap, per-assessment and monthly budget formula | small; fail closed |
| AI-OPEN-02 trigger | RECOMMENDATION | contract §3; no orchestrator exists (§5) | **B: explicit owner-triggered assessment** | no scheduler, no hook in the trading path |
| AI-OPEN-03 bundle bars | RECOMMENDATION | strategy constants; measured sizes (§6) | **60 completed sessions ending at D** | ~6 kB of bars |
| AI-OPEN-04 advisory log | RECOMMENDATION | existing atomic-store patterns (§7) | **write-once JSON file per attempt in a private, gitignored state directory** | storage must never enter the public repo |
| AI-OPEN-05 review surface | RECOMMENDATION | Telegram archived by D1; CLI pattern exists (§8) | **CLI report + review command** | no UI, no bot |
| AI-OPEN-07 | FROZEN | contract | AI Agent v1 cannot influence trading | none |

**Readiness: `BLOCKED_BY_OPEN_DECISION`** (AI-OPEN-08), §10.

## 2. AI-OPEN-08 — data licensing and provenance

### 2.1 Repository facts

| ID | FACT | Evidence |
|---|---|---|
| R1 | The evidence and the proposed live path use **Alpaca Market Data v2, `feed="sip"`, 1Day bars** | `acquisition/v2/contract.py:128-130` (`https://data.alpaca.markets/v2/stocks/bars`, `feed: str = "sip"`); strategy spec `data_contract.evidence_source` |
| R2 | The proposed `AgentInputBundle.daily_bars` uses that source (decision D3: `acquisition/v2/bars_client.py` + `http.py`) | contract `inputs.fields[daily_bars]`; `docs/active-system-boundary-v1-2026-11-26.md` D3 |
| R3 | Other bundle fields are also market-data-derived: `execution_record.signal_price` = close[D]; `stop_price` / `target_price` derive from bars and ATR | `execution/record.py`; strategy spec `price_semantics` / `stop` |
| R4 | `sharia_decision` is built from Akinda `/compliance` verdicts | `screening/eligibility.py` (`AKINDA_COMPLIANCE_API_V1`), `docs/shariah/AKINDA_PROVIDER_DECISION.md` |
| R5 | The repository already records the Alpaca data-permission question as **unresolved, needing written confirmation** | `docs/shariah/AAOIFI_MVP_DECISIONS.md:31,120`; `docs/shariah/AAOIFI_DATA_PROVIDER_ASSESSMENT.md:33,57` |
| R6 | Akinda licence lines recorded in the repo: "You may not redistribute the raw response data as a competing dataset"; commercial licence "Required for any monetised app, paid feature, or partner integration"; redistribution rights via the vendor | `docs/shariah/AKINDA_PROVIDER_DECISION.md:50-53` |
| R7 | No other licence or terms document for market data exists in the repository | repository search (`licen[cs]e`, `redistribut`, `subscriber agreement`, `non-display`, `market data agreement`) |
| R8 | The repository is public; vendor data is kept out of Git (vault, `.gitignore` entries for caches, `screening_evidence/`, `artifacts/pilot_replay/`) | `.gitignore`; `docs/multi-computer-continuation.md` §4 |
| R9 | Which Alpaca plan and subscriber status the owner's account holds is **not recorded** in the repository (`.env` was not read) | — |

### 2.2 What the proposed architecture would transmit

The contract sends the bundle to an external model provider in one request. It would carry **raw** market data
(60 daily OHLCV bars, §6) and **derived** market data (signal price, stop, target), plus the Akinda-derived
Sharia status. The model provider would receive and process it; under its policies it may retain it in some cases
(§3.2).

### 2.3 Official terms read (quoted; no legal conclusion drawn)

Sources: `https://docs.alpaca.markets/docs/about-market-data-api` (page dated 2026-11-24), `https://alpaca.markets/disclosures`, and two
agreements listed there under "Securities Agreements", read on 2026-11-26:

| Source | Quote |
|---|---|
| Alpaca market-data docs | plans "Basic" ("Free") and "Algo Trader Plus" ("$99 / month"); "Historical data timeframe: Since 2016" for both; Basic "Historical data limitation: latest 15 minutes"; "Our data sources are directly fed by the CTA (Consolidated Tape Association)" and "the UTP (Unlisted Trading Privileges) stream". The page states **nothing** about use, redistribution, third parties or non-display use |
| NYSE Market Data Display Services Agreement (`files.alpaca.markets/disclosures/library/NYSE+Market+Data+Display+Services+Agreement.pdf`) §1 | "Market Data" means … "(c) all information that derives from any such information." |
| same, §5 | "Subscriber shall not furnish Market Data to any other person or entity." |
| same, §11 | "If Subscriber is a Nonprofessional Subscriber, he or she shall receive Market Data solely for his or her personal, non-business use." |
| NASDAQ OMX Global Subscriber Agreement (`files.alpaca.markets/disclosures/library/NASDAQ+OMX+Global+Subscriber+Agreement.pdf`) §1 | "Subscriber may not sell, lease, furnish or otherwise permit or provide access to the Information to any other Person or to any other office or place." |
| same, §1(a) | "For Non-Professional or Private Subscriber, the Information is licensed only for personal use." |

### 2.4 FACT / UNKNOWN / RECOMMENDATION

- **FACT:** the agreements Alpaca lists contain an explicit prohibition on furnishing market data to "any other
  person or entity" / "any other Person", and the NYSE definition covers derived information.
- **UNKNOWN:**
  - whether sending bars to a model provider, for the subscriber's own analysis, counts as "furnishing";
  - whether these two display agreements are the ones that govern historical SIP data obtained through Alpaca's
    Trading API market-data subscription (the Alpaca API docs link no data terms);
  - which subscriber status (non-professional / professional) and plan the owner's account holds (R9);
  - what the CTA and UTP plan administrators' policies say about non-display processing by a third party;
  - whether the Akinda licence's "partner integration" or redistribution clauses cover sending verdicts to a model
    provider.
- **Not a mitigation:** removing the raw bars from the bundle does not remove market data, because signal, stop and
  target prices derive from it (R3) and the NYSE definition includes derived information.

**AI-OPEN-08: `UNKNOWN-PENDING-TERMS`.**

Before any implementation, obtain and review, in writing:
1. **Alpaca:** the market-data terms that apply to the owner's account and plan, including the
   "Alpaca Terms & Conditions" (`files.alpaca.markets/disclosures/library/TermsAndConditions.pdf`, not read here)
   and the market-data agreement accepted at subscription. Ask Alpaca for **written confirmation** on whether the
   owner may transmit SIP daily bars and values derived from them to an external AI model provider for the owner's own
   analysis. This is the same written confirmation the repo already requires (R5).
2. **The exchange agreements above:** with Alpaca or the exchanges, confirm how §5 (NYSE) and §1 (Nasdaq) apply,
   and which subscriber status the owner holds.
3. **CTA Plan and UTP Plan data policies** (official plan-administrator sites) on non-display use and third-party
   processing.
4. **Akinda:** written confirmation through the vendor channel recorded in R6 on whether verdicts may be sent to a
   model provider.
5. **The chosen model provider's** commercial terms on handling customer content (§3.2), so the answer to items 1–4
   can be given for that specific recipient.

## 3. AI-OPEN-01 — provider and model (conditional on AI-OPEN-08)

### 3.1 Scope of the comparison

Only Anthropic was evaluated against official documentation in this research. Other providers were **not evaluated**,
and nothing here claims they are better or worse.

### 3.2 Provider facts (official Anthropic sources, read 2026-11-26)

| Topic | FACT | Source |
|---|---|---|
| Structured output | requested with `output_config: {format: {type: "json_schema", schema: …}}`; "Structured outputs guarantee schema-compliant responses through constrained decoding" | `platform.claude.com/docs/en/build-with-claude/structured-outputs.md` |
| Exceptions | the page says output may not match the schema in some cases: a refusal ("the refusal message takes precedence over schema constraints") and `stop_reason: "max_tokens"` (output "might be incomplete") | same (summarised extraction; see note) |
| Unsupported schema features | numerical constraints, `minLength` / `maxLength`, array limits beyond `minItems` 0/1, recursive schemas, `oneOf`, `additionalProperties` other than `false`, among others; unsupported features return a 400 | same (summarised extraction) |
| Data retention | "Conversation content (your prompts and Claude's outputs) is not retained by default; the exception is Covered Models, which require 30-day retention." Covered Models: Fable 5.2 / 5.1 / 5 and Mythos 5.2 / 5.1 / 5 | `platform.claude.com/docs/en/manage-claude/api-and-data-retention` |
| Training | "Retained data is never used for model training without your express permission." | same |
| Exception | "Anthropic may retain inputs and outputs for up to 2 years" for content flagged by automated trust and safety systems | same |
| Prices (per million tokens, input / output) | Opus 5.5 $4 / $20; Sonnet 5.5 $2 / $10; Haiku 5.5 $0.10 / $0.50 (prompts ≤ 100k tokens); Batch API 50 % discount | `platform.claude.com/docs/en/about-claude/pricing.md` |
| Model behaviour | Opus 5.5: thinking cannot be disabled, effort default `medium`; sampling parameters removed; refusals return `stop_reason: "refusal"` | Anthropic `claude-api` skill reference (cached 2026-11-03) |

Note: the unsupported-feature list and the exception wording come from a summarised extraction of a truncated page,
not verbatim text; re-verify before implementation.

### 3.3 Comparison against the v1 contract

| Criterion | `claude-opus-5-5` | `claude-sonnet-5-5` | `claude-haiku-5-5` |
|---|---|---|---|
| Structured output / schema enforcement | constrained decoding (FACT); lengths and counts still need validator V3 (FACT: unsupported in schema) | same | same |
| Deterministic validation compatibility | full: V1 handles `refusal` / `max_tokens`, V3–V9 run on the parsed object | same | same |
| Tool avoidance | no tools declared (contract S5) | same | same |
| Bundle capacity | ~5–6k tokens (ESTIMATE, §4) against a 1M context (FACT) | same | same; ≤ 100k-token prompt keeps base price (FACT) |
| Cost per assessment, upper bound (ESTIMATE, §4) | ≈ $0.20 | ≈ $0.10 | ≈ $0.005 |
| Privacy / retention | not retained by default; not a Covered Model (FACT) | same | same |
| Version pinning | exact model ID string, recorded per attempt (contract); whether behaviour is frozen per ID is **UNKNOWN** | same | same |
| Reproducibility | not reproducible by re-generation (thinking always on, no sampling controls); covered by the contract's log-based reproduction | same (INFERENCE) | same (INFERENCE) |
| Latency | not measured | not measured | not measured |

**RECOMMENDATION:** `claude-opus-5-5` as the default candidate, via Anthropic's structured outputs, with no tools.
- It is the current default Opus model, and the per-assessment cost is small at the expected volume (§4).
- Moving to Sonnet 5.5 or Haiku 5.5 for cost is an owner choice.

**RECOMMENDATION:** do **not** enable server-side refusal fallbacks in v1. A fallback re-runs the request on another
model, which is an application-level retry under the contract (§8 of the contract) and would change the answering
model. A refusal stays `FAILED_REFUSAL`.

## 4. AI-OPEN-06 — timeout and cost envelope

### 4.1 Measured sizes (FACT, measured in this repository)

| Bundle part | Characters (compact JSON) |
|---|---|
| strategy-spec `evidence_context` (4 sections) | 7,004 |
| `execution_record` (one record, detected state) | 554 |
| `daily_bars`, 20 / 60 / 120 sessions | 1,981 / 5,941 / 11,881 |

### 4.2 Estimate (assumptions explicit)

- **Assumption A1:** ~3.5 characters per token for compact JSON. This is unverified; measure with the provider's
  token counter before implementation.
- **Assumption A2:** instruction text ≤ 4,000 tokens. The text does not exist yet.
- **Input estimate:** with 60 bars, about 14.5k characters, i.e. ~4.1k bundle tokens + ≤ 4k instruction tokens, so
  **≤ 10k input tokens** with margin.
- **Output:** the output schema's maximum (600 + 10 × 400 + 300 characters of text plus keys and refs) is ~2k tokens.
  Thinking tokens are billed as output (Opus 5.5 always thinks), so **cap output at 8,000 tokens**.

Cost formula (variable pricing, so a formula rather than a fixed figure):
```text
cost_per_assessment = input_tokens × price_in + output_tokens × price_out
upper bound (Opus 5.5) = 10,000 × $4/1M + 8,000 × $20/1M = $0.04 + $0.16 = $0.20
```
Expected volume (ESTIMATE): the baseline had 214 trades in about 7 years (P1) and 142 in about 3.4 years (P2) on 25
symbols, i.e. roughly 30–45 per year, so well under one signal per session on average.

### 4.3 RECOMMENDATION

| Limit | Value |
|---|---|
| Request timeout | **120 s** wall clock, with **SDK retries set to 0**, so the bound holds (no hidden `timeout × (retries+1)`) |
| Response size | **8,000 output tokens** (`max_tokens`). Truncation → `REJECTED` (V1) |
| Per-assessment cost | **≤ $0.25** pre-checked from the counted input tokens and the output cap; if the formula exceeds it, the model is not called |
| Assessments per day | **10** |
| Monthly spend cap | **$10**, owner-adjustable |

**Budget exhausted** → disposition `NOT_EVALUATED_BUDGET` (a new value, which needs a contract amendment), no model
call, and no effect on the trading path:
```text
budget / timeout failure → no assessment → trading path unaffected
```

## 5. AI-OPEN-02 — assessment trigger

| | A: every recorded signal | **B: explicit owner trigger** | C: deterministic filter, then assessment |
|---|---|---|---|
| Cost | all signals | only what the owner asks for | subset |
| Auditability | high | high (trigger recorded) | high, but a new filter must be specified and frozen |
| Simplicity | needs a hook after commit point A; no orchestrator exists (RF-06) | a CLI command over the execution store | needs new selection logic |
| Usefulness | complete coverage | on demand | depends on the filter |
| Extensibility | — | can later become A without changing the contract | — |
| Trading-path effect | none if off-path, but adds a runtime dependency point | none | none, but adds a selection rule near the strategy |

**RECOMMENDATION: B.** The owner runs one command for one `execution_key`. It is the simplest option and
satisfies the off-path rule. It needs no scheduler and adds no logic that resembles signal selection.

## 6. AI-OPEN-03 — daily bars in the bundle

FACTS:
- No canonical lookback exists for an explanation window. The strategy's history window is OPEN (OIM-04).
- The strategy constants (`config/settings.py`) are: `SWING_LOOKBACK` 5, `ATR_PERIOD` 14, `VOLUME_MA_PERIOD` 20,
  `RETEST_MAX_BARS` 15, `CONFIRMATION_MAX_BARS` 5, EMA 20 / 50 / 200.
- The spec warm-up requires 200 bars for the trend filter.

| Option | Covers | Size | Leakage |
|---|---|---|---|
| 20 sessions | the confirmation and retest tail only | 1,981 chars | none (bars ≤ D) |
| **60 sessions** | breakout → retest (≤ 15) → confirmation (≤ 5), plus the 20-bar volume-average window before the breakout | 5,941 chars | none |
| 120 sessions | more trend context | 11,881 chars | none |

**RECOMMENDATION: 60 completed sessions ending at D.** It is the smallest of the options that spans the strategy's
own setup-formation windows. The agent recomputes no indicators (the 200-bar EMA is not needed), and the choice
changes no strategy parameter.

Reproducibility comes from the bundle hash. Leakage is excluded by the contract (bars ≤ D only).

## 7. AI-OPEN-04 — advisory log

| Option | Fit |
|---|---|
| JSONL append file | simple, but an append is not the repo's atomic-write + content-hash pattern; partial lines need recovery rules |
| Existing database | none exists in the active product (a PostgreSQL install on the machine is not a project dependency) |
| **Write-once JSON file per attempt** | matches `paper/runner.py` (`runs/<D>.json`, `write_atomic`) and `execution/store.py` (tmp + fsync + `os.replace`, content hash, fail closed) |

**RECOMMENDATION:**
- Store one write-once JSON file per attempt, named by `attempt_id`, holding every audit field of the contract.
- Store owner reviews as separate write-once files that reference the `attempt_id`; nothing is ever edited.
- The location is supplied by the caller (no default, as with `ExecutionStore`), in a **private, gitignored**
  directory analogous to `paper_state/`.
- Bundles contain vendor data (§2), so the log must never be committed to this public repository.

## 8. AI-OPEN-05 — review surface

| Option | Status |
|---|---|
| Telegram bot | **excluded**: archived by decision D1 |
| Web UI | not justified for one owner and a handful of assessments a month |
| Structured report file | possible, but adds a second artifact to keep consistent |
| **CLI** | the existing pattern (`python -m paper.runner status / reveal`) |

**RECOMMENDATION:** a CLI that can:
- list attempts with their disposition;
- show one attempt (summary, findings, uncertainty, validation results);
- append a review entry (`ACKNOWLEDGED` / `DISMISSED` + note).

Output goes to the terminal only.

## 9. AI-OPEN-07

`FROZEN — AI Agent v1 cannot influence trading.`

## 10. Implementation readiness

**`BLOCKED_BY_OPEN_DECISION`**

AI-OPEN-08 is `UNKNOWN-PENDING-TERMS`. On the documents read, the exchange agreements prohibit furnishing market data,
including derived data, to any other person or entity, and whether a model provider counts as one is unresolved.
Every useful bundle contains market-data-derived values, so no compliant bundle can be specified until written
confirmation (§2.4 items 1–5) is obtained.

Items 01–06 have recommendations. They take effect only after AI-OPEN-08 clears and the owner approves an amendment
to the contract. Two of them need amendment text:
- the `NOT_EVALUATED_BUDGET` disposition;
- the concrete limits (§4.3).

Nothing is implemented regardless of this result.
