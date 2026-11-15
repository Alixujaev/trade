"""acquisition/edgar/normalize.py: offline build of the PEAD B1 event dataset from a frozen raw EDGAR snapshot.

Pure and deterministic: reads only the snapshot (verified against its manifest), never the network or price data.
Rules (documented in docs/pead-data-acquisition-2026-11-15.md):
- candidate: form 8-K or 8-K/A, filingDate in the window, "2.02" in the submissions `items`
- event_type from the first CLASSIFY_CHARS of the EX-99 text: RESULTS iff a results term, a period term and a
  financial-metric term all occur; OTHER_2_02 otherwise; NO_EXHIBIT without EX-99; UNCLASSIFIABLE if EX-99 text empty
- announcement time: VERIFIED (explicit ET time + dateline date in the first DATELINE_CHARS, not a call/webcast time,
  consistent with acceptance), INFERRED (rule I1: dateline date == acceptance ET date, a session day, acceptance before
  the open => pre-open release under T_rel <= T_acc), UNKNOWN otherwise. Acceptance alone never sets the time.
- dedup: FETCH_FAILED > DUP_ACCESSION > AMENDMENT > ITEM_202_NOT_IN_DOC > NOT_RESULTS > DUP_SAME_EVENT (a RESULTS
  8-K within DEDUP_BUSINESS_DAYS of the issuer's previous EVENT) > EVENT
"""

from __future__ import annotations

import csv
from datetime import date, datetime, time, timedelta, timezone
import hashlib
import io
import json
from pathlib import Path
import re
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np

from acquisition.edgar import parse
from acquisition.edgar.collect import plan_ciks
from acquisition.edgar.contract import (CIK_HANDOVER_MAX_GAP_DAYS, CLASSIFY_CHARS, DATELINE_CHARS, DEDUP_BUSINESS_DAYS,
                                        DEDUP_STATUS, EVENT_TYPES, MONTHS, RE_DATELINE_DATE, RE_ET_TIME, RE_METRIC,
                                        RE_PERIOD, RE_RESULTS, SESSION_CLASSES, SUBMISSIONS_URL, TICKERS_URL,
                                        TIMING_STATUS, UNIVERSE, WINDOW_FIRST, WINDOW_LAST)
from acquisition.v2.reevaluate import verify_snapshot

ET = ZoneInfo("America/New_York")
EVENT_COLUMNS = ("ticker", "cik", "accession_number", "form", "filing_date", "acceptance_datetime_et",
                 "item_2_02_present", "event_type", "dateline_date", "announcement_date", "announcement_datetime_et",
                 "announcement_datetime_status", "timing_rule", "session_class", "dedup_status", "reason_code",
                 "index_url", "primary_doc_url", "primary_doc_sha256", "exhibit_urls", "exhibit_sha256s",
                 "classification_terms", "collection_timestamp_utc", "raw_snapshot_id")
_ITEM = re.compile(r"item\s*2\.02", re.I)
_CALL_CONTEXT = re.compile(r"(call|webcast|conference|meeting|broadcast|presentation)", re.I)


class BuildError(RuntimeError):
    pass


# ------------------------------------------------------------------ pure rules

def classify(ex_text: str) -> tuple[str, dict[str, list[str]]]:
    if not ex_text.strip():
        return "UNCLASSIFIABLE", {}
    lead = ex_text[:CLASSIFY_CHARS].lower()
    terms = {"results": sorted({m.group(0) for m in RE_RESULTS.finditer(lead)}),
             "period": sorted({m.group(0) for m in RE_PERIOD.finditer(lead)}),
             "metric": sorted({m.group(0) for m in RE_METRIC.finditer(lead)})}
    return ("RESULTS" if all(terms.values()) else "OTHER_2_02"), terms


def _dateline(region: str) -> date | None:
    m = RE_DATELINE_DATE.search(region)
    if not m:
        return None
    try:
        return date(int(m.group(3)), MONTHS[m.group(1)], int(m.group(2)))
    except ValueError:
        return None


def _release_time(region: str) -> time | None:
    for m in RE_ET_TIME.finditer(region):
        if _CALL_CONTEXT.search(region[max(0, m.start() - 80): m.start()]):
            continue                                    # a call/webcast time, not the release time
        h, mi = int(m.group(1)), int(m.group(2))
        pm = m.group(3).replace(".", "").replace(" ", "").startswith("p")
        if not (1 <= h <= 12 and 0 <= mi <= 59):
            continue
        return time((h % 12) + (12 if pm else 0), mi)
    return None


def session_class(t: datetime, cal) -> str:
    d = t.date()
    if not cal.is_session(d.isoformat()):
        return "NON_SESSION"
    op, cl = cal.session_open(d.isoformat()).to_pydatetime(), cal.session_close(d.isoformat()).to_pydatetime()
    return "PRE_OPEN" if t < op else "POST_CLOSE" if t >= cl else "INTRADAY"


def timing(ex_text: str, t_acc: datetime, cal) -> dict[str, Any]:
    """t_acc: timezone-aware acceptance time. Returns status, dates, session class and the rule applied."""
    region = ex_text[:DATELINE_CHARS].lower()
    d, tm = _dateline(region), _release_time(region)
    out = {"dateline_date": d.isoformat() if d else "", "announcement_date": "", "announcement_datetime_et": "",
           "announcement_datetime_status": "UNKNOWN", "session_class": "UNKNOWN", "timing_rule": "U0"}
    acc_et = t_acc.astimezone(ET)
    if d and tm:
        t_rel = datetime.combine(d, tm, ET)
        if t_rel <= acc_et and acc_et - t_rel <= timedelta(days=4) and np.busday_count(d, acc_et.date()) <= 1:
            return out | {"announcement_date": d.isoformat(), "announcement_datetime_et": t_rel.isoformat(),
                          "announcement_datetime_status": "VERIFIED", "session_class": session_class(t_rel, cal),
                          "timing_rule": "V1"}
        out["timing_rule"] = "U1_TIME_INCONSISTENT"
    if d and d == acc_et.date() and cal.is_session(d.isoformat()) and \
            t_acc < cal.session_open(d.isoformat()).to_pydatetime():
        return out | {"announcement_date": d.isoformat(), "announcement_datetime_status": "INFERRED",
                      "session_class": "PRE_OPEN", "timing_rule": "I1"}
    return out


def assign_dedup(rows: list[dict[str, Any]]) -> None:
    """In place; rows of one ticker. Order: acceptance time, then accession."""
    seen_acc: set[str] = set()
    last_event: dict[str, Any] | None = None
    for r in sorted(rows, key=lambda x: (x["_acc_utc"], x["accession_number"], x["cik"])):
        if r["_fetch_failed"]:
            r["dedup_status"], r["reason_code"] = "FETCH_FAILED", "FETCH_FAILED"
        elif r["accession_number"] in seen_acc:
            r["dedup_status"], r["reason_code"] = "DUP_ACCESSION", "DUP_ACCESSION"
        elif r["form"] == "8-K/A":
            r["dedup_status"], r["reason_code"] = "AMENDMENT", "AMENDMENT_NEVER_NEW_EVENT"
        elif not r["item_2_02_present"]:
            r["dedup_status"], r["reason_code"] = "ITEM_202_NOT_IN_DOC", "ITEM_202_NOT_IN_DOC"
        elif r["event_type"] != "RESULTS":
            r["dedup_status"], r["reason_code"] = "NOT_RESULTS", f"NOT_RESULTS_{r['event_type']}"
        elif last_event is not None and np.busday_count(date.fromisoformat(last_event["filing_date"]),
                                                        date.fromisoformat(r["filing_date"])) <= DEDUP_BUSINESS_DAYS:
            r["dedup_status"], r["reason_code"] = "DUP_SAME_EVENT", f"DUP_OF_{last_event['accession_number']}"
        else:
            r["dedup_status"], r["reason_code"] = "EVENT", "EVENT"
            last_event = r
        seen_acc.add(r["accession_number"])


def validate_row(r: dict[str, Any]) -> list[str]:
    errs = []
    for k in EVENT_COLUMNS:
        if k not in r:
            errs.append(f"missing {k}")
    if errs:
        return errs
    if r["event_type"] not in EVENT_TYPES and r["event_type"] != "":
        errs.append("event_type")
    if r["announcement_datetime_status"] not in TIMING_STATUS:
        errs.append("announcement_datetime_status")
    if r["session_class"] not in SESSION_CLASSES:
        errs.append("session_class")
    if r["dedup_status"] not in DEDUP_STATUS:
        errs.append("dedup_status")
    if r["form"] not in ("8-K", "8-K/A"):
        errs.append("form")
    if not (WINDOW_FIRST.isoformat() <= r["filing_date"] <= WINDOW_LAST.isoformat()):
        errs.append("filing_date outside window")
    if r["ticker"] not in UNIVERSE:
        errs.append("ticker")
    if r["dedup_status"] == "EVENT" and not (r["index_url"] and r["primary_doc_url"] and r["primary_doc_sha256"]):
        errs.append("event without provenance")
    if r["announcement_datetime_status"] == "VERIFIED" and not r["announcement_datetime_et"]:
        errs.append("VERIFIED without datetime")
    if r["announcement_datetime_status"] != "VERIFIED" and r["announcement_datetime_et"]:
        errs.append("datetime without VERIFIED")
    return errs


# ------------------------------------------------------------------ build

class Snapshot:
    def __init__(self, snap: Path, expect_manifest_sha256: str):
        self.snap = Path(snap)
        self.pre = verify_snapshot(self.snap, expect_manifest_sha256)
        for name, h in self.pre["files"].items():
            if name.startswith("raw/") and name != f"raw/{h}.bin":
                raise BuildError(f"raw body name does not match its content hash: {name}")
        self.status = json.loads((self.snap / "status.json").read_text(encoding="utf-8"))
        self.last: dict[str, dict[str, Any]] = {}
        for line in (self.snap / "requests.jsonl").read_text(encoding="utf-8").splitlines():
            rec = json.loads(line)
            self.last[rec["url"]] = rec

    def body(self, url: str) -> bytes | None:
        rec = self.last.get(url)
        if not rec or rec["status"] != 200:
            return None
        return (self.snap / "raw" / f"{rec['sha256']}.bin").read_bytes()

    def sha(self, url: str) -> str:
        rec = self.last.get(url)
        return rec["sha256"] if rec and rec["status"] == 200 else ""

    def fetched(self, url: str) -> str:
        rec = self.last.get(url)
        return rec["fetched_utc"] if rec else ""


def _calendar():
    import exchange_calendars as xcals
    return xcals.get_calendar("XNYS", start="2015-12-01", end="2026-12-31")


def build(snap_dir: Path, expect_manifest_sha256: str) -> dict[str, Any]:
    snap = Snapshot(snap_dir, expect_manifest_sha256)
    snap_id = snap.snap.name
    cal = _calendar()
    tick = snap.body(TICKERS_URL)
    if tick is None:
        raise BuildError("company_tickers.json missing from the snapshot")
    ciks = plan_ciks(parse.load_json(tick))
    rows: list[dict[str, Any]] = []
    tickers: dict[str, Any] = {}
    for t in UNIVERSE:
        rep: dict[str, Any] = {"ciks": ciks[t], "cik_source": "company_tickers.json" + (
            " + predeclared predecessor" if len(ciks[t]) > 1 else ""), "failures": [], "per_cik": {}}
        if not ciks[t]:
            rep["failures"].append("CIK_NOT_FOUND")
        trows: list[dict[str, Any]] = []
        for cik in ciks[t]:
            main_url = SUBMISSIONS_URL.format(name=f"CIK{cik:010d}.json")
            mb = snap.body(main_url)
            if mb is None:
                rep["failures"].append(f"SUBMISSIONS_FAILED {main_url}")
                continue
            mjs = parse.load_json(mb)
            filings = parse.submissions_filings(mjs)
            firsts = [f["filingDate"] for f in filings] + [s["filingFrom"] for s in parse.page_specs(mjs)]
            pages = []
            for spec in parse.page_specs(mjs):
                if parse.page_overlaps_window(spec):
                    url = SUBMISSIONS_URL.format(name=spec["name"])
                    pb = snap.body(url)
                    pages.append({"name": spec["name"], "from": spec["filingFrom"], "to": spec["filingTo"],
                                  "fetched": pb is not None})
                    if pb is None:
                        rep["failures"].append(f"PAGE_FAILED {url}")
                    else:
                        filings += parse.submissions_filings(parse.load_json(pb))
            dates = [f["filingDate"] for f in filings]
            rep["per_cik"][str(cik)] = {"name": mjs.get("name"), "first_filing": min(firsts + dates),
                                        "last_filing": max(dates), "pages_in_window": pages,
                                        "filings_seen": len(filings)}
            for f in filings:
                if parse.is_candidate(f):
                    trows.append(_filing_row(snap, snap_id, cal, t, cik, f))
        rep.update(_coverage(rep))
        assign_dedup(trows)
        rep["counts"] = _counts(trows)
        tickers[t] = rep
        rows += trows
    rows.sort(key=lambda r: (r["ticker"], r["_acc_utc"], r["accession_number"], r["cik"]))
    return {"rows": rows, "tickers": tickers, "snapshot": snap, "snap_id": snap_id}


def _filing_row(snap: Snapshot, snap_id: str, cal, ticker: str, cik: int, f: dict[str, Any]) -> dict[str, Any]:
    acc = f["accessionNumber"]
    idx_url = parse.index_url(cik, acc)
    acc_utc = datetime.strptime(f["acceptanceDateTime"], "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)
    r: dict[str, Any] = {"ticker": ticker, "cik": cik, "accession_number": acc, "form": f["form"],
                         "filing_date": f["filingDate"], "acceptance_datetime_et": acc_utc.astimezone(ET).isoformat(),
                         "item_2_02_present": False, "event_type": "", "dateline_date": "", "announcement_date": "",
                         "announcement_datetime_et": "", "announcement_datetime_status": "UNKNOWN",
                         "timing_rule": "U0", "session_class": "UNKNOWN", "dedup_status": "", "reason_code": "",
                         "index_url": idx_url, "primary_doc_url": "", "primary_doc_sha256": "", "exhibit_urls": "",
                         "exhibit_sha256s": "", "classification_terms": "", "collection_timestamp_utc":
                         snap.fetched(idx_url), "raw_snapshot_id": snap_id,
                         "_acc_utc": acc_utc.isoformat(), "_fetch_failed": False, "_acceptance_match": None}
    ib = snap.body(idx_url)
    if ib is None:
        r["_fetch_failed"] = True
        return r
    idx = parse.parse_index(ib)
    r["_acceptance_match"] = idx["accepted_et"] == acc_utc.astimezone(ET).strftime("%Y-%m-%d %H:%M:%S")
    primary, exhibits = parse.wanted_documents(idx, f["form"])
    pb = snap.body(primary["url"]) if primary else None
    if pb is None:
        r["_fetch_failed"] = True
        return r
    r["primary_doc_url"], r["primary_doc_sha256"] = primary["url"], snap.sha(primary["url"])
    r["item_2_02_present"] = bool(_ITEM.search(parse.html_to_text(pb)))
    exhibits = sorted(exhibits, key=lambda d: (int(d["seq"]) if d["seq"].isdigit() else 10 ** 6, d["url"]))
    texts = []
    for d in exhibits:
        eb = snap.body(d["url"])
        if eb is None:
            r["_fetch_failed"] = True
            return r
        texts.append(parse.html_to_text(eb))
    r["exhibit_urls"] = ";".join(d["url"] for d in exhibits)
    r["exhibit_sha256s"] = ";".join(snap.sha(d["url"]) for d in exhibits)
    if not exhibits:
        r["event_type"] = "NO_EXHIBIT"
        return r
    r["event_type"], terms = classify(" ".join(texts))
    r["classification_terms"] = json.dumps(terms, sort_keys=True)
    r.update(timing(texts[0], acc_utc, cal))
    return r


def _coverage(rep: dict[str, Any]) -> dict[str, Any]:
    if not rep["per_cik"] or rep["failures"]:
        return {"coverage_ok": False, "coverage_reason": "failures" if rep["failures"] else "no CIK data"}
    spans = sorted((v["first_filing"], v["last_filing"]) for v in rep["per_cik"].values())
    gaps = []
    for (a1, b1), (a2, b2) in zip(spans, spans[1:]):
        gap = (date.fromisoformat(a2) - date.fromisoformat(b1)).days
        if gap > CIK_HANDOVER_MAX_GAP_DAYS:
            gaps.append({"from": b1, "to": a2, "days": gap})
    ok = spans[0][0] <= WINDOW_FIRST.isoformat() and max(b for _, b in spans) >= WINDOW_LAST.isoformat() and not gaps
    return {"coverage_ok": ok, "coverage_span": [spans[0][0], max(b for _, b in spans)], "coverage_gaps": gaps,
            "coverage_reason": "ok" if ok else "span or handover gap"}


def _counts(rows: list[dict[str, Any]]) -> dict[str, Any]:
    c: dict[str, Any] = {"candidates_8k_item_202": len(rows), "by_dedup_status": {}, "by_event_type": {},
                         "events_by_timing_status": {}}
    for r in rows:
        c["by_dedup_status"][r["dedup_status"]] = c["by_dedup_status"].get(r["dedup_status"], 0) + 1
        c["by_event_type"][r["event_type"] or "(none)"] = c["by_event_type"].get(r["event_type"] or "(none)", 0) + 1
        if r["dedup_status"] == "EVENT":
            s = r["announcement_datetime_status"]
            c["events_by_timing_status"][s] = c["events_by_timing_status"].get(s, 0) + 1
    return c


# ------------------------------------------------------------------ outputs

def render(result: dict[str, Any], code_sha: dict[str, str]) -> dict[str, bytes]:
    rows, tickers, snap = result["rows"], result["tickers"], result["snapshot"]
    events = [r for r in rows if r["dedup_status"] == "EVENT"]
    flags = _sanity_flags(events)
    row_errors = {f"{r['ticker']}:{r['accession_number']}:{r['cik']}": e for r in rows if (e := validate_row(r))}
    ev_acc = [r["accession_number"] for r in events]
    hard = {
        "H1_all_25_tickers_reported": sorted(tickers) == list(UNIVERSE),
        "H2_every_ticker_has_cik": all(t["ciks"] for t in tickers.values()),
        "H3_coverage_window_per_ticker": all(t["coverage_ok"] for t in tickers.values()),
        "H4_collection_complete_no_failed_requests": bool(snap.status.get("complete")) and not snap.status.get("failures"),
        "H5_raw_bodies_match_manifest_and_names": True,             # enforced by Snapshot(); a mismatch raises
        "H6_no_fetch_failed_filings": not any(r["dedup_status"] == "FETCH_FAILED" for r in rows),
        "H7_acceptance_json_equals_index_page": all(r["_acceptance_match"] for r in rows if r["_acceptance_match"] is not None),
        "H8_rows_valid_schema_enums_window": not row_errors,
        "H9_events_unique_accession": len(ev_acc) == len(set(ev_acc)),
        "H10_events_have_provenance": all(r["primary_doc_sha256"] and r["index_url"] for r in events),
    }
    counts = {"candidates_8k_item_202": len(rows), "events": len(events),
              "by_dedup_status": _tally(rows, "dedup_status"), "by_event_type": _tally(rows, "event_type"),
              "events_by_timing_status": _tally(events, "announcement_datetime_status"),
              "events_by_session_class": _tally(events, "session_class"),
              "events_by_timing_rule": _tally(events, "timing_rule"),
              "acceptance_mismatches": sum(1 for r in rows if r["_acceptance_match"] is False),
              "failed_requests": len(snap.status.get("failures", []))}
    validation = {"hard_checks": hard, "all_hard_checks_pass": all(hard.values()), "row_errors": row_errors,
                  "counts": counts, "sanity_flags": flags,
                  "decision": "DATASET-READY" if all(hard.values()) else "DATASET-BLOCKED"}
    coverage = {t: {k: v for k, v in rep.items() if k != "counts"} for t, rep in tickers.items()}
    out = {
        "events.csv": _csv(events),
        "filings.csv": _csv(rows),
        "ticker_report.json": _json(tickers),
        "coverage_report.json": _json({"window": [WINDOW_FIRST.isoformat(), WINDOW_LAST.isoformat()], "tickers": coverage}),
        "validation_report.json": _json(validation),
        "schema.md": SCHEMA_MD.encode("utf-8"),
    }
    manifest = {"files_sha256": {k: hashlib.sha256(v).hexdigest() for k, v in sorted(out.items())},
                "raw_snapshot": {"id": result["snap_id"], "manifest_sha256": snap.pre["manifest_sha256"],
                                 "tree_sha256": snap.pre["tree_sha256"], "file_count": snap.pre["file_count"]},
                "code_sha256": code_sha, "decision": validation["decision"],
                "note": "built offline from the frozen raw snapshot; no price data read; no PEAD signal computed"}
    out["manifest.json"] = _json(manifest)
    return out


def _tally(rows: list[dict[str, Any]], key: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for r in rows:
        out[r[key] or "(none)"] = out.get(r[key] or "(none)", 0) + 1
    return dict(sorted(out.items()))


def _sanity_flags(events: list[dict[str, Any]]) -> dict[str, Any]:
    per_year: dict[str, int] = {}
    gaps = []
    by_t: dict[str, list[str]] = {}
    for r in events:
        per_year[f"{r['ticker']}:{r['filing_date'][:4]}"] = per_year.get(f"{r['ticker']}:{r['filing_date'][:4]}", 0) + 1
        by_t.setdefault(r["ticker"], []).append(r["filing_date"])
    for t, ds in sorted(by_t.items()):
        seq = [WINDOW_FIRST.isoformat()] + sorted(ds) + [WINDOW_LAST.isoformat()]
        for a, b in zip(seq, seq[1:]):
            gap = (date.fromisoformat(b) - date.fromisoformat(a)).days
            if gap > 120:
                gaps.append({"ticker": t, "from": a, "to": b, "days": gap})
    return {"ticker_years_with_more_than_4_events": {k: v for k, v in sorted(per_year.items()) if v > 4},
            "gaps_over_120_days": gaps,
            "tickers_without_events": sorted(set(UNIVERSE) - set(by_t)),
            "note": "flags only; nothing is filled or removed because of a flag"}


def _csv(rows: list[dict[str, Any]]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(EVENT_COLUMNS)
    for r in rows:
        w.writerow(["true" if r[k] is True else "false" if r[k] is False else r[k] for k in EVENT_COLUMNS])
    return buf.getvalue().encode("utf-8")


def _json(obj: Any) -> bytes:
    return (json.dumps(obj, indent=1, sort_keys=True, default=str) + "\n").encode("utf-8")


SCHEMA_MD = """# PEAD B1 EDGAR event dataset: schema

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
"""
