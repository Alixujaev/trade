# PEAD B1 EDGAR event dataset: schema

`filings.csv` holds every 8-K / 8-K/A in the window whose submissions `items` list 2.02 (one row per CIK and
accession). `events.csv` holds the rows with `dedup_status = EVENT`. Same columns in both.

| Column | Meaning |
|---|---|
| ticker | Frozen-universe ticker (`config/day_universe.py`) |
| cik | SEC CIK the filing is listed under |
| accession_number | EDGAR accession |
| form | `8-K` or `8-K/A` |
| filing_date | EDGAR filing date (submissions JSON) |
| acceptance_datetime_et | EDGAR acceptance time, converted from the submissions UTC value to America/New_York; cross-checked against the index page "Accepted" (ET) |
| item_2_02_present | `Item 2.02` found in the primary 8-K document text |
| event_type | RESULTS / OTHER_2_02 / NO_EXHIBIT / UNCLASSIFIABLE (empty if a fetch failed) |
| dateline_date | Date found in the EX-99 dateline region (evidence only) |
| announcement_date | Release date for VERIFIED and INFERRED rows; empty otherwise |
| announcement_datetime_et | Release time, VERIFIED rows only |
| announcement_datetime_status | VERIFIED / INFERRED / UNKNOWN |
| timing_rule | V1 (explicit ET time), I1 (pre-open inference), U0 (no evidence), U1_TIME_INCONSISTENT |
| session_class | PRE_OPEN / INTRADAY / POST_CLOSE / NON_SESSION / UNKNOWN (XNYS calendar, early closes included) |
| dedup_status | EVENT / DUP_SAME_EVENT / AMENDMENT / DUP_ACCESSION / NOT_RESULTS / ITEM_202_NOT_IN_DOC / FETCH_FAILED |
| reason_code | Audit code; `DUP_OF_<accession>` names the kept event |
| index_url, primary_doc_url, exhibit_urls | SEC sources (`;`-separated for exhibits, in sequence order) |
| primary_doc_sha256, exhibit_sha256s | SHA-256 of the stored bodies in the raw snapshot |
| classification_terms | JSON of the matched results / period / metric terms |
| collection_timestamp_utc | When the filing index was fetched |
| raw_snapshot_id | Raw snapshot directory under `data/oos_cache/edgar/` |
