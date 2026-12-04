# Alpaca Market Data — Data-Use Evidence Reconciliation (recorded 2026-11-29)

> Documentation only. No code, contract, test, strategy, execution or broker artefact is changed by this record.
> It does **not** decide whether R5 should be revised. It is the single evidence trail for that later decision.
> The historical record `docs/alpaca-data-use-verification-2026-11-28.md` is **not modified**. It is preserved as the
> repository's record of the earlier response. For the use case in §2, it is superseded by the controlling guidance in §2.2.
> Not legal advice. This record adds no permission beyond what it records.

## Status

```text
R5: FROZEN
R6: FROZEN
O-1: DEFERRED
Alpaca raw-data permission for this specific use case: RESOLVED — PERMITTED UNDER STATED CONDITIONS
                                                       PERMITTED ONLY WHILE ALL APPROVED CONDITIONS REMAIN TRUE (§5)
Provider-specific compliance: NOT VERIFIED
Q1–Q6: PROJECT SECURITY / DATA-EGRESS POLICY (unchanged; R5 frozen)
Q7: UNRESOLVED / LICENCE VERIFICATION REQUIRED
```

Status history: on 2026-11-29 this record first set the conflict (§4) to
`UNRESOLVED — REQUIRES PROVENANCE/CONTEXT RECONCILIATION`. Later the same day, the controlling follow-up response
(§2.2) closed it.

## Labels

| Label | Meaning |
|---|---|
| **REPOSITORY RECORD** | Already recorded in this repository (file named) |
| **EXTERNAL EVIDENCE — USER-PROVIDED ALPACA SUPPORT CONFIRMATION** | Supplied by the project owner. The original is not in the repository and has not been independently checked |
| **… — CONTROLLING GUIDANCE** | The same, where Alpaca Support itself states that the response controls for this use case |
| **VERIFIED** | Checked against a source available to the repository |
| **NOT PROVIDED** | Metadata that was not supplied |
| **NOT VERIFIED** | Supplied or claimed, but not checked |

## 1. Historical repository record (older evidence; preserved)

Source: `docs/alpaca-data-use-verification-2026-11-28.md` (REPOSITORY RECORD; committed in `e2562da`; unchanged).

| Item | As recorded there |
|---|---|
| Source evidence | "Written Alpaca Support response supplied by the project owner. The original response is not currently stored in the repository." |
| Date of the response | NOT RECORDED |
| Support channel | NOT RECORDED |
| Ticket / reference number | NOT RECORDED |
| Plan / subscriber status | NOT RECORDED |
| Original artefact in repository | No |

Recorded facts (verbatim from that file, §2):

| ID | Recorded fact |
|---|---|
| F1 | Alpaca raw market data may stay in the **private backend / data layer**. |
| F2 | Raw OHLCV, quotes, trades and equivalent underlying market data **must not** be sent to an external AI provider. |
| F3 | Derived outputs may be sent to an external AI provider **only when they cannot be used to reconstruct the underlying raw market data**. |
| F4 | Scope: **personal / non-commercial** use. |
| F5 | Under the verified scope there is **no redistribution, no external display, and no commercial third-party offering**. |
| F6 | Within those boundaries (F1–F5), **no additional commercial agreement or market-data redistribution licence was required**. |

## 2. Newer evidence

### 2.1 First newer response (N1–N6)

**EXTERNAL EVIDENCE — USER-PROVIDED ALPACA SUPPORT CONFIRMATION.** A summary of conclusions supplied by the project
owner on 2026-11-29. It is not the original text.

| Item | Value |
|---|---|
| Date of the response | NOT PROVIDED |
| Support channel / ticket / agent | NOT PROVIDED |
| Original wording | NOT PROVIDED (summary only) |
| Original artefact in repository | No (owner's private vault) |
| Independently verified | NOT VERIFIED |

Stated conditions: single user; non-commercial; an individual Alpaca market-data entitlement; a private backend
calling an external AI provider API; automated processing / analysis on the user's behalf; no display to others, no
resale, no redistribution.

| ID | Conclusion (as supplied) |
|---|---|
| N1 | Private, single-user, non-commercial processing is permitted under the stated conditions |
| N2 | Raw market data may be sent to an external AI provider for automated processing / analysis |
| N3 | No redistribution, display or resale |
| N4 | Model training on raw data requires training-disabled / opt-out / zero-training API terms |
| N5 | Historical and real-time data are included where the user's entitlement covers them |
| N6 | A private backend → AI provider architecture is permitted under the stated conditions |

### 2.2 Follow-up response (C1–C12): controlling guidance

**EXTERNAL EVIDENCE — USER-PROVIDED ALPACA SUPPORT CONFIRMATION — CONTROLLING GUIDANCE.** Supplied by the project
owner on 2026-11-29 as a follow-up that addresses the conflict in §4 directly. Only the one sentence below was
supplied as a quotation; everything else is a summary of the supplied response.

| Item | Value |
|---|---|
| Date of the response | NOT PROVIDED |
| Support channel / ticket / agent | NOT PROVIDED |
| Full original wording | NOT PROVIDED (one quoted sentence + summary) |
| Original artefact in repository | No (owner's private vault) |
| Independently verified | NOT VERIFIED beyond the supplied response |

Quoted sentence (as supplied): **"the more recent interpretation is the controlling guidance for your specific use
case."**

| ID | Content (as supplied; not expanded) |
|---|---|
| C1 | Scope: an individual, non-commercial Basic / Algo Trader Plus entitlement |
| C2 | Raw Alpaca market data may be transmitted from a private backend to an external AI provider API |
| C3 | Historical and real-time market data are included |
| C4 | OHLCV, trades, quotes / bid-ask, snapshots and timestamps are included where entitled |
| C5 | The external AI provider may act as a private processing service when accessed only through the user's private backend |
| C6 | The provider must not receive Alpaca credentials or query Alpaca directly |
| C7 | No display, sharing, resale or redistribution |
| C8 | Raw market data may be sent only under API terms / settings with no-training / opt-out / zero-training treatment |
| C9 | Limited transient processing, operational logging and automated abuse / security monitoring are permitted under the provider's applicable API / enterprise terms |
| C10 | No additional market-data redistribution / commercial licence is required while the workflow stays strictly personal, single-user and non-commercial |
| C11 | Commercial or multi-user expansion changes the licensing situation |
| C12 | The earlier prohibition was a general baseline for standard third-party sharing or consumer-facing AI tools where data may be retained for training or exposed externally |

## 3. Verified vs unverified

| Statement | Status |
|---|---|
| The older record exists in the repository with the content in §1 | **VERIFIED** (file read 2026-11-29) |
| The content of each Alpaca response (§1, §2.1, §2.2) matches the actual reply | NOT VERIFIED (no original stored) |
| Date, channel, ticket of any response | NOT PROVIDED / NOT RECORDED |
| The owner's plan and subscriber status match C1 | NOT VERIFIED (open-decisions R9) |
| Any AI provider's terms meet C8 (no-training / opt-out / zero-training) | **NOT VERIFIED** |
| Any AI provider's logging, abuse-monitoring and retention terms fall within C9 | **NOT VERIFIED** |
| How the exchange agreements quoted in open-decisions §2.3 apply | NOT VERIFIED. Alpaca's controlling guidance (C10) is recorded; the agreements are not separately interpreted |

## 4. Conflict: resolved

**Previous conflict.**
- F2: raw market data must not be sent externally (to an external AI provider).
- F3: only non-reconstructive derived data may be sent.
- N2: raw market data may be sent to an external AI provider for automated processing.

F2/F3 and N2 contradicted each other.

**Controlling clarification (§2.2).** The newer Alpaca Support response states that it is "the controlling guidance
for your specific use case" (quoted). It explains that the earlier prohibition was a general baseline for standard
third-party sharing or consumer-facing AI tools where data may be retained for training or exposed externally (C12).

For the private, single-user, non-commercial backend → external AI API processing architecture, F2 and F3 therefore
do not apply, provided the conditions in §5 are maintained.

```text
F2/N2 conflict: RESOLVED (controlling guidance, §2.2)
Alpaca raw-data permission for this specific use case: RESOLVED — PERMITTED UNDER STATED CONDITIONS
```

F2/F3 stay preserved as the historical record of the earlier, general-baseline response. They are not deleted or
rewritten, and they still describe the general case (standard third-party sharing, consumer-facing AI tools) that
C12 refers to.

## 5. Conditions: permitted only while all remain true

**This is not a general permission.** Raw market data may **not** be sent to just any AI provider. The permission is:

```text
PERMITTED ONLY WHILE ALL APPROVED CONDITIONS REMAIN TRUE
```

| # | Condition | Source |
|---|---|---|
| K1 | An active individual Alpaca market-data entitlement (Basic / Algo Trader Plus), covering the data sent | C1, C3, C4 |
| K2 | Personal / non-commercial use | C1, C10 |
| K3 | Single user | C10 |
| K4 | Data flows only from the private backend; the provider is reached only through it | C2, C5 |
| K5 | No display, sharing, resale or redistribution | C7 |
| K6 | The provider never receives Alpaca credentials | C6 |
| K7 | The provider cannot query Alpaca directly | C6 |
| K8 | Raw data is sent only under provider API terms / settings that meet the no-training / opt-out / zero-training condition | C8 |
| K9 | Provider-side logging and abuse / security monitoring stay within the limited, transient treatment that the provider's applicable API / enterprise terms describe | C9 |

If any condition stops being true, the permission does not apply. **Commercial or multi-user expansion requires a
new licensing review** (C11).

## 6. Implications for R5 / Q1–Q7

Nothing in R5 or R6 is changed by this record. `ai_agent/egress.py`, its tests and the R5 contract hash are
unchanged.

### Q1–Q6

**They are NOT Alpaca requirements for this use case.** They are:

`PROJECT SECURITY / DATA-EGRESS POLICY`

- They were the project's engineering rules for meeting F3 ("non-reconstructive"); see
  `docs/ai-agent-v1.1-non-reversibility-policy-draft-2026-11-28.md` §1–§6 and the R5 contract §2.1.
- For this use case F3 is no longer an Alpaca restriction (§4), so Alpaca licensing no longer underpins them.
- Their security rationale is still valid on its own, independent of Alpaca licensing:
  - provider-side retention (T10);
  - recovery of the project's private derived levels: zone, stop, target (T1, T2, T6);
  - sequential accumulation (T5);
  - timestamp correlation (T7);
  - exclusion of account and broker data.
- The project may keep them voluntarily. They are not weakened or deleted here.

```text
Alpaca licensing restriction: REMOVED AS THE BASIS FOR Q1–Q6
Project security restriction: STILL VALID
R5 implementation:           UNCHANGED / FROZEN
```

The R5 contract and the non-reversibility policy still cite F2/F3 as their basis. Those frozen texts are not edited;
for this use case this record supersedes that citation as the licensing basis.

### Q7

**Kept separate. Status: `UNRESOLVED / LICENCE VERIFICATION REQUIRED`.**
- Q7 concerns Sharia / Akinda-derived data. Its basis is the Akinda licence (`docs/shariah/AKINDA_PROVIDER_DECISION.md`:
  no redistribution of raw response data; a commercial licence is required for "partner integration").
- The Alpaca clarification does not address Akinda data and does not affect Q7.

## 7. Provider terms

Alpaca has confirmed (C8, C9) that raw-data transmission requires a provider / API arrangement with no-training /
opt-out / zero-training treatment. Logging and abuse monitoring must stay within the provider's applicable terms.

```text
Provider-specific compliance: NOT VERIFIED
```

- No provider has been selected (v1 AI-OPEN-01 is a recommendation only).
- This record does not claim that Anthropic or any other provider meets C8 / C9. The repository's only provider
  notes (Anthropic, read 2026-11-26, open-decisions §3.2) were marked for re-verification. They are not evidence of
  compliance with C8 / C9.

## 8. Privacy

This record stores only a conclusions summary and one supplied quoted sentence. It holds no email text, headers,
signatures, agent identity, contact details, account identifiers, credentials or unrelated correspondence. The
originals of all three responses belong in the owner's private vault, not in this public repository
(open-decisions R8).
