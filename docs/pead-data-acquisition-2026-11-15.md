# PEAD B1: historical EDGAR earnings-event data acquisition

| Field | Value |
|---|---|
| Date | 2026-11-15 |
| Decision | **DATASET-BLOCKED** (§14) |
| Raw snapshot | `data/oos_cache/edgar/edgar_A/` (gitignored, 908 MB, 3,772 files). Manifest SHA-256 `21b35ee421a184050c0454d019d89f3961958a52f090b6c9bcc3a94e6a08063d`, tree `9eb92ac0…118c` |
| Dataset | `artifacts/pead_events/edgar_A/`, `manifest.json` SHA-256 `34191e432614301d790f6ff7a6274ad4e3999d5f3efec163f2ca7dfe1c00fd6e` |
| Code | `acquisition/edgar/` (`contract`, `client`, `parse`, `collect`, `normalize`, `run`); `tests/test_edgar_acquisition.py` |
| Not done | No price data read or merged, no PEAD signal, no backtest, no surprise or estimate data, no universe change, no commit |

## 1. Objective

Build a frozen, auditable dataset of earnings-related SEC 8-K events for the frozen 25-ticker universe from
2016-01-01 to 2026-06-02. It resolves blocker B1 of `docs/pead-research-design-2026-11-15.md`, and only that
blocker. DATASET-READY would not mean PEAD is GO.

## 2. Scope

**In scope:**
- ticker → CIK mapping;
- SEC submissions (all pages overlapping the window);
- 8-K Item 2.02 candidates;
- filing index pages, primary 8-K documents and every EX-99.x exhibit;
- classification, release-time evidence, deduplication, provenance, validation and freeze.

**Out of scope:** everything listed under "Not done" above.

## 3. Source policy

- **Official SEC sources only:**
  - `https://www.sec.gov/files/company_tickers.json`;
  - `https://data.sec.gov/submissions/CIK##########.json` and its paged files;
  - `https://www.sec.gov/Archives/edgar/data/...` (filing index pages and documents).
- **Fair access:**
  - User-Agent `Trade research <owner email>` (owner decision 2026-11-15; stored only in code and the gitignored log);
  - at most 5 requests per second;
  - `Accept-Encoding: gzip`;
  - redirects never followed;
  - hosts other than `www.sec.gov` / `data.sec.gov` refused before any call.
- **Retries and failures:** 429/5xx/network errors retried at most 4 times; 401/403 stop the run.
- **Formats** were verified by a 3-request probe before coding:
  - `acceptanceDateTime` is UTC;
  - the index page "Accepted" is Eastern wall time;
  - the iXBRL primary document link has an `/ix?doc=` prefix.
- No third-party earnings API was used.

## 4. Universe

- `config/day_universe.py::FROZEN_DAY_UNIVERSE`, 25 tickers, unchanged.
- It is a **present-day, hindsight-selected list**. This dataset does not and cannot remove survivorship bias.
- **CIKs:**
  - each current CIK comes from `company_tickers.json`;
  - plus one predeclared predecessor from repository evidence: XOM 34088 (`config/earnings_calendar_sources.csv`).
  - No other predecessor was added.

## 5. Collection methodology

`python -m acquisition.edgar.run collect --snapshot data/oos_cache/edgar/edgar_A`

- **Raw store:** content-addressed and write-once. Each body is stored as `raw/<sha256>.bin` and made read-only.
- **Log:** an append-only `requests.jsonl` with URL, final status, SHA-256, byte count, every attempt and the UTC
  fetch time.
- **Resumable:** a logged 200 response whose body exists is not fetched again. A failed fetch is logged and retried on
  the next run; it is never treated as an absence.
- **Freezing:** the snapshot freezes only when every logged URL is 200. `status.json` and `manifest.json` are then
  written, and a frozen snapshot refuses further collection.
- **Execution history (FACT):**
  - The first run was stopped by the host for low memory after 1,292 requests, all 200, with no manifest.
  - A resumed run completed. 3,769 URLs in total, from 15:19:20 to 16:28:49 UTC on 2026-11-15.
  - 0 failed requests; 1 request needed one retry before succeeding.
- **Build:**
  `python -m acquisition.edgar.run build --snapshot data/oos_cache/edgar/edgar_A --expect-manifest-sha256 21b35ee4…`
  - Offline (sockets refused) and verified against the raw manifest. Each raw file name must equal its content hash.
  - Built twice in process; the outputs were byte-identical. Written once.

## 6. Event classification

**Candidates:** form `8-K`/`8-K/A`, `filingDate` within the window, and `2.02` in the submissions `items` field.

**`item_2_02_present`:** the text "Item 2.02" is found in the primary 8-K document.

**`event_type`:** from the first 4,000 characters of the EX-99 text, taken in sequence order:

| Value | Rule |
|---|---|
| `RESULTS` | a results term, a period term and a financial-metric term all occur (regular expressions in `acquisition/edgar/contract.py`) |
| `OTHER_2_02` | otherwise |
| `NO_EXHIBIT` | no EX-99.x exhibit |
| `UNCLASSIFIABLE` | the EX-99 text is empty |

The matched terms are stored for every row.

**Classification reliability (FACT and estimates; see §12):** this rule set is **not reliable**.
- **False negatives:** about 31 of the 86 `OTHER_2_02` rows read like results releases (XOM 23, JPM 5, JNJ 2,
  NFLX 1). Examples:
  - "EARNINGS RELEASE – 1Q18";
  - "JOHNSON & JOHNSON REPORTS 2019 FIRST-QUARTER RESULTS". Causes: the hyphenated "first-quarter" and the term
    "sales" are not in the term lists, and XOM's "earnings" is not a metric term.
- **False positives:** some Tesla "Vehicle Production & Deliveries" reports are classified `RESULTS` and kept as
  events. TSLA has 46 events against about 42 quarters.
- **Too many events:** 15 ticker-years have more than 4 events.
- These counts are heuristic upper and lower bounds, not verified figures.

## 7. Announcement-time methodology

| Status | Rule |
|---|---|
| `VERIFIED` (V1) | An explicit time with an ET zone and a dateline date in the first 600 characters of the first EX-99, not preceded within 80 characters by call / webcast / conference / meeting / broadcast / presentation, and consistent with `T_rel ≤ T_acc ≤ T_rel + 1 business day` |
| `INFERRED` (I1) | No V1; the dateline date equals the ET date of acceptance; that date is an XNYS session; acceptance was before that session's open. Under the stated assumption `T_rel ≤ T_acc` (an Item 2.02 8-K furnishes a release that is already public), the release was pre-open. Only a date and `PRE_OPEN` are stored; `announcement_datetime_et` stays empty |
| `UNKNOWN` (U0 / U1_TIME_INCONSISTENT) | Everything else. Acceptance time alone never sets the release time |

- Session classes use the XNYS calendar (`exchange_calendars`, early closes included).
- **Result (FACT):** of 1,012 events, **0 VERIFIED, 80 INFERRED** (KO 23, JNJ 22, XOM 12, WMT 10, PEP 6, others 7)
  and **932 UNKNOWN**.
- A dateline date was found for 660 of the 1,012 events.
- For 92% of events, this dataset cannot place the release relative to the session from release-time evidence. Only
  the acceptance time (an upper bound) is known.

## 8. Deduplication and amendment rules

The first matching rule wins, processing in order of acceptance time, then accession, then CIK:

1. `FETCH_FAILED`;
2. `DUP_ACCESSION` (the same accession already seen under another CIK);
3. `AMENDMENT` (`8-K/A` is never a new event);
4. `ITEM_202_NOT_IN_DOC`;
5. `NOT_RESULTS_<type>`;
6. `DUP_SAME_EVENT` (a `RESULTS` 8-K within 5 business days of the issuer's previous EVENT; the reason code names the
   kept accession);
7. `EVENT`.

Several EX-99 documents belong to one filing record.

**Result (FACT):**
- 1,100 candidates, all `8-K` (no `8-K/A` with Item 2.02 in the window). "Item 2.02" was present in all 1,100
  primary documents.
- 1,012 EVENT, 86 NOT_RESULTS, 2 DUP_SAME_EVENT:
  - GOOGL `0001652044-23-000041` → `…000034`;
  - INTC `0000050863-21-000009` → `0001193125-21-009142`.
- 0 DUP_ACCESSION, 0 AMENDMENT, 0 FETCH_FAILED.

## 9. Coverage

**Requested window:** 2016-01-01 → 2026-06-02. Event filing dates run from 2016-01-14 to 2026-05-28.

**Coverage check:** per ticker, across its CIKs: first filing ≤ window start, last filing ≥ window end, and any CIK
handover gap ≤ 31 days.

| Ticker | Result |
|---|---|
| 24 tickers | PASS |
| XOM | PASS. CIK 34088 covers 1994-03-04 → 2026-10-27; CIK 2115436 covers 2026-07-01 → 2026-11-12. There is no gap |
| **AVGO** | **FAIL.** CIK 1730168 (Broadcom Inc.) has filings only from **2018-02-06**. Its `formerNames` lists only "Broadcom Ltd" (2018-02-06 → 2018-03-09) and no earlier CIK. The 2016-01 → 2018-02 predecessor filer is not in repository evidence, so no predecessor was added (§4) |

Events per ticker: 41–44 for most tickers; JPM 37, AVGO 32, XOM 12, TSLA 46. No ticker has zero events.

## 10. Missingness

- **Failed requests:** 0. No filing is missing because of a network failure.
- **AVGO 2016-01 → 2018-02:** not collected. Coverage failure, not a valid absence.
- **Gaps longer than 120 days between events** (flags only; nothing filled):
  - JPM, five gaps of about 182 days, partly the misclassified 1Q18 / 3Q18 releases (§6);
  - XOM, many, partly misclassification;
  - JNJ 2019 (266 days); NFLX 2020; AMAT 2024;
  - COST and PEP: 124–139 days around fiscal-year reporting;
  - AVGO 2016 → 2018.
- **Not collected by design:** surprise or estimate data, point-in-time universe membership, delisted names.

## 11. Validation (`artifacts/pead_events/edgar_A/validation_report.json`)

| Hard check | Result |
|---|---|
| H1 all 25 tickers reported | PASS |
| H2 every ticker has a CIK | PASS |
| **H3 window coverage per ticker** | **FAIL (AVGO)** |
| H4 collection complete, 0 failed requests | PASS |
| H5 raw bodies match the manifest and their names | PASS |
| H6 no FETCH_FAILED filing | PASS |
| H7 acceptance (JSON UTC → ET) equals the index-page "Accepted" | PASS (0 mismatches of 1,100) |
| H8 rows valid: schema, enums, window | PASS (0 row errors) |
| H9 event accessions unique | PASS |
| H10 events have provenance (index URL, primary document and SHA-256) | PASS |

**Determinism:**
- The offline build is byte-identical across two in-process runs. This is enforced by `run.write_dataset`.
- A second full network collection (snapshot B) and its comparison were **not run** (see §12). The comparison tool
  `run compare` exists and is tested.

**Tests:** `tests/test_edgar_acquisition.py`, 10 tests with a fake SEC and no network. They cover:
- the client: User-Agent, allow-list, retry, 403, throttle;
- classification; the V1, I1 and U rules, including call-time exclusion;
- dedup and amendment determinism;
- malformed-row rejection;
- end-to-end collect → build with write-once and frozen-snapshot refusal;
- failed request → resume;
- missing-CIK and uncovered-window → BLOCKED.

Together with `test_rsi2`, `test_swf`, `test_day29`, `test_day30` and `test_v2mom_concentration_audit`: **104 passed**.

## 12. Limitations

- **Classification is unreliable** in both directions (§6). Using `events.csv` as-is would drop about 31 real
  results releases and keep at least about 4 deliveries reports. Its precision and recall are unmeasured.
- **Release timing is mostly unknown:** 0 VERIFIED and 80 INFERRED out of 1,012 events. Pre-open versus after-close
  placement, the core of PEAD's `s*`, is unsupported by release-time evidence for 92% of events.
- **AVGO 2016–2018** is missing (H3).
- **Hindsight universe:** the CIK mapping uses today's `company_tickers.json`; there is no point-in-time ticker
  history.
- **Second collection not run:** network re-collection determinism is undocumented beyond the 0-failure log. SEC may
  revise metadata between pulls. A second pull should be taken on the final snapshot after the blockers are
  resolved, to avoid twice the load on SEC for a dataset that will be rebuilt.
- **Raw snapshot is local:** the 908 MB snapshot is gitignored, like Stage R/H. The committed manifests pin it by hash,
  but it is not backed up by git.
- **Extra Item 2.02 filings:** some issuers furnish more than one per quarter (for example investor-day material or
  segment recasts, such as NFLX's regional reporting). These are classified, not removed.

## 13. Freeze / hash information

| Item | SHA-256 |
|---|---|
| Raw `manifest.json` | `21b35ee421a184050c0454d019d89f3961958a52f090b6c9bcc3a94e6a08063d` |
| Raw tree | `9eb92ac07a0fd00eb504307e5679c83f6d38695dcd5ba9419bd678ad9021118c` (3,772 files) |
| Dataset `manifest.json` | `34191e432614301d790f6ff7a6274ad4e3999d5f3efec163f2ca7dfe1c00fd6e` |

Per-file hashes of `events.csv`, `filings.csv`, `ticker_report.json`, `coverage_report.json`,
`validation_report.json` and `schema.md`, and the SHA-256 of every `acquisition/edgar/*.py` module, are listed in the
dataset manifest.

## 14. Decision

### **DATASET-BLOCKED**

| # | Blocker | Smallest resolution (owner decision) |
|---|---|---|
| D1 | AVGO 2016-01 → 2018-02 not covered (H3) | Authorize adding Broadcom's pre-2018 filer CIK(s) to `PREDECESSOR_CIKS`, identified from SEC records and recorded as evidence. **Or** accept AVGO from 2018-02-06 with the gap disclosed, which needs a written change to the coverage rule |
| D2 | Classification unreliable (about 31 false negatives, at least about 4 false positives) | Approve a versioned rule set v2 (for example hyphenated periods, `sales`/`earnings` metrics, a deliveries/production exclusion) **plus** a manual review log for every `OTHER_2_02` and every ticker-year with more than 4 events. Rebuild offline from the same raw snapshot. Rules are changed only by documented amendment; no price data is involved |
| D3 | Timing evidence weak (0 VERIFIED) | Not a dataset blocker, but it limits PEAD. Record it for the PEAD protocol: either use acceptance time as an upper bound with a two-session reaction window, or define an evidence tier (for example IR archives), which would be a new source decision |

**This is not a PEAD GO.** No performance claim is made.

## Final report

**What was checked:**
- the 25-ticker universe;
- SEC ticker→CIK data, submissions and pages for 26 CIKs;
- 1,100 filing index pages with their primary documents and EX-99.x exhibits;
- the acceptance-time cross-check;
- classification, timing and dedup rules;
- coverage, determinism and the freeze.

**What was collected:** 3,769 SEC responses (all 200), stored write-once and hash-pinned. The dataset holds 1,100
candidate rows (`filings.csv`) and 1,012 rows marked EVENT (`events.csv`).

**Evidence:** `validation_report.json`, `coverage_report.json` and `ticker_report.json` in
`artifacts/pead_events/edgar_A/`, and `status.json` and `requests.jsonl` in the raw snapshot.

**Event count:** 1,012 EVENT (classification caveats in §6).

**Coverage:** 24 of 25 tickers pass; AVGO fails for 2016-01 → 2018-02.

**Missingness:** no network-caused gaps. AVGO's pre-2018 filings are missing. Event gaps are flagged in §10.

**Failed requests:** 0 (1 succeeded after one retry). The first run was host-terminated (low memory), resumed and
completed.

**Validation results:** 9 of 10 hard checks pass; H3 fails.

**Acceptance criteria:**

| AC | Status | Note |
|---|---|---|
| AC1 every ticker in the processing report | PASS | |
| AC2 window coverage attempted | PASS | Attempted for all; AVGO incomplete |
| AC3 official SEC sources only | PASS | |
| AC4 provenance per event | PASS | |
| AC5 dedup and amendment policy deterministic and documented | PASS | |
| AC6 timing uncertainty explicit | PASS | |
| AC7 network failures not hidden | PASS | |
| AC8 no price data merged | PASS | |
| AC9 no PEAD backtest | PASS | |
| AC10 freeze manifest and hashes | PASS | |
| AC11 validation tests pass | PASS | 104 tests |
| AC12 rerun deterministic or documented | PASS (offline build) / **BLOCKED** (network rerun not done; §12) | |

**Limitations:** §12.

**Decision:** **DATASET-BLOCKED.**

**Next most important step:** owner decision on D1 and D2. Approve the AVGO predecessor CIK source and the v2
classification rules with a manual review log. Then rebuild offline from `edgar_A`, collecting only the added AVGO
CIK as a new snapshot, and take the second full collection for the determinism check.
