"""acquisition/edgar/collect.py: resumable, rate-limited collection of SEC bodies into a write-once raw snapshot.

Layout of a snapshot directory (under data/oos_cache/edgar/, gitignored):
- requests.jsonl  append-only log: one line per completed fetch (url, status, sha256, bytes, attempts, fetched_utc)
- raw/<sha256>.bin  bodies of status-200 responses, content-addressed, written once and made read-only
- status.json, manifest.json  written once when the run finishes; a snapshot with a manifest is frozen

Resume: a URL whose last log line has status 200 and whose body file exists is not fetched again. A failed fetch is
logged and retried on the next run; it is never treated as the absence of a filing. No price data is read.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import stat
from typing import Any, Callable

from acquisition.edgar import parse
from acquisition.edgar.client import EdgarClient
from acquisition.edgar.contract import (PREDECESSOR_CIKS, SUBMISSIONS_URL, TICKERS_URL, UNIVERSE, USER_AGENT,
                                        WINDOW_FIRST, WINDOW_LAST)
from acquisition.v2.reevaluate import hash_tree


class SnapshotFrozen(RuntimeError):
    pass


def _utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class Store:
    def __init__(self, snap: Path, client: EdgarClient | None, now: Callable[[], str] = _utc):
        self.snap, self.client, self.now = Path(snap), client, now
        if (self.snap / "manifest.json").exists():
            raise SnapshotFrozen(f"snapshot is frozen (manifest exists): {self.snap}")
        (self.snap / "raw").mkdir(parents=True, exist_ok=True)
        self.log_path = self.snap / "requests.jsonl"
        self.last: dict[str, dict[str, Any]] = {}
        if self.log_path.exists():
            for line in self.log_path.read_text(encoding="utf-8").splitlines():
                rec = json.loads(line)
                self.last[rec["url"]] = rec
        self.fetched_now = 0

    def body_path(self, sha: str) -> Path:
        return self.snap / "raw" / f"{sha}.bin"

    def get(self, url: str) -> bytes | None:
        rec = self.last.get(url)
        if rec and rec["status"] == 200 and self.body_path(rec["sha256"]).exists():
            return self.body_path(rec["sha256"]).read_bytes()
        if self.client is None:
            return None
        res = self.client.fetch(url)
        self.fetched_now += 1
        sha = None
        if res.status == 200 and res.body is not None:
            sha = hashlib.sha256(res.body).hexdigest()
            p = self.body_path(sha)
            if not p.exists():
                with open(p, "xb") as f:
                    f.write(res.body)
                os.chmod(p, stat.S_IREAD | stat.S_IRGRP | stat.S_IROTH)
        rec = {"url": url, "status": res.status, "sha256": sha, "bytes": len(res.body) if res.body else 0,
               "attempts": res.attempts, "fetched_utc": self.now()}
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, sort_keys=True) + "\n")
        self.last[url] = rec
        return res.body if res.status == 200 else None

    def failures(self) -> list[dict[str, Any]]:
        return sorted(({"url": u, "status": r["status"], "attempts": len(r["attempts"])}
                       for u, r in self.last.items() if r["status"] != 200), key=lambda x: x["url"])


def plan_ciks(tickers_js: dict) -> dict[str, list[int]]:
    """Current CIK from company_tickers.json plus predeclared predecessor CIKs; [] if the ticker is not listed."""
    cur = {v["ticker"]: int(v["cik_str"]) for v in tickers_js.values()}
    return {t: ([cur[t]] if t in cur else []) + [c for c in PREDECESSOR_CIKS.get(t, ()) if c != cur.get(t)]
            for t in UNIVERSE}


def collect(snap: Path, client: EdgarClient | None, log: Callable[[str], None] = print) -> dict[str, Any]:
    st = Store(snap, client)
    tick_body = st.get(TICKERS_URL)
    if tick_body is None:
        return _finish(st, "company_tickers.json unavailable")
    ciks = plan_ciks(parse.load_json(tick_body))
    candidates = []
    for t in UNIVERSE:
        for cik in ciks[t]:
            main = st.get(SUBMISSIONS_URL.format(name=f"CIK{cik:010d}.json"))
            if main is None:
                continue
            mjs = parse.load_json(main)
            bodies = [mjs]
            for spec in parse.page_specs(mjs):
                if parse.page_overlaps_window(spec):
                    page = st.get(SUBMISSIONS_URL.format(name=spec["name"]))
                    if page is not None:
                        bodies.append(parse.load_json(page))
            for js in bodies:
                candidates += [(cik, r) for r in parse.submissions_filings(js) if parse.is_candidate(r)]
        log(f"{t}: CIKs {ciks[t]}, candidates so far {len(candidates)}, fetched this run {st.fetched_now}")
    for cik, r in sorted({(c, r["accessionNumber"]): (c, r) for c, r in candidates}.values(),
                         key=lambda x: (x[0], x[1]["accessionNumber"])):
        idx = st.get(parse.index_url(cik, r["accessionNumber"]))
        if idx is None:
            continue
        primary, exhibits = parse.wanted_documents(parse.parse_index(idx), r["form"])
        for d in ([primary] if primary else []) + exhibits:
            st.get(d["url"])
    log(f"documents done; fetched this run {st.fetched_now}")
    return _finish(st, None)


def _finish(st: Store, abort: str | None) -> dict[str, Any]:
    fails = st.failures()
    status = {"complete": abort is None and not fails, "abort_reason": abort, "failures": fails,
              "urls_logged": len(st.last), "user_agent": USER_AGENT,
              "window": [WINDOW_FIRST.isoformat(), WINDOW_LAST.isoformat()], "finished_utc": st.now()}
    if status["complete"]:                                 # freeze only a complete collection
        p = st.snap / "status.json"
        p.write_bytes((json.dumps(status, indent=1, sort_keys=True) + "\n").encode())
        tree = hash_tree(st.snap)
        man = {"files_sha256": tree, "created_utc": st.now()}
        (st.snap / "manifest.json").write_bytes((json.dumps(man, indent=1, sort_keys=True) + "\n").encode())
        status["manifest_sha256"] = hashlib.sha256((st.snap / "manifest.json").read_bytes()).hexdigest()
    return status
