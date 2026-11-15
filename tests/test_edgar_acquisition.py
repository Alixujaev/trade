"""tests/test_edgar_acquisition.py: PEAD B1 EDGAR collector and offline build (acquisition/edgar), no network.

A fake SEC (dict of URL -> response) stands in for www.sec.gov / data.sec.gov. No live SEC access, no price data.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json

import pytest

from acquisition.edgar import client as ec
from acquisition.edgar import collect as co
from acquisition.edgar import normalize as nz
from acquisition.edgar import parse
from acquisition.edgar.contract import SUBMISSIONS_URL, TICKERS_URL, UNIVERSE, USER_AGENT
from acquisition.edgar.run import compare, write_dataset


class Resp:
    def __init__(self, status, body=b""):
        self.status_code, self.content, self.headers = status, body, {}


class FakeSec:
    def __init__(self, pages: dict[str, tuple[int, bytes]]):
        self.pages, self.calls, self.headers = dict(pages), [], []

    def __call__(self, url, headers=None, timeout=None, allow_redirects=True):
        self.calls.append(url)
        self.headers.append(headers)
        assert allow_redirects is False
        st, body = self.pages.get(url, (404, b""))
        return Resp(st, body)


def _client(fake):
    return ec.EdgarClient(get=fake, sleep=lambda s: None)


# ------------------------------------------------------------------ fixture SEC

CIK = {t: 1000 + i for i, t in enumerate(UNIVERSE)} | {"XOM": 2115436}
RESULTS_TXT = ("<html><body><p>CUPERTINO, California, May 1, 2024 4:05 p.m. ET -- Apple today announced financial "
               "results for its fiscal 2024 second quarter. The Company posted quarterly revenue of $90.8 billion and "
               "diluted earnings per share of $1.53.</p></body></html>")


def _subs(rows, files=()):
    keys = ("accessionNumber", "filingDate", "acceptanceDateTime", "form", "items", "primaryDocument")
    return {"name": "Fixture", "filings": {"recent": {k: [r[i] for r in rows] for i, k in enumerate(keys)},
                                           "files": list(files)}}


def _index(cik, acc, accepted_et, docs):
    trs = "".join(f'<tr><td scope="row">{i + 1}</td><td scope="row">{t}</td><td scope="row"><a href="'
                  f'{"/ix?doc=" if i == 0 else ""}/Archives/edgar/data/{cik}/{acc.replace("-", "")}/{n}">{n}</a></td>'
                  f'<td scope="row">{t}</td><td scope="row">100</td></tr>' for i, (n, t) in enumerate(docs))
    return (f'<div class="infoHead">Accepted</div>\n<div class="info">{accepted_et}</div>'
            f'<table><tr><th>Seq</th></tr>{trs}</table>').encode()


def sec_pages(events=True, drop=None):
    """25 tickers; AAPL has two results 8-Ks (one duplicate within 5 business days), one 8-K/A and one deliveries 8-K;
    XOM has an old CIK (34088) and a new one (2115436)."""
    pages = {TICKERS_URL: (200, json.dumps({str(i): {"cik_str": CIK[t], "ticker": t, "title": t}
                                            for i, t in enumerate(UNIVERSE)}).encode())}
    span = [("0000000000-15-000001", "2015-12-01", "2015-12-01T15:00:00.000Z", "10-Q", "", "q.htm"),
            ("0000000000-26-000009", "2026-06-30", "2026-06-30T15:00:00.000Z", "10-Q", "", "q.htm")]
    for t in UNIVERSE:
        rows = list(span)
        if t == "XOM":
            rows = [span[1]]
            pages[SUBMISSIONS_URL.format(name="CIK0000034088.json")] = (
                200, json.dumps(_subs([span[0], ("0000034088-26-000001", "2026-01-05", "2026-01-05T15:00:00.000Z",
                                                 "10-K", "", "k.htm")])).encode())
            rows = [("0002115436-26-000001", "2026-01-20", "2026-01-20T15:00:00.000Z", "8-K", "8.01", "x.htm"), span[1]]
        if t == "AAPL" and events:
            ev = [("0000320193-24-000001", "2024-05-01", "2024-05-01T20:10:00.000Z", "8-K", "2.02,9.01", "a.htm"),
                  ("0000320193-24-000002", "2024-05-03", "2024-05-03T20:10:00.000Z", "8-K", "2.02", "a.htm"),
                  ("0000320193-24-000003", "2024-05-06", "2024-05-06T20:10:00.000Z", "8-K/A", "2.02", "a.htm"),
                  ("0000320193-25-000004", "2025-01-03", "2025-01-03T12:00:00.000Z", "8-K", "2.02", "a.htm")]
            rows += ev
            for acc, fd, iso, form, _, _ in ev:
                acc_et = datetime.strptime(iso, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc).astimezone(nz.ET)
                pages[parse.index_url(CIK[t], acc)] = (200, _index(CIK[t], acc, acc_et.strftime("%Y-%m-%d %H:%M:%S"),
                                                                    [("a.htm", form), ("ex99.htm", "EX-99.1")]))
                base = f"https://www.sec.gov/Archives/edgar/data/{CIK[t]}/{acc.replace('-', '')}/"
                pages[base + "a.htm"] = (200, b"<p>Item 2.02 Results of Operations and Financial Condition.</p>")
                txt = RESULTS_TXT if not acc.startswith("0000320193-25") else \
                    b"<p>January 3, 2025 -- Second quarter vehicle deliveries reached 400,000 units.</p>"
                pages[base + "ex99.htm"] = (200, txt.encode() if isinstance(txt, str) else txt)
        pages[SUBMISSIONS_URL.format(name=f"CIK{CIK[t]:010d}.json")] = (200, json.dumps(_subs(rows)).encode())
    if drop:
        pages[drop] = (503, b"")
    return pages


# ------------------------------------------------------------------ client

def test_client_user_agent_allow_list_retry_and_fatal():
    fake = FakeSec({"https://data.sec.gov/x": (200, b"ok")})
    c = _client(fake)
    assert c.fetch("https://data.sec.gov/x").body == b"ok"
    assert fake.headers[0]["User-Agent"] == USER_AGENT
    with pytest.raises(ec.EdgarGuardError):
        c.fetch("https://example.com/x")
    with pytest.raises(ec.EdgarGuardError):
        c.fetch("http://www.sec.gov/x")
    seq = iter([Resp(503), Resp(200, b"y")])
    r = ec.EdgarClient(get=lambda *a, **k: next(seq), sleep=lambda s: None).fetch("https://www.sec.gov/y")
    assert r.status == 200 and len(r.attempts) == 2
    with pytest.raises(ec.EdgarFatal):
        ec.EdgarClient(get=lambda *a, **k: Resp(403), sleep=lambda s: None).fetch("https://www.sec.gov/z")
    r = ec.EdgarClient(get=lambda *a, **k: Resp(503), sleep=lambda s: None).fetch("https://www.sec.gov/z")
    assert r.status is None and len(r.attempts) == 4


def test_client_throttle_waits_between_requests():
    sleeps, now = [], [0.0]
    c = ec.EdgarClient(get=lambda *a, **k: Resp(200, b""), sleep=sleeps.append, clock=lambda: now[0])
    c.fetch("https://www.sec.gov/a")
    c.fetch("https://www.sec.gov/b")
    assert sleeps == [pytest.approx(0.2)]


# ------------------------------------------------------------------ pure rules

def test_classification():
    t = parse.html_to_text(RESULTS_TXT.encode())
    assert nz.classify(t)[0] == "RESULTS"
    assert nz.classify("Second quarter vehicle deliveries reached 400,000 units.")[0] == "OTHER_2_02"
    assert nz.classify("The company reaffirms its guidance for fiscal 2024.")[0] == "OTHER_2_02"
    assert nz.classify("   ")[0] == "UNCLASSIFIABLE"


def _acc(s):
    return datetime.fromisoformat(s).astimezone(timezone.utc)


def test_timing_rules():
    cal = nz._calendar()
    v = nz.timing(parse.html_to_text(RESULTS_TXT.encode()), _acc("2024-05-01T16:10:00-04:00"), cal)
    assert (v["announcement_datetime_status"], v["session_class"], v["timing_rule"]) == ("VERIFIED", "POST_CLOSE", "V1")
    assert v["announcement_datetime_et"] == "2024-05-01T16:05:00-04:00"
    call = "SAN JOSE, May 1, 2024 -- The company will host a conference call at 4:05 p.m. ET to discuss results."
    u = nz.timing(call, _acc("2024-05-01T16:10:00-04:00"), cal)
    assert u["announcement_datetime_status"] == "UNKNOWN" and u["dateline_date"] == "2024-05-01"
    i = nz.timing("NEW YORK, May 1, 2024 -- results", _acc("2024-05-01T07:00:00-04:00"), cal)
    assert (i["announcement_datetime_status"], i["session_class"], i["timing_rule"]) == ("INFERRED", "PRE_OPEN", "I1")
    assert i["announcement_datetime_et"] == ""
    late = nz.timing("May 1, 2024 9:00 a.m. ET results", _acc("2024-05-01T08:00:00-04:00"), cal)
    assert late["timing_rule"] != "V1"                      # release after acceptance is inconsistent
    assert nz.timing("no dateline here", _acc("2024-05-04T10:00:00-04:00"), cal)["announcement_datetime_status"] == "UNKNOWN"


def _row(acc, fd, utc, form="8-K", et="RESULTS", item=True, failed=False):
    return {"accession_number": acc, "filing_date": fd, "_acc_utc": utc, "form": form, "event_type": et,
            "item_2_02_present": item, "_fetch_failed": failed, "cik": 1}


def test_dedup_rules_deterministic():
    rows = [_row("A3", "2024-05-06", "2024-05-06T20", form="8-K/A"), _row("A2", "2024-05-03", "2024-05-03T20"),
            _row("A1", "2024-05-01", "2024-05-01T20"), _row("A4", "2024-08-01", "2024-08-01T20"),
            _row("A5", "2024-08-02", "2024-08-02T20", et="OTHER_2_02"), _row("A6", "2024-09-01", "2024-09-01T20", item=False),
            _row("A7", "2024-10-01", "2024-10-01T20", failed=True), _row("A1", "2024-05-01", "2024-05-01T20")]
    nz.assign_dedup(rows)
    got = {(r["accession_number"], r["dedup_status"], r["reason_code"]) for r in rows}
    assert ("A1", "EVENT", "EVENT") in got and ("A1", "DUP_ACCESSION", "DUP_ACCESSION") in got
    assert ("A2", "DUP_SAME_EVENT", "DUP_OF_A1") in got and ("A3", "AMENDMENT", "AMENDMENT_NEVER_NEW_EVENT") in got
    assert ("A4", "EVENT", "EVENT") in got and ("A5", "NOT_RESULTS", "NOT_RESULTS_OTHER_2_02") in got
    assert ("A6", "ITEM_202_NOT_IN_DOC", "ITEM_202_NOT_IN_DOC") in got and ("A7", "FETCH_FAILED", "FETCH_FAILED") in got
    rows2 = list(reversed(rows))
    nz.assign_dedup(rows2)
    assert {(r["accession_number"], r["dedup_status"]) for r in rows2} == {(a, s) for a, s, _ in got}


def test_validate_row_rejects_malformed():
    good = {k: "" for k in nz.EVENT_COLUMNS} | {"ticker": "AAPL", "form": "8-K", "filing_date": "2024-05-01",
                                                "event_type": "RESULTS", "announcement_datetime_status": "UNKNOWN",
                                                "session_class": "UNKNOWN", "dedup_status": "NOT_RESULTS"}
    assert nz.validate_row(good) == []
    assert "filing_date outside window" in nz.validate_row(good | {"filing_date": "2026-06-03"})
    assert "announcement_datetime_status" in nz.validate_row(good | {"announcement_datetime_status": "MAYBE"})
    assert "ticker" in nz.validate_row(good | {"ticker": "ZZZZ"})
    assert "event without provenance" in nz.validate_row(good | {"dedup_status": "EVENT"})
    assert "datetime without VERIFIED" in nz.validate_row(good | {"announcement_datetime_et": "2024-05-01T16:05:00-04:00"})
    bad = dict(good)
    del bad["cik"]
    assert nz.validate_row(bad) == ["missing cik"]


# ------------------------------------------------------------------ end to end (fake SEC)

def test_collect_build_end_to_end_and_determinism(tmp_path):
    fake = FakeSec(sec_pages())
    snap = tmp_path / "edgar_A"
    st = co.collect(snap, _client(fake), log=lambda m: None)
    assert st["complete"] and st["failures"] == []
    out, files = write_dataset(snap, st["manifest_sha256"], out_root=tmp_path / "ds")
    v = json.loads(files["validation_report.json"])
    assert v["decision"] == "DATASET-READY", v
    events = files["events.csv"].decode().splitlines()
    assert len(events) == 2                                   # header + 1 AAPL results event
    ev = dict(zip(nz.EVENT_COLUMNS, events[1].split(",")))
    assert ev["accession_number"] == "0000320193-24-000001" and ev["announcement_datetime_status"] == "VERIFIED"
    assert v["counts"]["by_dedup_status"] == {"AMENDMENT": 1, "DUP_SAME_EVENT": 1, "EVENT": 1, "NOT_RESULTS": 1}
    assert json.loads(files["coverage_report.json"])["tickers"]["XOM"]["coverage_ok"]
    with pytest.raises(SystemExit):
        write_dataset(snap, st["manifest_sha256"], out_root=tmp_path / "ds")      # write-once
    with pytest.raises(co.SnapshotFrozen):
        co.collect(snap, _client(fake), log=lambda m: None)                       # frozen snapshot is never extended
    st2 = co.collect(tmp_path / "edgar_B", _client(FakeSec(sec_pages())), log=lambda m: None)
    cmp = compare(snap, tmp_path / "edgar_B")
    assert cmp["differing_bodies"] == [] and cmp["only_in_a"] == [] and st2["complete"]


def test_failed_request_is_not_an_absence_and_resume_completes(tmp_path):
    pages = sec_pages()
    target = next(u for u in pages if u.endswith("000032019324000001/ex99.htm"))
    fake = FakeSec(sec_pages(drop=target))
    snap = tmp_path / "edgar_R"
    st = co.collect(snap, _client(fake), log=lambda m: None)
    assert not st["complete"] and [f["url"] for f in st["failures"]] == [target]
    assert not (snap / "manifest.json").exists()
    n_before = len(fake.calls)
    fake2 = FakeSec(pages)
    st2 = co.collect(snap, _client(fake2), log=lambda m: None)                    # resume
    assert st2["complete"] and fake2.calls == [target]                            # only the failed URL is refetched
    assert n_before > 1


def test_missing_cik_blocks_the_dataset(tmp_path):
    pages = sec_pages(events=False)
    tick = json.loads(pages[TICKERS_URL][1])
    tick = {k: v for k, v in tick.items() if v["ticker"] != "KO"}
    pages[TICKERS_URL] = (200, json.dumps(tick).encode())
    st = co.collect(tmp_path / "edgar_K", _client(FakeSec(pages)), log=lambda m: None)
    assert st["complete"]                                                          # every request succeeded...
    _, files = write_dataset(tmp_path / "edgar_K", st["manifest_sha256"], out_root=tmp_path / "ds")
    v = json.loads(files["validation_report.json"])
    assert v["decision"] == "DATASET-BLOCKED" and not v["hard_checks"]["H2_every_ticker_has_cik"]   # ...but KO has no CIK


def test_uncovered_window_blocks_the_dataset(tmp_path):
    pages = sec_pages(events=False)
    url = SUBMISSIONS_URL.format(name=f"CIK{CIK['KO']:010d}.json")
    pages[url] = (200, json.dumps(_subs([("0000000000-18-000001", "2018-01-02", "2018-01-02T15:00:00.000Z", "10-Q",
                                          "", "q.htm"), ("0000000000-26-000009", "2026-06-30",
                                                         "2026-06-30T15:00:00.000Z", "10-Q", "", "q.htm")])).encode())
    st = co.collect(tmp_path / "edgar_U", _client(FakeSec(pages)), log=lambda m: None)
    _, files = write_dataset(tmp_path / "edgar_U", st["manifest_sha256"], out_root=tmp_path / "ds")
    v = json.loads(files["validation_report.json"])
    assert v["decision"] == "DATASET-BLOCKED" and not v["hard_checks"]["H3_coverage_window_per_ticker"]
