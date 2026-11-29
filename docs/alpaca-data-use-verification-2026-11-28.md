# Alpaca Market Data — Data-Use Verification Record (recorded 2026-11-28)

> Documentation only. No code, contract, strategy, execution, or broker artefact is changed by this record.
> This file records the facts listed in §2 and nothing more. It is not legal advice and adds no permission beyond
> what §2 states.

## 1. Provenance

| Item | Value |
|---|---|
| Recorded in repository | 2026-11-28 |
| Source evidence | **Written Alpaca Support response supplied by the project owner. The original response is not currently stored in the repository.** |
| Facts recorded | Only the facts present in that written response, as listed in §2 (audit item **R3**) |
| Counterparty | Alpaca Support. Alpaca is the market-data provider for the evidence and the proposed live path (Market Data v2, `feed="sip"`, 1Day bars; see `docs/ai-agent-v1-open-decisions-2026-11-26.md` §2.1 R1) |
| Date of the response | **NOT RECORDED** |
| Support channel | **NOT RECORDED** |
| Ticket / reference number | **NOT RECORDED** |
| Account identifiers | **NOT RECORDED.** Do not add them to this public repository |
| Plan / subscriber status | **NOT RECORDED** (see also open-decisions R9) |
| Licence identifiers | **NOT RECORDED** |
| Original artefact stored in repository | **No.** The repository is public (open-decisions R8). The original belongs in the owner's private vault |

## 2. Verified facts

These are the only facts this record covers. Each one applies **only within the scope in F4–F6**.

| ID | Verified fact |
|---|---|
| F1 | Alpaca raw market data may stay in the **private backend / data layer**. |
| F2 | Raw OHLCV, quotes, trades and equivalent underlying market data **must not** be sent to an external AI provider. |
| F3 | Derived outputs may be sent to an external AI provider **only when they cannot be used to reconstruct the underlying raw market data**. |
| F4 | Scope: **personal / non-commercial** use. |
| F5 | Under the verified scope there is **no redistribution, no external display, and no commercial third-party offering**. |
| F6 | Within those boundaries (F1–F5), **no additional commercial agreement or market-data redistribution licence was required**. |

## 3. What this record does NOT establish

- It does **not** permit sending raw bars, quotes or trades to any external party (F2 forbids it).
- It does **not** say that any particular derived field is non-reconstructive. That is an engineering decision for
  the project: see `docs/ai-agent-v1.1-non-reversibility-policy-draft-2026-11-28.md` (R4; owner decisions Q1–Q7
  approved 2026-11-28).
- It does **not** cover professional, commercial, multi-user, display or redistribution use. Any change of scope
  makes F6 invalid until it is verified again.
- It does **not** cover the Akinda licence (Sharia verdicts; open-decisions R6, item 4) or the AI provider's data
  handling (open-decisions §3.2, item 5). Those stay open.
- It does **not** interpret the exchange agreements quoted in open-decisions §2.3 (NYSE §1/§5/§11,
  Nasdaq §1/§1(a)). It records Alpaca's confirmation within the scope stated above.

## 4. Effect on existing repository items (read-only; nothing amended here)

| Item | Effect of this record |
|---|---|
| `docs/ai-agent-v1-open-decisions-2026-11-26.md` AI-OPEN-08, Alpaca part (§2.4 "Before any implementation", item 1) | Answered **within the F1–F6 scope**: raw data may not go out; only non-reconstructive derived data may. AI-OPEN-08 as a whole is **not closed** (Akinda and provider items remain) |
| Frozen contract `docs/specs/ai-agent-v1-contract.{json,md}` §4 `daily_bars`; `execution_record` (signal, stop, target prices) | **Conflicts with F2** (audit R1). The v1 contract is not modified here; resolving the conflict needs an owner-approved v1.1 amendment that supersedes AI-OPEN-03 (audit R2) |
| `docs/shariah/AAOIFI_MVP_DECISIONS.md:31,120` and `docs/shariah/AAOIFI_DATA_PROVIDER_ASSESSMENT.md:33,57` ("the Alpaca permission question needs written confirmation") | Those questions concern using Alpaca prices **privately** for Sharia ratio calculation. F1 bears on that, but this record does not update those files; the owner decides whether the checklist item is satisfied |

## 5. Owner follow-ups

1. Put the original written Alpaca Support response in the private vault. Optionally add its date and channel to
   §1 here, but not account identifiers.
2. Verify again if the use stops being personal / non-commercial, or before any display, redistribution or
   third-party offering.
