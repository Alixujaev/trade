"""backtest/pead_price.py: the frozen price-based PEAD study (docs/pead-price-based-spec-2026-11-15.md), one run.

    python -m backtest.pead_price run --out artifacts/pead_price/run

Stage A (EDGAR only, before any price loader): pin checks, F1 classification, F2 CLOSE_PAIR, F3 INTRADAY, reaction
session s*, asserted count chain 1,100 -> 1,045 -> 1,036 -> 1,032, event table written and hashed.
Stage B (prices, network refused): Stage R / Stage H loaders (no splice), F6/F4/F5/F7, z, E+, the quarter-cluster
gate G >= 20 before any outcome, outcomes by explicit share accounting, ticker-year baseline (evaluation only),
CR1 statistics, C1-C6, diagnostics, portfolio diagnostic (engine, w = 10%). The whole computation runs twice and must
be identical. Nothing in this module chooses or changes a parameter.
"""

from __future__ import annotations

import argparse
from bisect import bisect_left, bisect_right
from collections import defaultdict
import csv
from datetime import date, datetime
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import shutil
import socket
import statistics
import sys
from typing import Any, Iterable, Sequence

import numpy as np

from acquisition.contract import ROOT_DIR

# ------------------------------------------------------------------ frozen constants (spec)

SPEC = "docs/pead-price-based-spec-2026-11-15.md"
EVENTS_CSV = "artifacts/pead_events/item202_count/events.csv"
EVENTS_CSV_SHA256 = "f6163efa72f71d712e5d9f33049c83cc45d3c27337af40329f07326bb455a184"
EDGAR_SNAPSHOT = "data/oos_cache/edgar/edgar_A"
EDGAR_MANIFEST_SHA256 = "21b35ee421a184050c0454d019d89f3961958a52f090b6c9bcc3a94e6a08063d"
EXPECTED_CHAIN = {"raw": 1100, "earnings_candidates": 1045, "after_close_pair": 1036, "after_intraday": 1032}

EPS_PATTERNS = (r"per (diluted )?share", r"\bEPS\b", r"diluted")
RES_PATTERNS = (r"(first|second|third|fourth|1st|2nd|3rd|4th)[- ]quarter", r"\bQ[1-4]\b", r"fiscal (year|quarter)",
                r"results")
CLOSE_PAIR_DAYS = 45
OPEN_MIN, CLOSE_MIN = 9 * 60 + 30, 16 * 60          # 09:30, 16:00 ET
STAGE_R_LAST = date(2022, 12, 30)
SIGMA_FIRST, SIGMA_LAST = 61, 2                     # window [s*-61, s*-2]
SIGMA_MIN_VALID = 50
Z0 = 2.0
H = 20                                              # entry s*+1, exit s*+21
BASELINE_MIN_WINDOWS = 60
DELTA_MIN = 0.0050
G_MIN = 20
W_PORTFOLIO = 0.10
MDE_K = 2.487
MOM_FAR, MOM_NEAR = 252, 21
BENCH = "SPY"


class PeadError(RuntimeError):
    pass


# ------------------------------------------------------------------ Stage A: pure rules

def is_earnings(text: str) -> bool:
    return (any(re.search(p, text, re.I) for p in EPS_PATTERNS)
            and any(re.search(p, text, re.I) for p in RES_PATTERNS))


def classify_timing(ts: datetime, sessions: Sequence[date]) -> tuple[str, date | None]:
    """Spec §4: (class, s*). INTRADAY -> (INTRADAY, None)."""
    d = ts.date()
    i = bisect_left(sessions, d)
    is_session = i < len(sessions) and sessions[i] == d
    nxt = bisect_right(sessions, d)
    nxt_s = sessions[nxt] if nxt < len(sessions) else None
    m = ts.hour * 60 + ts.minute
    if not is_session:
        return "NON_SESSION", nxt_s
    if m < OPEN_MIN:
        return "BMO", d
    if m >= CLOSE_MIN:
        return "AMC", nxt_s
    return "INTRADAY", None


def close_pair_excluded(events: list[dict]) -> set:
    """Spec F2: per ticker in T_acc order, exclude an event < 45 calendar days after the LAST RETAINED event."""
    out, last = set(), {}
    for e in sorted(events, key=lambda e: (e["ticker"], e["t_acc"], e["id"])):
        prev = last.get(e["ticker"])
        if prev is not None and (e["t_acc"].date() - prev).days < CLOSE_PAIR_DAYS:
            out.add(e["id"])
        else:
            last[e["ticker"]] = e["t_acc"].date()
    return out


def snapshot_for(exit_session: date) -> str:
    return "R" if exit_session <= STAGE_R_LAST else "H"


def quarter(d: date) -> str:
    return f"{d.year}Q{(d.month - 1) // 3 + 1}"


# ------------------------------------------------------------------ Stage A: EDGAR build (no prices)

class CacheReader:
    """Read-only view of the frozen EDGAR snapshot: last logged status-200 body per URL. Never fetches."""

    def __init__(self, snap: Path):
        self.snap, self.last = snap, {}
        for line in (snap / "requests.jsonl").read_text(encoding="utf-8").splitlines():
            rec = json.loads(line)
            self.last[rec["url"]] = rec

    def get(self, url: str) -> bytes:
        rec = self.last.get(url)
        if not rec or rec["status"] != 200:
            raise PeadError(f"EDGAR body not in snapshot: {url}")
        p = self.snap / "raw" / f"{rec['sha256']}.bin"
        b = p.read_bytes()
        if hashlib.sha256(b).hexdigest() != rec["sha256"]:
            raise PeadError(f"EDGAR body hash mismatch: {url}")
        return b


def union_sessions() -> list[date]:
    from acquisition.v2.sessions import stage_h_sessions, stage_r_sessions
    r = list(stage_r_sessions())
    return r + [s for s in stage_h_sessions() if s > STAGE_R_LAST]


def _sha_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def pin_checks(root: Path = ROOT_DIR) -> dict:
    from backtest.v2.forward import lf_sha256
    ev, man = root / EVENTS_CSV, root / EDGAR_SNAPSHOT / "manifest.json"
    got = {"events_csv_sha256": _sha_file(ev), "edgar_manifest_sha256": _sha_file(man)}
    if got["events_csv_sha256"] != EVENTS_CSV_SHA256:
        raise PeadError(f"events.csv hash mismatch: {got['events_csv_sha256']}")
    if got["edgar_manifest_sha256"] != EDGAR_MANIFEST_SHA256:
        raise PeadError(f"EDGAR manifest hash mismatch: {got['edgar_manifest_sha256']}")
    got["spec_sha256_lf"] = lf_sha256(root / SPEC)
    got["spec_sha256_raw"] = _sha_file(root / SPEC)
    return got


TABLE_FIELDS = ("ticker", "cik", "accession", "form", "filing_date", "t_acc_et", "d", "f1_earnings", "timing_class",
                "s_star", "reason", "quarter")


def build_event_table(root: Path = ROOT_DIR, sessions: Sequence[date] | None = None) -> tuple[list[dict], dict]:
    from acquisition.edgar import parse
    sessions = sessions or union_sessions()
    reader = CacheReader(root / EDGAR_SNAPSHOT)
    with open(root / EVENTS_CSV, newline="", encoding="utf-8") as f:
        raw = list(csv.DictReader(f))
    rows = []
    for r in raw:
        ix = parse.parse_index(reader.get(parse.index_url(int(r["cik"]), r["accession"])))
        if not ix["accepted_et"]:
            raise PeadError(f"no acceptance time on index page: {r['accession']}")
        ts = datetime.strptime(ix["accepted_et"], "%Y-%m-%d %H:%M:%S")
        _, exhibits = parse.wanted_documents(ix, r["form"])
        text = " ".join(parse.html_to_text(reader.get(x["url"])) for x in exhibits)
        cls, s_star = classify_timing(ts, sessions)
        rows.append({"id": r["accession"], "ticker": r["ticker"], "cik": int(r["cik"]), "accession": r["accession"],
                     "form": r["form"], "filing_date": r["filing_date"], "t_acc": ts, "t_acc_et": ix["accepted_et"],
                     "d": ts.date().isoformat(), "f1_earnings": bool(exhibits) and is_earnings(text),
                     "timing_class": cls,
                     # s' for an intraday event (used only in other events' exclusions) is its own session d
                     "s_star": (s_star or ts.date()).isoformat(), "reason": ""})
    for r in rows:
        if not r["f1_earnings"]:
            r["reason"] = "NOT_EARNINGS"
    f1 = [r for r in rows if r["f1_earnings"]]
    cp = close_pair_excluded(f1)
    for r in f1:
        if r["id"] in cp:
            r["reason"] = "CLOSE_PAIR"
    for r in f1:
        if not r["reason"] and r["timing_class"] == "INTRADAY":
            r["reason"] = "INTRADAY"
    for r in rows:
        r["quarter"] = quarter(date.fromisoformat(r["s_star"]))
    chain = {"raw": len(rows), "earnings_candidates": len(f1),
             "after_close_pair": sum(1 for r in f1 if r["reason"] != "CLOSE_PAIR"),
             "after_intraday": sum(1 for r in rows if not r["reason"])}
    rows.sort(key=lambda r: (r["ticker"], r["t_acc_et"], r["accession"]))
    return rows, chain


def table_bytes(rows: list[dict]) -> bytes:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=TABLE_FIELDS, lineterminator="\n", extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow({**r, "f1_earnings": int(r["f1_earnings"])})
    return buf.getvalue().encode("utf-8")


# ------------------------------------------------------------------ Stage B: pure price functions

def sigma_z(tr: np.ndarray, j: int, spy: int, k: int, other_ks: Iterable[int]) -> tuple[float | None, int, float]:
    """σ of AR over [k-61, k-2] minus ±1 around other events' reaction sessions; AR(k). σ None if < 50 valid."""
    excl = {x for o in other_ks for x in (o - 1, o, o + 1)}

    def ar(x: int) -> float:
        if x - 1 < 0:
            return math.nan
        return (tr[x, j] / tr[x - 1, j]) - (tr[x, spy] / tr[x - 1, spy])

    vals = [v for x in range(k - SIGMA_FIRST, k - SIGMA_LAST + 1) if x not in excl and not math.isnan(v := ar(x))]
    sig = statistics.stdev(vals) if len(vals) >= SIGMA_MIN_VALID else None
    return sig, len(vals), ar(k)


def zscore(ar_star: float, sigma: float) -> float:
    return ar_star / sigma


def is_signal(z: float | None) -> bool:
    return z is not None and z >= Z0


def signal_core(data, tr: np.ndarray, j: int, spy: int, k: int, other_ks: Iterable[int]) -> dict:
    """Uses only TR at sessions <= k (look-ahead invariant)."""
    sig, n, ar_star = sigma_z(tr, j, spy, k, other_ks)
    z = zscore(ar_star, sig) if sig and not math.isnan(ar_star) else None
    return {"sigma": sig, "n_sigma": n, "ar_star": None if math.isnan(ar_star) else ar_star, "z": z,
            "eplus": is_signal(z)}


def window_return(o: np.ndarray, q: np.ndarray, d: np.ndarray, a: int, b: int) -> float:
    """One share bought at O(a), sold at O(b); dividends (ex-date in (a,b]) on shares held at the previous close,
    kept as cash; splits multiply shares at their ex-date (protocol v2 §11.2 share accounting)."""
    shares, cash = 1.0, 0.0
    for u in range(a + 1, b + 1):
        if d[u]:
            cash += shares * d[u]
        shares *= q[u]
    return (o[b] * shares + cash) / o[a] - 1.0


def ar20(r_stock: float, r_spy: float, c: float) -> float:
    return (1.0 + r_stock) * (1.0 - c) / (1.0 + c) - 1.0 - r_spy


def baseline_starts(first: int, last: int, reactions: Iterable[int], n: int) -> list[int]:
    """Start sessions t (union-calendar index) of baseline windows: first <= t <= last, t+20 exists, and
    [t-1, t+20] does not intersect [s'-1, s'+21] of any F1-passing event of the ticker."""
    rs = sorted(reactions)
    out = []
    for t in range(first, last + 1):
        if t + H >= n:
            continue
        if any(t - 1 <= s + H + 1 and s - 1 <= t + H for s in rs):
            continue
        out.append(t)
    return out


# ------------------------------------------------------------------ statistics

def _betacf(a: float, b: float, x: float) -> float:
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > 1e-300 else 1e-300)
    h = d
    for m in range(1, 300):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > 1e-300 else 1e-300)
        c = 1.0 + aa / c if abs(1.0 + aa / c) > 1e-300 else 1e-300
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > 1e-300 else 1e-300)
        c = 1.0 + aa / c if abs(1.0 + aa / c) > 1e-300 else 1e-300
        de = d * c
        h *= de
        if abs(de - 1.0) < 1e-15:
            break
    return h


def _betainc(a: float, b: float, x: float) -> float:
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    bt = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1.0 - x))
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def t_cdf(t: float, df: int) -> float:
    p = 0.5 * _betainc(df / 2.0, 0.5, df / (df + t * t))
    return 1.0 - p if t > 0 else p


def t_ppf(p: float, df: int) -> float:
    lo, hi = 0.0, 1000.0
    for _ in range(200):
        mid = (lo + hi) / 2
        if t_cdf(mid, df) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def cr1_mean(values: Sequence[float], clusters: Sequence[str]) -> tuple[float, float, int]:
    """Spec §15: SE² = G/(G-1) · Σ_g (Σ_{e∈g}(D_e - mean))² / n²."""
    n = len(values)
    m = math.fsum(values) / n
    g = defaultdict(float)
    for v, c in zip(values, clusters):
        g[c] += v - m
    G = len(g)
    se2 = G / (G - 1) * math.fsum(s * s for s in g.values()) / (n * n) if G > 1 else math.nan
    return m, math.sqrt(se2), G


def decide(G: int, mean5, lb5, mean10, mean_ex5, mean_ex_ticker, mean_R, mean_H) -> dict:
    vals = (mean5, lb5, mean10, mean_ex5, mean_ex_ticker, mean_R, mean_H)
    c = {"C1": None if lb5 is None else lb5 > 0, "C2": None if mean5 is None else mean5 >= DELTA_MIN,
         "C3": None if mean10 is None else mean10 >= 0, "C4": None if mean_ex5 is None else mean_ex5 > 0,
         "C5": None if mean_ex_ticker is None else mean_ex_ticker > 0,
         "C6": None if mean_R is None or mean_H is None else (mean_R > 0 and mean_H > 0)}
    if G < G_MIN:
        dec = "INCONCLUSIVE"
    elif any(v is None for v in vals):
        dec = "INCONCLUSIVE"
    else:
        dec = "PASS" if all(c.values()) else "FAIL"
    return {**c, "G": G, "sample_adequate": G >= G_MIN, "decision": dec}


# ------------------------------------------------------------------ Stage B: event pipeline

def _trs(snaps: dict) -> dict:
    from backtest.v2.data import tr_index
    return {x: tr_index(d) for x, d in snaps.items()}


def signals(events: list[dict], react: dict, snaps: dict, U: Sequence[date], trs: dict | None = None) -> list[dict]:
    """events: {id, ticker, s_star(date)}; react: ticker -> [(id, s' date)] for every F1-passing event."""
    trs = trs or _trs(snaps)
    posU = {s: i for i, s in enumerate(U)}
    pos = {x: {s: i for i, s in enumerate(d.sessions)} for x, d in snaps.items()}
    out = []
    for e in events:
        s_star = e["s_star"]
        row = {"id": e["id"], "ticker": e["ticker"], "s_star": s_star.isoformat(), "quarter": quarter(s_star),
               "snapshot": None, "entry_session": None, "exit_session": None, "sigma": None, "n_sigma": None,
               "ar_star": None, "z": None, "eplus": False, "reason": None}
        out.append(row)
        iu = posU[s_star]
        if iu + H + 1 >= len(U):
            row["reason"] = "PAST_END"
            continue
        x = snapshot_for(U[iu + H + 1])
        data, tr = snaps[x], trs[x]
        k = pos[x][s_star]
        row.update(snapshot=x, entry_session=data.sessions[k + 1].isoformat(),
                   exit_session=data.sessions[k + H + 1].isoformat())
        if k < SIGMA_FIRST:
            row["reason"] = "NO_HISTORY"
            continue
        j, spy = data.col(e["ticker"]), data.col(BENCH)
        others = [pos[x][s] for i, s in react.get(e["ticker"], []) if i != e["id"] and s in pos[x]]
        core = signal_core(data, tr, j, spy, k, others)
        row.update(core)
        if core["sigma"] is None:
            row.update(reason="SIGMA_THIN", z=None, eplus=False)
            continue
        bars = [data.open[k + 1, c] for c in (j, spy)] + [data.open[k + H + 1, c] for c in (j, spy)] + \
               [data.close[k - 1, c] for c in (j, spy)] + [data.close[k, c] for c in (j, spy)]
        if any(math.isnan(v) for v in bars):
            row.update(reason="MISSING_BAR", z=None, eplus=False)
    return out


def baseline(react: dict, snaps: dict, U: Sequence[date]) -> dict:
    """P_{i,y} cells and pooled per ticker, gross R_i - R_SPY over 20-session open-to-open windows."""
    posU = {s: i for i, s in enumerate(U)}
    pos = {x: {s: i for i, s in enumerate(d.sessions)} for x, d in snaps.items()}
    cells: dict[str, dict[int, list[float]]] = {}
    info = {}
    for t, lst in sorted(react.items()):
        ks = sorted(posU[s] for _, s in lst)
        if not ks:
            continue
        starts = baseline_starts(ks[0], ks[-1], ks, len(U))
        by_year: dict[int, list[float]] = defaultdict(list)
        nan_skipped = 0
        for u in starts:
            x = snapshot_for(U[u + H])
            if x not in snaps:
                raise PeadError(f"baseline window needs snapshot {x}")
            data = snaps[x]
            a = pos[x].get(U[u])
            if a is None:
                raise PeadError(f"baseline start {U[u]} not in snapshot {x}")
            b = a + H
            j, spy = data.col(t), data.col(BENCH)
            if any(math.isnan(v) for v in (data.open[a, j], data.open[b, j], data.open[a, spy], data.open[b, spy])):
                nan_skipped += 1
                continue
            r = window_return(data.open[:, j], data.q[:, j], data.d[:, j], a, b) - \
                window_return(data.open[:, spy], data.q[:, spy], data.d[:, spy], a, b)
            by_year[U[u].year].append(r)
        cells[t] = dict(by_year)
        allv = [v for vs in by_year.values() for v in vs]
        info[t] = {"windows": len(allv), "nan_skipped": nan_skipped,
                   "pooled": math.fsum(allv) / len(allv) if allv else None,
                   "cells": {str(y): {"n": len(v), "mean": math.fsum(v) / len(v)} for y, v in sorted(by_year.items())}}
    return info


def outcomes(sig: list[dict], react: dict, snaps: dict, U: Sequence[date], costs: dict | None = None,
             trs: dict | None = None) -> dict:
    costs = costs or {"0bps": 0.0, "5bps": 0.0005, "10bps": 0.0010}
    trs = trs or _trs(snaps)
    base = baseline(react, snaps, U)
    pos = {x: {s: i for i, s in enumerate(d.sessions)} for x, d in snaps.items()}
    out = []
    for r in sig:
        if r["reason"] or not r["eplus"]:
            continue
        x = r["snapshot"]
        data, tr = snaps[x], trs[x]
        k = pos[x][date.fromisoformat(r["s_star"])]
        a, b = k + 1, k + H + 1
        j, spy = data.col(r["ticker"]), data.col(BENCH)
        rs = window_return(data.open[:, j], data.q[:, j], data.d[:, j], a, b)
        rm = window_return(data.open[:, spy], data.q[:, spy], data.d[:, spy], a, b)
        bi = base.get(r["ticker"])
        if bi is None or bi["pooled"] is None:
            raise PeadError(f"no baseline windows for {r['ticker']}")
        y = str(data.sessions[a].year)
        cell = bi["cells"].get(y)
        pooled = cell is None or cell["n"] < BASELINE_MIN_WINDOWS
        P = bi["pooled"] if pooled else cell["mean"]
        mom = None
        if k - MOM_FAR >= 0 and not math.isnan(tr[k - MOM_NEAR, j]) and not math.isnan(tr[k - MOM_FAR, j]):
            mom = tr[k - MOM_NEAR, j] / tr[k - MOM_FAR, j] - 1.0
        o = {"id": r["id"], "ticker": r["ticker"], "snapshot": x, "quarter": r["quarter"], "s_star": r["s_star"],
             "entry_session": r["entry_session"], "exit_session": r["exit_session"], "z": r["z"],
             "R_stock": rs, "R_spy": rm, "P": P, "baseline_year": int(y), "pooled_baseline": pooled,
             "baseline_cell_n": None if cell is None else cell["n"], "mom_12_1": mom}
        for c, s in costs.items():
            o[f"AR20_{c}"] = ar20(rs, rm, s)
            o[f"D_{c}"] = o[f"AR20_{c}"] - P
            o[f"net_stock_{c}"] = (1 + rs) * (1 - s) / (1 + s) - 1
        out.append(o)
    out.sort(key=lambda o: (o["s_star"], o["ticker"], o["id"]))
    return {"events": out, "baseline": base}


def _block(vals: list[float], cl: list[str]) -> dict:
    m, se, G = cr1_mean(vals, cl)
    tq = t_ppf(0.95, G - 1)
    return {"n": len(vals), "mean": m, "median": statistics.median(vals), "sd": statistics.stdev(vals), "se_cr1": se,
            "G": G, "t_0.95": tq, "lb95": m - tq * se, "mde80": MDE_K * se}


def _mean(v: list[float]) -> float | None:
    return math.fsum(v) / len(v) if v else None


def _cluster_ols(y: list[float], x: list[float], cl: list[str]) -> dict:
    X = np.column_stack([np.ones(len(x)), np.asarray(x)])
    Y = np.asarray(y)
    B = np.linalg.inv(X.T @ X)
    beta = B @ X.T @ Y
    u = Y - X @ beta
    groups: dict[str, list[int]] = defaultdict(list)
    for i, c in enumerate(cl):
        groups[c].append(i)
    meat = sum(np.outer(X[ix].T @ u[ix], X[ix].T @ u[ix]) for ix in groups.values())
    G, N = len(groups), len(y)
    V = G / (G - 1) * (N - 1) / (N - 2) * B @ meat @ B
    se = float(math.sqrt(V[1, 1]))
    return {"n": N, "G": G, "intercept": float(beta[0]), "slope": float(beta[1]), "se_slope_cr1": se,
            "t_slope": float(beta[1]) / se, "lb95_slope": float(beta[1]) - t_ppf(0.95, G - 1) * se}


def evaluate(sig: list[dict], outs: dict) -> dict:
    ev = outs["events"]
    cl = [o["quarter"] for o in ev]
    blocks = {c: _block([o[f"D_{c}"] for o in ev], cl) for c in ("0bps", "5bps", "10bps")}
    d5 = [o["D_5bps"] for o in ev]
    top5 = sorted(range(len(ev)), key=lambda i: (-d5[i], ev[i]["id"]))[:5]
    ex5 = [d for i, d in enumerate(d5) if i not in set(top5)]
    per_t: dict[str, list[float]] = defaultdict(list)
    for o in ev:
        per_t[o["ticker"]].append(o["D_5bps"])
    top_ticker = max(per_t, key=lambda t: (math.fsum(per_t[t]), t))
    ex_t = [o["D_5bps"] for o in ev if o["ticker"] != top_ticker]
    sub = {x: [o["D_5bps"] for o in ev if o["snapshot"] == x] for x in ("R", "H")}
    sub_blocks = {x: (_block(v, [o["quarter"] for o in ev if o["snapshot"] == x]) if len(v) > 1 else None)
                  for x, v in sub.items()}
    dec = decide(G=blocks["5bps"]["G"], mean5=blocks["5bps"]["mean"], lb5=blocks["5bps"]["lb95"],
                 mean10=blocks["10bps"]["mean"], mean_ex5=_mean(ex5), mean_ex_ticker=_mean(ex_t),
                 mean_R=_mean(sub["R"]), mean_H=_mean(sub["H"]))
    reasons: dict[str, int] = defaultdict(int)
    for r in sig:
        reasons[r["reason"] or ("E+" if r["eplus"] else "BELOW_THRESHOLD")] += 1
    zs = sorted(r["z"] for r in sig if r["z"] is not None)

    def wl(v: list[float]) -> dict:
        w, l_ = [x for x in v if x > 0], [x for x in v if x <= 0]
        return {"win_rate": len(w) / len(v), "avg_winner": _mean(w), "avg_loser": _mean(l_), "n_win": len(w),
                "n_loss": len(l_)}

    per_q: dict[str, list[float]] = defaultdict(list)
    per_y: dict[str, list[float]] = defaultdict(list)
    for o in ev:
        per_q[o["quarter"]].append(o["D_5bps"])
        per_y[o["quarter"][:4]].append(o["D_5bps"])
    momv = [(o["D_5bps"], o["mom_12_1"], o["quarter"]) for o in ev if o["mom_12_1"] is not None]
    return {
        "decision": dec,
        "criteria_inputs": {"mean_5bps": blocks["5bps"]["mean"], "lb95_5bps": blocks["5bps"]["lb95"],
                            "mean_10bps": blocks["10bps"]["mean"], "mean_excl_top5": _mean(ex5),
                            "top5_ids": [ev[i]["id"] for i in top5], "top5_D": [d5[i] for i in top5],
                            "top_ticker": top_ticker, "top_ticker_sumD": math.fsum(per_t[top_ticker]),
                            "mean_excl_top_ticker": _mean(ex_t), "mean_stage_R": _mean(sub["R"]),
                            "mean_stage_H": _mean(sub["H"]), "n_stage_R": len(sub["R"]), "n_stage_H": len(sub["H"])},
        "stats": blocks, "stage_blocks_5bps": sub_blocks,
        "signal_reasons": dict(sorted(reasons.items())),
        "z_distribution": {"n": len(zs), "min": zs[0], "p25": float(np.percentile(zs, 25)),
                           "median": float(np.median(zs)), "p75": float(np.percentile(zs, 75)),
                           "p95": float(np.percentile(zs, 95)), "max": zs[-1], "n_ge_2": sum(z >= Z0 for z in zs)},
        "per_ticker": {t: {"n": len(v), "mean_D": _mean(v), "sum_D": math.fsum(v)} for t, v in sorted(per_t.items())},
        "per_quarter": {q: {"n": len(v), "mean_D": _mean(v)} for q, v in sorted(per_q.items())},
        "per_year": {y: {"n": len(v), "mean_D": _mean(v)} for y, v in sorted(per_y.items())},
        "win_loss": {"D_5bps": wl(d5), "net_stock_5bps": wl([o["net_stock_5bps"] for o in ev]),
                     "AR20_5bps": wl([o["AR20_5bps"] for o in ev])},
        "mean_AR20_no_baseline": {c: _mean([o[f"AR20_{c}"] for o in ev]) for c in ("0bps", "5bps", "10bps")},
        "pooled_baseline_events": sum(o["pooled_baseline"] for o in ev),
        "momentum_diagnostic": (_cluster_ols([m[0] for m in momv], [m[1] for m in momv], [m[2] for m in momv])
                                if len(momv) > 2 else None),
    }


def portfolio(sig: list[dict], snaps: dict, costs: dict) -> dict:
    """Spec §10 diagnostic: w = 10% per open E+ window, engine fills, separate per snapshot (not chained)."""
    from backtest.v2 import engine as en
    from backtest.v2 import metrics as mt
    from backtest.v2 import run as v2run
    pos = {x: {s: i for i, s in enumerate(d.sessions)} for x, d in snaps.items()}
    out = {}
    for x, data in snaps.items():
        evs = [(pos[x][date.fromisoformat(r["s_star"])], data.col(r["ticker"]))
               for r in sig if r["eplus"] and not r["reason"] and r["snapshot"] == x]
        if not evs:
            continue
        dec_idx = sorted({k for k, _ in evs} | {k + H for k, _ in evs})
        seg_first, seg_last = min(k for k, _ in evs) + 1, max(k for k, _ in evs) + H + 1

        def decide_t(t: int, evs=evs) -> dict[int, float]:
            return {j: W_PORTFOLIO for k, j in evs if k <= t <= k + H - 1}

        st = v2run.Setup(data, {"id": x, "first": data.sessions[seg_first], "last": data.sessions[seg_last]})
        res_x = {}
        for c, s in costs.items():
            res = en.simulate_targets(data, decide_t, dec_idx, s, seg_first, seg_last, f"PEAD-P-{x}")
            m = mt.compute(res, None, None)
            capped = sum(1 for e in res.executions if e["lambda"] is not None and e["lambda"] < 1.0)
            bm = {b: mt.compute(v2run.run_family(st, b, s), None, None) for b in ("B2", "B1")}
            keep = ("total_return", "cagr", "sharpe", "max_drawdown", "exposure", "symbols_held", "trades",
                    "total_costs")
            res_x[c] = {"strategy": {k: m[k] for k in keep}, "cash_capped_buy_executions": capped,
                        "B2": {k: bm["B2"][k] for k in ("total_return", "cagr", "sharpe", "max_drawdown")},
                        "B1": {k: bm["B1"][k] for k in ("total_return", "cagr", "sharpe", "max_drawdown")}}
        out[x] = {"segment": [data.sessions[seg_first].isoformat(), data.sessions[seg_last].isoformat()],
                  "events": len(evs), "results": res_x}
    return out


def canonical(obj: Any) -> str:
    def default(o):
        if isinstance(o, (date, datetime)):
            return o.isoformat()
        if isinstance(o, np.floating):
            return float(o)
        if isinstance(o, np.integer):
            return int(o)
        if isinstance(o, np.bool_):
            return bool(o)
        raise TypeError(type(o))
    return json.dumps(obj, sort_keys=True, default=default, allow_nan=False)


# ------------------------------------------------------------------ run

def _refuse(*_a, **_k):
    raise RuntimeError("network access is forbidden during the PEAD-P run")


def compute(rows: list[dict], snaps: dict, U: Sequence[date], costs: dict, log=print) -> dict:
    react: dict[str, list] = defaultdict(list)
    for r in rows:
        if r["f1_earnings"]:
            react[r["ticker"]].append((r["id"], date.fromisoformat(r["s_star"])))
    events = [{"id": r["id"], "ticker": r["ticker"], "s_star": date.fromisoformat(r["s_star"])}
              for r in rows if not r["reason"]]
    trs = _trs(snaps)
    sig = signals(events, dict(react), snaps, U, trs)
    eplus = [r for r in sig if r["eplus"] and not r["reason"]]
    G = len({r["quarter"] for r in eplus})
    log(f"signals: {len(sig)} events, E+ = {len(eplus)}, quarter clusters G = {G} (logged before any outcome)")
    if G < G_MIN:
        return {"signals": sig, "G": G, "decision": decide(G, *([None] * 7)), "outcomes": None}
    outs = outcomes(sig, dict(react), snaps, U, costs, trs)
    ev = evaluate(sig, outs)
    port = portfolio(sig, snaps, {c: costs[c] for c in ("5bps", "10bps")})
    return {"signals": sig, "G": G, "outcomes": outs, "evaluation": ev, "portfolio": port,
            "decision": ev["decision"]}


def _csv_bytes(rows: list[dict], fields: Sequence[str]) -> bytes:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(fields), lineterminator="\n", extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in fields})
    return buf.getvalue().encode("utf-8")


def run(out: Path, log=print) -> dict:
    from backtest.v2 import run as v2run
    from backtest.v2.data import load_stage_h, load_stage_r
    out = out if out.is_absolute() else ROOT_DIR / out
    if out.exists():
        raise PeadError(f"output directory exists (write-once): {out}")
    socket.socket.connect = _refuse
    pins = pin_checks()
    log(f"pins OK: events.csv {pins['events_csv_sha256']}, EDGAR manifest {pins['edgar_manifest_sha256']}, "
        f"spec(LF) {pins['spec_sha256_lf']}")
    U = union_sessions()
    rows, chain = build_event_table(ROOT_DIR, U)
    rows2, chain2 = build_event_table(ROOT_DIR, U)
    tb = table_bytes(rows)
    if tb != table_bytes(rows2) or chain != chain2:
        raise PeadError("event table build is not deterministic")
    log(f"count chain: {chain}")
    if chain != EXPECTED_CHAIN:
        raise PeadError(f"count chain {chain} != frozen {EXPECTED_CHAIN}; stopping before prices")
    table_sha = hashlib.sha256(tb).hexdigest()
    log(f"event table SHA-256 {table_sha} recorded BEFORE loading prices")
    r, r_info = load_stage_r()
    h, h_info = load_stage_h()
    log(f"prices loaded: Stage R {r_info['manifest_sha256']}, Stage H {h_info['manifest_sha256']}")
    snaps = {"R": r, "H": h}
    costs = dict(v2run.COSTS)
    res1 = compute(rows, snaps, U, costs, log)
    res2 = compute(rows, snaps, U, costs, lambda *_: None)
    c1, c2 = canonical(res1), canonical(res2)
    if c1 != c2:
        raise PeadError("price stage is not deterministic")
    det_sha = hashlib.sha256(c1.encode()).hexdigest()
    log(f"determinism: two in-process runs identical (sha256 {det_sha})")
    reason_counts: dict[str, int] = defaultdict(int)
    for row in rows:
        reason_counts[row["reason"] or "QUALIFIED_PRE_PRICE"] += 1
    for s in res1["signals"]:
        reason_counts[s["reason"] or ("E+" if s["eplus"] else "BELOW_THRESHOLD")] += 1
    tmp = out.parent / f".{out.name}.tmp-{os.getpid()}"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    try:
        files = {"event_table.csv": tb}
        sig_fields = ("id", "ticker", "s_star", "quarter", "snapshot", "entry_session", "exit_session", "sigma",
                      "n_sigma", "ar_star", "z", "eplus", "reason")
        files["signals.csv"] = _csv_bytes(res1["signals"], sig_fields)
        if res1["outcomes"]:
            of = list(res1["outcomes"]["events"][0].keys())
            files["event_results.csv"] = _csv_bytes(res1["outcomes"]["events"], of)
        files["exclusions.csv"] = _csv_bytes([{"stage_reason": k, "count": v} for k, v in sorted(reason_counts.items())],
                                             ("stage_reason", "count"))
        hashes = {k: hashlib.sha256(v).hexdigest() for k, v in files.items()}
        summary = {
            "study": "PEAD-P price-based post-earnings drift (frozen spec)", "decision": res1["decision"],
            "pins": pins, "count_chain": chain, "event_table_sha256": table_sha,
            "price_data": {"stage_r": {k: r_info[k] for k in ("snapshot_id", "manifest_sha256", "tree_sha256",
                                                              "first_session", "last_session", "missing_bars")},
                           "stage_h": {k: h_info[k] for k in ("snapshot_id", "manifest_sha256", "tree_sha256",
                                                              "first_session", "last_session", "missing_bars")}},
            "G": res1["G"], "exclusions": dict(sorted(reason_counts.items())),
            "evaluation": res1.get("evaluation"), "portfolio": res1.get("portfolio"),
            "baseline": res1["outcomes"]["baseline"] if res1["outcomes"] else None,
            "determinism_sha256": det_sha,
            "reproducibility": {"git_commit": v2run._git("rev-parse", "HEAD"),
                                "module_sha256": v2run._sha_bytes(Path(__file__).read_bytes()),
                                "environment": v2run.environment()},
            "files_sha256": hashes,
        }
        for k, v in files.items():
            (tmp / k).write_bytes(v)
        (tmp / "summary.json").write_text(json.dumps(json.loads(canonical(summary)), indent=1, sort_keys=True) + "\n",
                                          encoding="utf-8")
        os.replace(tmp, out)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    log(f"decision: {res1['decision']['decision']}; outputs in {out}")
    return summary


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    rp = sub.add_parser("run")
    rp.add_argument("--out", default="artifacts/pead_price/run")
    a = ap.parse_args(argv)
    try:
        run(Path(a.out))
    except PeadError as e:
        print(f"STOPPED: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
