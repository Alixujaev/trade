"""Count 8-K Item 2.02 filings for the 25-ticker universe, 2016-01-01..2026-06-02. Offline only.

Reads the cached SEC submissions JSON in data/oos_cache/edgar/edgar_A (read-only cache reader: no network).
Writes artifacts/pead_events/item202_count/{events.csv,summary.json}. No prices, no document parsing, no dedup
beyond exact (CIK, accession) duplicates.
"""

from __future__ import annotations

import csv
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from acquisition.edgar import parse  # noqa: E402
from acquisition.edgar.collect import plan_ciks  # noqa: E402
from acquisition.edgar.contract import (SUBMISSIONS_URL, TICKERS_URL, UNIVERSE, WINDOW_FIRST,  # noqa: E402
                                        WINDOW_LAST)

SNAP = ROOT / "data" / "oos_cache" / "edgar" / "edgar_A"
OUT = ROOT / "artifacts" / "pead_events" / "item202_count"


class CacheReader:
    """Read-only view of a (possibly frozen) snapshot: last logged status-200 body per URL. Never fetches."""

    def __init__(self, snap: Path):
        self.snap, self.last, self.fetched_now = snap, {}, 0
        for line in (snap / "requests.jsonl").read_text(encoding="utf-8").splitlines():
            rec = json.loads(line)
            self.last[rec["url"]] = rec

    def get(self, url: str) -> bytes | None:
        rec = self.last.get(url)
        if not rec or rec["status"] != 200:
            return None
        p = self.snap / "raw" / f"{rec['sha256']}.bin"
        return p.read_bytes() if p.exists() else None


def main() -> int:
    st = CacheReader(SNAP)
    missing: list[str] = []
    body = st.get(TICKERS_URL)
    if body is None:
        print("company_tickers.json not in cache", file=sys.stderr)
        return 1
    ciks = plan_ciks(parse.load_json(body))
    events: dict[tuple[int, str], dict] = {}
    for t in UNIVERSE:
        if not ciks[t]:
            missing.append(f"{t}: no CIK in company_tickers.json")
        for cik in ciks[t]:
            url = SUBMISSIONS_URL.format(name=f"CIK{cik:010d}.json")
            main_body = st.get(url)
            if main_body is None:
                missing.append(url)
                continue
            mjs = parse.load_json(main_body)
            bodies = [mjs]
            for spec in parse.page_specs(mjs):
                if parse.page_overlaps_window(spec):
                    purl = SUBMISSIONS_URL.format(name=spec["name"])
                    pb = st.get(purl)
                    if pb is None:
                        missing.append(purl)
                    else:
                        bodies.append(parse.load_json(pb))
            for js in bodies:
                for r in parse.submissions_filings(js):
                    if parse.is_candidate(r):
                        events.setdefault((cik, r["accessionNumber"]), {
                            "ticker": t, "cik": cik, "accession": r["accessionNumber"], "form": r["form"],
                            "filing_date": r["filingDate"], "acceptance_datetime": r["acceptanceDateTime"],
                            "item_202_present": True})
    assert st.fetched_now == 0
    rows = sorted(events.values(), key=lambda e: (e["ticker"], e["filing_date"], e["accession"]))
    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / "events.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    per = {}
    for t in UNIVERSE:
        tr = [e for e in rows if e["ticker"] == t]
        forms = Counter(e["form"] for e in tr)
        per[t] = {"ciks": ciks[t], "events": len(tr), "8-K": forms["8-K"], "8-K/A": forms["8-K/A"],
                  "first": tr[0]["filing_date"] if tr else None, "last": tr[-1]["filing_date"] if tr else None}
    flags = {t: p for t, p in per.items()
             if p["events"] < 30 or not p["first"] or p["first"] > "2016-06-30" or p["last"] < "2026-01-01"}
    dates = sorted(e["filing_date"] for e in rows)
    summary = {"window": [WINDOW_FIRST.isoformat(), WINDOW_LAST.isoformat()], "source_snapshot": SNAP.name,
               "total_events": len(rows), "total_8k": sum(p["8-K"] for p in per.values()),
               "total_8ka": sum(p["8-K/A"] for p in per.values()), "earliest": dates[0], "latest": dates[-1],
               "per_ticker": per, "coverage_flags": sorted(flags), "missing_or_failed": missing,
               "network_requests": st.fetched_now}
    (OUT / "summary.json").write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "per_ticker"}, indent=1))
    for t, p in per.items():
        print(f"{t:6} {p['events']:3}  8-K {p['8-K']:3}  8-K/A {p['8-K/A']:2}  {p['first']} .. {p['last']}  CIK {p['ciks']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
