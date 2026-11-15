"""acquisition/edgar/contract.py: pinned SEC EDGAR contract for the PEAD B1 earnings-event dataset.

Official SEC sources only (fair-access policy: descriptive User-Agent with contact, <= 10 requests/second):
- https://www.sec.gov/files/company_tickers.json            current ticker -> CIK
- https://data.sec.gov/submissions/CIK##########.json      filing history (+ paged files[] for older filings)
- https://www.sec.gov/Archives/edgar/data/<cik>/<acc>/...   filing index page and filing documents

Formats verified by a 3-request probe on 2026-11-15: submissions `acceptanceDateTime` is UTC ("...T21:30:23.000Z");
the filing index page shows "Accepted" as Eastern wall time ("2026-11-02 16:30:23"); index rows are
Seq / Description / Document / Type / Size, and the iXBRL primary document link is prefixed with "/ix?doc=".
"""

from __future__ import annotations

from datetime import date
import os
import re
from typing import Final

from acquisition.contract import ROOT_DIR
from config.day_universe import FROZEN_DAY_UNIVERSE

# SEC requires a contact in the User-Agent. It is read from the environment so that no personal address is committed;
# set SEC_USER_AGENT (e.g. "Trade research <contact email>") before any `collect` run.
USER_AGENT: Final[str] = os.environ.get("SEC_USER_AGENT", "Trade research (SEC_USER_AGENT not set)")
ALLOWED_HOSTS: Final[frozenset[str]] = frozenset({"www.sec.gov", "data.sec.gov"})
TICKERS_URL: Final[str] = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL: Final[str] = "https://data.sec.gov/submissions/{name}"
ARCHIVES_URL: Final[str] = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc_nodash}/{doc}"

MIN_INTERVAL_S: Final[float] = 0.2                   # 5 requests/second, half the SEC limit
TIMEOUT_S: Final[float] = 30.0
RETRY_STATUSES: Final[frozenset[int]] = frozenset({429, 500, 502, 503, 504})
RETRY_SLEEPS_S: Final[tuple[float, ...]] = (2.0, 5.0, 15.0)   # at most 4 attempts
FATAL_STATUSES: Final[frozenset[int]] = frozenset({401, 403})

WINDOW_FIRST: Final[date] = date(2016, 1, 1)
WINDOW_LAST: Final[date] = date(2026, 6, 2)          # STAGE_H_LAST_SESSION; nothing after is an event
UNIVERSE: Final[tuple[str, ...]] = tuple(sorted(FROZEN_DAY_UNIVERSE))
# Predecessor CIKs from repository evidence only (config/earnings_calendar_sources.csv: "new CIK 2115436; old CIK 34088
# checked"). Any other ticker whose current CIK does not cover the window is reported COVERAGE_INCOMPLETE.
PREDECESSOR_CIKS: Final[dict[str, tuple[int, ...]]] = {"XOM": (34088,)}
CIK_HANDOVER_MAX_GAP_DAYS: Final[int] = 31           # max gap between a predecessor's last and successor's first filing

FORMS: Final[tuple[str, ...]] = ("8-K", "8-K/A")
ITEM: Final[str] = "2.02"
DEDUP_BUSINESS_DAYS: Final[int] = 5                  # RESULTS filings of one issuer within this many business days
DATELINE_CHARS: Final[int] = 600                     # dateline region of the first EX-99 text
CLASSIFY_CHARS: Final[int] = 4000                    # headline + lead region used for classification

RAW_ROOT: Final = ROOT_DIR / "data" / "oos_cache" / "edgar"
DATASET_ROOT: Final = ROOT_DIR / "artifacts" / "pead_events"

EVENT_TYPES: Final[tuple[str, ...]] = ("RESULTS", "OTHER_2_02", "NO_EXHIBIT", "UNCLASSIFIABLE")
TIMING_STATUS: Final[tuple[str, ...]] = ("VERIFIED", "INFERRED", "UNKNOWN")
SESSION_CLASSES: Final[tuple[str, ...]] = ("PRE_OPEN", "INTRADAY", "POST_CLOSE", "NON_SESSION", "UNKNOWN")
DEDUP_STATUS: Final[tuple[str, ...]] = ("EVENT", "DUP_SAME_EVENT", "AMENDMENT", "DUP_ACCESSION", "NOT_RESULTS",
                                        "ITEM_202_NOT_IN_DOC", "FETCH_FAILED")

# classification (lower-cased text); all three groups must match in the first CLASSIFY_CHARS of the EX-99 text
RE_RESULTS: Final = re.compile(r"\b(results|reports?|reported|announces?|announced)\b")
RE_PERIOD: Final = re.compile(r"\b((first|second|third|fourth) (fiscal )?quarter|q[1-4]|fiscal (year|20\d\d)|"
                              r"quarter ended|full[- ]year|(three|six|nine|twelve) months ended)\b")
RE_METRIC: Final = re.compile(r"\b(revenues?|net income|net sales|earnings per share|per diluted share|diluted eps|"
                              r"eps|net earnings|operating income|net revenues?)\b")
MONTHS: Final[dict[str, int]] = {m: i + 1 for i, m in enumerate(
    ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november",
     "december"))} | {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "sept": 9,
                      "oct": 10, "nov": 11, "dec": 12}
RE_DATELINE_DATE: Final = re.compile(r"\b(" + "|".join(sorted(MONTHS, key=len, reverse=True)) +
                                     r")\.?\s+(\d{1,2}),?\s+(20\d\d)\b")
RE_ET_TIME: Final = re.compile(r"\b(\d{1,2}):(\d{2})\s*(a\.?\s?m\.?|p\.?\s?m\.?)\s*\(?\s*"
                               r"(et|edt|est|e\.t\.|eastern(?: (?:standard |daylight )?time)?)\b")
