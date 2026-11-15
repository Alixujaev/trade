"""backtest/swf.py: SW-F broad-index time-series trend timing (predeclaration artifacts/swf/predeclaration.md).

    .venv/Scripts/python.exe -m backtest.swf --out artifacts/swf/run

Rule (fixed): at the last XNYS session of each month, LONG SPY if raw close > SMA(200) of raw closes, else CASH.
A switch executes at the next session's raw open through the frozen engine (backtest/v2/engine.py::simulate_targets),
100% or 0%. Benchmarks are the existing B2 (SPY buy-and-hold, primary) and B1 (equal-weight 25, secondary) from
backtest/v2/run.py::run_family. Costs 0 / 5 / 10 bps per side. Data: the existing Stage R and Stage H snapshots,
spliced only if their 2021-2022 overlap is identical; otherwise the predeclared fallback (separate P1 / P2 runs,
chained by Addendum A). OFFLINE (socket connections refused). Nothing in backtest/v2 is
modified. SPY is a research proxy, not a Shariah-screened instrument.
"""

from __future__ import annotations

import argparse
from datetime import date
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import socket
import sys

import numpy as np

from acquisition.contract import ROOT_DIR
from backtest.v2 import engine as en
from backtest.v2 import metrics as mt
from backtest.v2 import run as v2run
from backtest.v2.data import BENCHMARK_SYMBOL, MarketData, load_stage_h, load_stage_r
from backtest.v2.forward import lf_sha256

SMA_N = 200
LONG, CASH = "LONG", "CASH"
PREDECLARATION = "artifacts/swf/predeclaration.md"
ELIGIBLE = (date(2016, 11, 1), date(2026, 6, 2))
SUBPERIODS = {"P1": (date(2016, 11, 1), date(2022, 12, 30)), "P2": (date(2023, 1, 3), date(2026, 6, 2))}
SPLICE_LAST_R = date(2022, 12, 30)
GATE_MDD_RATIO = 0.75
QUARTER_BAND = 0.05
EPISODE_MIN, BEAR_MIN = 0.10, 0.20
COSTS = v2run.COSTS
LABEL = "research proxy (SPY), not a Shariah-screened instrument — historical backtest on known data — not forward evidence"


class SwfError(RuntimeError):
    pass


def _refuse(*_a, **_k):
    raise RuntimeError("network access is forbidden during the SW-F run")


# ------------------------------------------------------------------ signal (pure)

def swf_signal(close: np.ndarray, t: int) -> str:
    """LONG iff close[t] > mean(close[t-199..t]); fewer than 200 closes or any missing close in the window -> CASH.
    Reads only close[:t+1]."""
    if t < 0 or t + 1 < SMA_N:
        return CASH
    w = close[t - SMA_N + 1: t + 1]
    if np.isnan(w).any():
        return CASH
    return LONG if close[t] > math.fsum(w) / SMA_N else CASH


def sma(close: np.ndarray, t: int) -> float | None:
    if t + 1 < SMA_N or np.isnan(close[t - SMA_N + 1: t + 1]).any():
        return None
    return math.fsum(close[t - SMA_N + 1: t + 1]) / SMA_N


def switch_points(close: np.ndarray, schedule: list[int], initial: str = CASH) -> list[int]:
    """Scheduled sessions whose signal differs from the position held before them (trades only on a change)."""
    out, state = [], initial
    for t in schedule:
        sig = swf_signal(close, t)
        if sig != state:
            out.append(t)
            state = sig
    return out


# ------------------------------------------------------------------ data

def splice(r: MarketData, h: MarketData, last_r: date = SPLICE_LAST_R) -> tuple[MarketData | None, dict]:
    """Stage R rows <= last_r, Stage H rows after; only if every overlapping open/close/q/d is identical."""
    if r.tickers != h.tickers:
        return None, {"identical": False, "reason": "ticker lists differ"}
    overlap = sorted(set(r.sessions) & set(h.sessions))
    if not overlap or overlap[-1] != last_r or r.sessions[-1] != last_r:
        return None, {"identical": False, "reason": "unexpected overlap boundary"}
    ir = [r.index_of(s) for s in overlap]
    ih = [h.index_of(s) for s in overlap]
    diffs = {}
    for name in ("open", "close", "q", "d"):
        a, b = getattr(r, name)[ir], getattr(h, name)[ih]
        bad = ~((a == b) | (np.isnan(a) & np.isnan(b)))
        if bad.any():
            rows, cols = np.nonzero(bad)
            diffs[name] = [{"session": overlap[i].isoformat(), "ticker": r.tickers[j], "stage_r": float(a[i, j]),
                            "stage_h": float(b[i, j])} for i, j in list(zip(rows, cols))[:50]]
            diffs[name + "_count"] = int(bad.sum())
    report = {"overlap_first": overlap[0].isoformat(), "overlap_last": overlap[-1].isoformat(),
              "overlap_sessions": len(overlap), "symbols": len(r.tickers), "identical": not diffs, "differences": diffs}
    if diffs:
        return None, report
    k = h.index_of(last_r) + 1
    data = MarketData(r.sessions + h.sessions[k:], r.tickers, np.vstack([r.open, h.open[k:]]),
                      np.vstack([r.close, h.close[k:]]), np.vstack([r.q, h.q[k:]]), np.vstack([r.d, h.d[k:]]))
    return data, report


# ------------------------------------------------------------------ simulation

def simulate_swf(st: v2run.Setup, s: float, data: MarketData | None = None, upto: int | None = None) -> en.Result:
    data = data or st.data
    spy = data.col(BENCHMARK_SYMBOL)
    close = data.close[:, spy]
    if data.sessions[st.seg_first - 1].month == data.sessions[st.seg_first].month:
        raise SwfError("the session before the segment must be a month-end (first signal close)")
    switches = switch_points(close, st.month)
    return en.simulate_targets(data, lambda t: {spy: 1.0} if swf_signal(close, t) == LONG else {}, switches, s,
                               st.seg_first, st.seg_last, "SW-F", upto)


def monthly_record(st: v2run.Setup) -> list[dict]:
    spy = st.data.col(BENCHMARK_SYMBOL)
    close = st.data.close[:, spy]
    out, state = [], CASH
    for t in st.month:
        sig = swf_signal(close, t)
        out.append({"close_session": st.data.sessions[t].isoformat(), "close": float(close[t]), "sma200": sma(close, t),
                    "signal": sig, "action": ("ENTER" if sig == LONG else "EXIT") if sig != state else "HOLD",
                    "execute_at_open": st.data.sessions[t + 1].isoformat() if sig != state else None})
        state = sig
    return out


# ------------------------------------------------------------------ diagnostics (pure)

def _sharpe(r: np.ndarray):
    v = mt._sharpe(r)
    return v if isinstance(v, float) else None


def _curve_mdd(r: np.ndarray) -> float:
    return mt._mdd(np.concatenate([[1.0], np.cumprod(1.0 + r)]))


def drawdown_detail(r: np.ndarray, sessions: list[str]) -> dict:
    """Max drawdown with peak/trough dates and the longest underwater spell (sessions from a peak to its recovery)."""
    curve = np.concatenate([[1.0], np.cumprod(1.0 + r)])
    labels = ["(start)"] + list(sessions)
    peak = np.maximum.accumulate(curve)
    dd = 1.0 - curve / peak
    tr = int(np.argmax(dd))
    pk = int(np.argmax(curve[:tr + 1] == peak[tr])) if tr else 0
    longest, cur_start = (0, None, None), None
    for i in range(len(curve)):
        if curve[i] >= peak[i]:
            if cur_start is not None and i - cur_start > longest[0]:
                longest = (i - cur_start, labels[cur_start], labels[i])
            cur_start = None
        elif cur_start is None:
            cur_start = i - 1
    if cur_start is not None and len(curve) - 1 - cur_start > longest[0]:
        longest = (len(curve) - 1 - cur_start, labels[cur_start], None)
    return {"max_drawdown": float(dd[tr]), "peak": labels[pk], "trough": labels[tr],
            "longest_underwater_sessions": longest[0], "longest_underwater_from_peak": longest[1],
            "longest_underwater_recovered_on": longest[2]}


def calendar_years(series: dict[str, np.ndarray], sessions: list[str], first: str, last: str) -> dict:
    out = {}
    for y in sorted({s[:4] for s in sessions}):
        idx = [i for i, s in enumerate(sessions) if s.startswith(y)]
        full = not (y == first[:4] or y == last[:4])
        row = {"sessions": len(idx), "label": "full" if full else f"partial ({sessions[idx[0]]}..{sessions[idx[-1]]})"}
        for name, r in series.items():
            row[name] = {"return": float(np.prod(1.0 + r[idx]) - 1.0), "max_drawdown": _curve_mdd(r[idx])}
        out[y] = row
    return out


def quarter_regimes(spy_levels: np.ndarray, sessions: list[str], series: dict[str, np.ndarray],
                    band: float = QUARTER_BAND) -> dict:
    """spy_levels[0] is the level at the close before sessions[0]; spy_levels[i+1] at sessions[i]."""
    qkey = [f"{s[:4]}-Q{(int(s[5:7]) - 1) // 3 + 1}" for s in sessions]
    quarters, rows = list(dict.fromkeys(qkey)), []
    for q in quarters:
        idx = [i for i, k in enumerate(qkey) if k == q]
        spy_q = float(spy_levels[idx[-1] + 1] / spy_levels[idx[0]] - 1.0)
        cls = "bull" if spy_q > band else "bear" if spy_q < -band else "sideways"
        rows.append({"quarter": q, "sessions": len(idx), "spy_tr_return": spy_q, "regime": cls,
                     **{n: float(np.prod(1.0 + r[idx]) - 1.0) for n, r in series.items()}})
    summary = {}
    for cls in ("bull", "sideways", "bear"):
        sel = [x for x in rows if x["regime"] == cls]
        summary[cls] = {"quarters": len(sel), **{
            n: {"compounded": float(np.prod([1.0 + x[n] for x in sel]) - 1.0) if sel else 0.0,
                "mean_quarterly": float(np.mean([x[n] for x in sel])) if sel else None} for n in series}}
        if sel and "SW-F" in series and "B2" in series:
            summary[cls]["quarters_swf_ge_b2"] = sum(x["SW-F"] >= x["B2"] for x in sel)
    return {"rule": f"quarter SPY TR return > +{band:.0%} bull, < -{band:.0%} bear, else sideways",
            "quarters": rows, "summary": summary}


def drawdown_episodes(levels: np.ndarray, labels: list[str], series: dict[str, np.ndarray],
                      min_dd: float = EPISODE_MIN, bear: float = BEAR_MIN) -> list[dict]:
    """Underwater spells of `levels` with max decline >= min_dd. labels[i] names levels[i]; series returns r[i] move
    level i to i+1."""
    eps, pk, tr = [], 0, 0

    def close_ep(rec):
        d = 1.0 - levels[tr] / levels[pk]
        if d >= min_dd:
            eps.append({"type": "bear (>=20%)" if d >= bear else "correction (10-20%)", "peak": labels[pk],
                        "trough": labels[tr], "recovered": labels[rec] if rec is not None else None,
                        "spy_tr_drawdown": float(d), "sessions_peak_to_trough": tr - pk,
                        **{f"{n}_peak_to_trough": float(np.prod(1.0 + r[pk:tr]) - 1.0) for n, r in series.items()}})

    for i in range(1, len(levels)):
        if levels[i] >= levels[pk]:
            close_ep(i)
            pk = tr = i
        elif levels[i] < levels[tr]:
            tr = i
    close_ep(None)
    return eps


def holding_spells(fills: list[dict], sessions: list[str], last: str) -> dict:
    pos = {s: i for i, s in enumerate(sessions)}
    spells, start = [], None
    for f in fills:
        if f["side"] == "buy" and start is None:
            start = f["session"]
        elif f["side"] == "sell" and start is not None:
            spells.append({"entry_open": start, "exit_open": f["session"], "sessions": pos[f["session"]] - pos[start],
                           "censored": False})
            start = None
    if start is not None:
        spells.append({"entry_open": start, "exit_open": None, "sessions": pos[last] - pos[start] + 1, "censored": True})
    d = [x["sessions"] for x in spells]
    return {"spells": spells, "mean_sessions": float(np.mean(d)) if d else None,
            "median_sessions": float(np.median(d)) if d else None}


def gate(full5: dict, full10: dict, sub5: dict) -> dict:
    def ba(m):
        return m["SW-F"]["max_drawdown"] <= GATE_MDD_RATIO * m["B2"]["max_drawdown"]

    def bb(m):
        a, b = m["SW-F"]["sharpe"], m["B2"]["sharpe"]
        return a is not None and b is not None and a >= b

    res = {"B-a_5bps": ba(full5), "B-b_5bps": bb(full5), "B-a_10bps": ba(full10), "B-b_10bps": bb(full10),
           "B-c_5bps": {p: ba(m) or bb(m) for p, m in sub5.items()}}
    c_ok = all(res["B-c_5bps"].values())
    if res["B-a_5bps"] and res["B-b_5bps"] and c_ok and res["B-a_10bps"] and res["B-b_10bps"]:
        res["decision"] = "PROMISING"
    elif not res["B-a_5bps"] and not res["B-b_5bps"]:
        res["decision"] = "FAIL"
    else:
        res["decision"] = "INCONCLUSIVE"
    return res


# ------------------------------------------------------------------ checks on the real run

def pit_checks(st: v2run.Setup, res: en.Result) -> dict:
    spy = st.data.col(BENCHMARK_SYMBOL)
    close = st.data.close[:, spy]
    trunc_ok, perturb_ok = True, True
    for t in st.month:
        sig = swf_signal(close, t)
        trunc_ok &= swf_signal(st.data.truncate(t).close[:, spy], t) == sig
        c2 = close.copy()
        c2[t + 1:] *= 1.37
        perturb_ok &= swf_signal(c2, t) == sig
    switches = set(switch_points(close, st.month))
    pos = {s.isoformat(): i for i, s in enumerate(st.data.sessions)}
    exec_ok = all(pos[f["session"]] - 1 in switches and f["price"] == st.data.open[pos[f["session"]], spy]
                  for f in res.fills)
    return {"truncation_invariance": bool(trunc_ok), "future_perturbation_invariance": bool(perturb_ok),
            "fills_at_next_open_after_switch_close": bool(exec_ok), "fills": len(res.fills),
            "all_pass": bool(trunc_ok and perturb_ok and exec_ok)}


# ------------------------------------------------------------------ run

def _slice(r: np.ndarray, sessions: list[str], a: date, b: date) -> np.ndarray:
    return r[[i for i, s in enumerate(sessions) if a.isoformat() <= s <= b.isoformat()]]


def chain(parts: list[en.Result], label: str) -> en.Result:
    """Predeclaration Addendum A: segment results concatenated in date order as one return series. Later segments'
    dollar values are rescaled by the preceding ending equity / E0, so daily returns are unchanged."""
    eq, fills, execs, decs, eps, expo, wts, nh, sess = [], [], [], [], [], [], [], [], []
    divs = costs = 0.0
    flows: dict[str, float] = {}
    scale, rebal, pre = 1.0, 0, en.E0
    for p in parts:
        eq += [e * scale for e in p.equity]
        pre = p.pre_liq_last * scale
        fills += p.fills
        execs += p.executions
        decs += p.decisions
        eps += p.episodes
        expo += p.exposure
        wts += p.weights
        nh += p.n_held
        sess += p.sessions
        divs += p.dividends * scale
        costs += p.costs * scale
        for t, v in p.flows.items():
            flows[t] = flows.get(t, 0.0) + v * scale
        rebal += p.rebalances
        scale = eq[-1] / en.E0
    return en.Result(label, parts[0].s, eq, pre, expo, wts, nh, fills, execs, decs, divs, costs, dict(sorted(flows.items())),
                     eps, rebal, sess)


def analyse(segs: list[dict], res: dict[str, dict[str, en.Result]]) -> dict:
    """segs: per segment {"id", "st", "results"}; res: chained full-period results per cost."""
    sessions = res["5bps"]["SW-F"].sessions
    levels, labels = [], []
    for g in segs:
        st, spy = g["st"], g["st"].data.col(BENCHMARK_SYMBOL)
        lv = st.tr[st.seg_first - 1: st.seg_last + 1, spy]
        if not levels:
            levels, labels = list(lv), [st.data.sessions[st.seg_first - 1].isoformat()]
        else:
            levels += list(lv[1:] / lv[0] * levels[-1])
        labels += g["results"]["5bps"]["SW-F"].sessions
    spy_levels = np.array(levels)
    out = {}
    for c in COSTS:
        r = {k: mt.returns(v) for k, v in res[c].items()}
        full = {k: {"sharpe": _sharpe(x), "max_drawdown": _curve_mdd(x)} for k, x in r.items()}
        sub = {p: {k: {"sharpe": _sharpe(_slice(x, sessions, a, b)), "max_drawdown": _curve_mdd(_slice(x, sessions, a, b)),
                       "return": float(np.prod(1.0 + _slice(x, sessions, a, b)) - 1.0)} for k, x in r.items()}
               for p, (a, b) in SUBPERIODS.items()}
        t, p = mt.hac_t(r["SW-F"] - r["B2"])
        spells = []
        for g in segs:
            sw = g["results"][c]["SW-F"]
            spells += [dict(x, segment=g["id"]) for x in holding_spells(sw.fills, sw.sessions, sw.sessions[-1])["spells"]]
        d = [x["sessions"] for x in spells]
        out[c] = {
            "full": full, "subperiods": sub,
            "hac_vs_b2": {"t": t, "p": p, "mean_daily_difference_annualised": float(np.mean(r["SW-F"] - r["B2"]) * mt.ANN),
                          "note": "diagnostic only; not part of the decision gate"},
            "calendar_years": calendar_years(r, sessions, sessions[0], sessions[-1]),
            "regimes_quarterly": quarter_regimes(spy_levels, sessions, r),
            "drawdown_episodes": drawdown_episodes(spy_levels, labels, r),
            "drawdown_detail": {k: drawdown_detail(x, sessions) for k, x in r.items()},
            "holding": {"spells": spells, "mean_sessions": float(np.mean(d)) if d else None,
                        "median_sessions": float(np.median(d)) if d else None,
                        "note": "a spell open at a segment end is censored there (each segment ends with liquidation)"},
            "time_in_market": float(np.mean([n > 0 for n in res[c]["SW-F"].n_held])),
        }
    m = [dict(x, segment=g["id"]) for g in segs for x in monthly_record(g["st"])]
    out["signals"] = {"monthly": m, "month_ends_evaluated": len(m), "long_signals": sum(x["signal"] == LONG for x in m),
                      "entries": sum(x["action"] == "ENTER" for x in m), "exits": sum(x["action"] == "EXIT" for x in m),
                      "switches": sum(x["action"] != "HOLD" for x in m),
                      "notes": ["each segment starts flat, so a LONG signal at a segment's first decision close is an ENTER",
                                "a decision at a segment's last close is discarded (engine §8.15)"]}
    out["gate"] = gate(out["5bps"]["full"], out["10bps"]["full"], {p: v for p, v in out["5bps"]["subperiods"].items()})
    return out


def run_segment(seg_id: str, data: MarketData, first: date, last: date) -> dict:
    j = data.col(BENCHMARK_SYMBOL)
    k0, k1 = data.index_of(first) - SMA_N, data.index_of(last)
    if k0 < 0 or np.isnan(data.open[k0:k1 + 1, j]).any() or np.isnan(data.close[k0:k1 + 1, j]).any():
        raise SwfError(f"{seg_id}: SPY has a missing bar in the warm-up or segment")
    st = v2run.Setup(data, {"id": seg_id, "first": first, "last": last})
    results = {c: {"SW-F": simulate_swf(st, s), "B1": v2run.run_family(st, "B1", s), "B2": v2run.run_family(st, "B2", s)}
               for c, s in COSTS.items()}
    determinism = {}
    for c, s in COSTS.items():
        r1, r2 = results[c]["SW-F"], simulate_swf(st, s)
        determinism[c] = r1.fills == r2.fills and r1.equity == r2.equity and r1.decisions == r2.decisions
    pit = pit_checks(st, results["5bps"]["SW-F"])
    if not (pit["all_pass"] and all(determinism.values())):
        raise SwfError(f"{seg_id}: validation failed: pit={pit} determinism={determinism}")
    return {"id": seg_id, "st": st, "results": results, "pit": pit, "determinism": determinism,
            "segment": {"first": first.isoformat(), "last": last.isoformat(), "sessions": st.seg_last - st.seg_first + 1},
            "warmup": {"first": data.sessions[0].isoformat(), "last": data.sessions[st.seg_first - 1].isoformat(),
                       "sessions": st.seg_first}}


def _metrics(res: dict[str, en.Result], zero: dict[str, en.Result] | None) -> dict:
    m = {"SW-F": mt.compute(res["SW-F"], res["B1"], res["B2"]),
         "B1": mt.compute(res["B1"], None, None), "B2": mt.compute(res["B2"], None, None)}
    for k, x in m.items():
        sess = res[k].sessions
        for y, row in x["calendar_years"].items():
            days = [s for s in sess if s.startswith(y)]
            row["label"] = "full" if y not in (sess[0][:4], sess[-1][:4]) else f"partial ({days[0]}..{days[-1]})"
        x["worst_year"]["note"] = "the first and last calendar years of the series are partial"
        x["cost_drag"] = (mt.compute(zero[k], None, None)["cagr"] - x["cagr"]) if zero else 0.0
    return m


def _write_results(base: Path, res: dict[str, dict[str, en.Result]], metrics: dict, prefix: str, files: dict) -> None:
    for c in COSTS:
        for k, r in res[c].items():
            d, key = base / k / c, f"{prefix}{k}/{c}"
            files[f"{key}/metrics.json"] = v2run._dump(d / "metrics.json", metrics[c][k])
            files[f"{key}/decisions.json"] = v2run._dump(d / "decisions.json", r.decisions)
            files[f"{key}/executions.json"] = v2run._dump(d / "executions.json", r.executions)
            files[f"{key}/episodes.json"] = v2run._dump(d / "episodes.json", r.episodes)
            files[f"{key}/fills.csv"] = v2run._csv(
                d / "fills.csv", ["session", "ticker", "side", "shares", "price", "notional", "cost", "lambda", "slot"],
                [[f["session"], f["ticker"], f["side"], f["shares"], f["price"], f["notional"], f["cost"],
                  f.get("lambda"), f.get("slot")] for f in r.fills])
            files[f"{key}/equity.csv"] = v2run._csv(
                d / "equity.csv", ["session", "equity", "exposure", "n_held"],
                [[s, e, x, n] for s, e, x, n in zip(r.sessions, r.equity, r.exposure, r.n_held)])


def run(out: Path) -> dict:
    if out.exists():
        raise SwfError(f"output directory exists (write-once): {out}")
    pre_raw = hashlib.sha256((ROOT_DIR / PREDECLARATION).read_bytes()).hexdigest()
    pre_lf = lf_sha256(ROOT_DIR / PREDECLARATION)
    r, r_info = load_stage_r()
    h, h_info = load_stage_h()
    spliced, splice_rep = splice(r, h)
    if spliced is not None:
        segs = [run_segment("full", spliced, *ELIGIBLE)]
        mode = "spliced"
    else:                                     # predeclared §2 fallback (Addendum A)
        segs = [run_segment("P1", r, *SUBPERIODS["P1"]), run_segment("P2", h, *SUBPERIODS["P2"])]
        mode = "fallback: separate P1 (Stage R) and P2 (Stage H) runs, chained (Addendum A)"
    full = {c: {k: chain([g["results"][c][k] for g in segs], k) for k in ("SW-F", "B1", "B2")} for c in COSTS}
    metrics = {c: _metrics(full[c], full["0bps"] if c != "0bps" else None) for c in COSTS}
    diag = analyse(segs, full)
    tmp = out.parent / f".{out.name}.tmp-{os.getpid()}"
    if tmp.exists():
        shutil.rmtree(tmp)
    try:
        files: dict[str, str] = {}
        _write_results(tmp / "full", full, metrics, "full/", files)
        if len(segs) > 1:
            for g in segs:
                gm = {c: _metrics(g["results"][c], g["results"]["0bps"] if c != "0bps" else None) for c in COSTS}
                _write_results(tmp / g["id"], g["results"], gm, f"{g['id']}/", files)
        files["diagnostics.json"] = v2run._dump(tmp / "diagnostics.json", diag)
        summary = {
            "task": "SW-F historical backtest", "label": LABEL, "mode": mode,
            "decision": diag["gate"]["decision"], "gate": diag["gate"],
            "predeclaration": {"path": PREDECLARATION, "sha256_raw": pre_raw, "sha256_lf": pre_lf},
            "eligible": {"first": ELIGIBLE[0].isoformat(), "last": ELIGIBLE[1].isoformat(),
                         "sessions": len(full["5bps"]["SW-F"].sessions)},
            "segments": {g["id"]: {"segment": g["segment"], "warmup": g["warmup"], "pit_checks": g["pit"],
                                   "determinism_in_process": g["determinism"]} for g in segs},
            "headline": {c: {k: {"cagr": metrics[c][k]["cagr"], "total_return": metrics[c][k]["total_return"],
                                 "max_drawdown": metrics[c][k]["max_drawdown"], "sharpe": metrics[c][k]["sharpe"]}
                             for k in ("SW-F", "B1", "B2")} for c in COSTS},
            "reproducibility": {"data": {"stage_r": r_info, "stage_h": h_info, "splice": splice_rep},
                                "git_commit": v2run._git("rev-parse", "HEAD"),
                                "engine_sha256": {f"backtest/v2/{p.name}": v2run._sha_bytes(p.read_bytes())
                                                  for p in sorted((ROOT_DIR / "backtest" / "v2").glob("*.py"))},
                                "swf_sha256": v2run._sha_bytes(Path(__file__).read_bytes()),
                                "environment": v2run.environment()},
            "result_files_sha256": files,
        }
        v2run._dump(tmp / "run_summary.json", summary)
        os.replace(tmp, out)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return summary


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="artifacts/swf/run")
    a = ap.parse_args(argv)
    socket.socket.connect = _refuse
    out = Path(a.out)
    out = out if out.is_absolute() else ROOT_DIR / out
    try:
        s = run(out)
    except SwfError as e:
        print(f"SW-F REFUSED: {e}", file=sys.stderr)
        return 1
    print(json.dumps({"out": str(out), "mode": s["mode"], "decision": s["decision"],
                      "pit_all_pass": all(g["pit_checks"]["all_pass"] for g in s["segments"].values())}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
