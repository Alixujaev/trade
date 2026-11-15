"""acquisition/edgar/parse.py: pure parsers for stored SEC bodies (no network, no price data)."""

from __future__ import annotations

import html
import json
import re
from typing import Any

from acquisition.edgar.contract import ARCHIVES_URL, WINDOW_FIRST, WINDOW_LAST

_FIELDS = ("accessionNumber", "filingDate", "acceptanceDateTime", "form", "items", "primaryDocument")
_ROW = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S | re.I)
_CELL = re.compile(r"<td[^>]*>(.*?)</td>", re.S | re.I)
_HREF = re.compile(r'href="([^"]+)"', re.I)
_ACCEPTED = re.compile(r"Accepted</div>\s*<div[^>]*>\s*([0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2})\s*<", re.I)
_TAG = re.compile(r"<[^>]+>")
_DROP = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.S | re.I)
_WS = re.compile(r"\s+")


def submissions_filings(js: dict) -> list[dict[str, Any]]:
    """Filing rows from a main submissions JSON (filings.recent) or a paged file (arrays at top level)."""
    arrs = js["filings"]["recent"] if "filings" in js else js
    n = len(arrs["accessionNumber"])
    for k in _FIELDS:
        if len(arrs.get(k, [])) != n:
            raise ValueError(f"submissions array {k!r} has length {len(arrs.get(k, []))} != {n}")
    return [{k: arrs[k][i] for k in _FIELDS} for i in range(n)]


def page_specs(main_js: dict) -> list[dict[str, str]]:
    return [{"name": f["name"], "filingFrom": f["filingFrom"], "filingTo": f["filingTo"]}
            for f in main_js["filings"].get("files", [])]


def page_overlaps_window(spec: dict[str, str]) -> bool:
    return spec["filingFrom"] <= WINDOW_LAST.isoformat() and spec["filingTo"] >= WINDOW_FIRST.isoformat()


def is_candidate(row: dict[str, Any]) -> bool:
    d = row["filingDate"]
    return (row["form"] in ("8-K", "8-K/A") and WINDOW_FIRST.isoformat() <= d <= WINDOW_LAST.isoformat()
            and "2.02" in [x.strip() for x in str(row["items"]).split(",")])


def index_url(cik: int, accession: str) -> str:
    return ARCHIVES_URL.format(cik=cik, acc_nodash=accession.replace("-", ""), doc=f"{accession}-index.htm")


def parse_index(body: bytes) -> dict[str, Any]:
    text = body.decode("utf-8", "replace")
    m = _ACCEPTED.search(text)
    docs = []
    for row in _ROW.findall(text):
        cells = _CELL.findall(row)
        if len(cells) < 4:
            continue
        href = _HREF.search(cells[2])
        if not href:
            continue
        path = href.group(1)
        if path.startswith("/ix?doc="):
            path = path[len("/ix?doc="):]
        if not path.startswith("/Archives/edgar/data/"):
            raise ValueError(f"unexpected document link {path!r}")
        docs.append({"seq": _clean(cells[0]), "description": _clean(cells[1]), "document": _clean(_TAG.sub("", cells[2])).split(" ")[0],
                     "type": _clean(cells[3]), "url": "https://www.sec.gov" + path})
    return {"accepted_et": m.group(1) if m else None, "documents": docs}


def wanted_documents(index: dict[str, Any], form: str) -> tuple[dict | None, list[dict]]:
    primary = next((d for d in index["documents"] if d["type"] == form), None)
    exhibits = [d for d in index["documents"] if d["type"].upper().startswith("EX-99")]
    return primary, exhibits


def html_to_text(body: bytes) -> str:
    t = _DROP.sub(" ", body.decode("utf-8", "replace"))
    t = _TAG.sub(" ", t)
    return _WS.sub(" ", html.unescape(t).replace("\xa0", " ")).strip()


def load_json(body: bytes) -> Any:
    return json.loads(body.decode("utf-8"))


def _clean(s: str) -> str:
    return _WS.sub(" ", html.unescape(_TAG.sub("", s))).strip()

