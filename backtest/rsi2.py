"""backtest/rsi2.py: RSI(2) mean reversion on SPY (predeclaration artifacts/rsi2/predeclaration.md).

    .venv/Scripts/python.exe -m backtest.rsi2 --out artifacts/rsi2/run

Rule (fixed): daily, on SPY raw closes. FLAT -> ENTER iff C > SMA200 and Wilder RSI(2) < 10; LONG -> EXIT iff
C > SMA5 or RSI(2) > 70. One evaluation per close by state; every action fills at the next session's raw open through
the frozen engine (backtest/v2/engine.py::simulate_targets), 100% or 0%. Benchmarks B2 (primary) and B1 from
backtest/v2/run.py::run_family; costs 0 / 5 / 10 bps per side. Data: Stage R (P1) and Stage H (P2) run separately and
chained (SW-F Addendum A method). OFFLINE (socket connections refused). Nothing in backtest/v2 or backtest/swf.py is
modified. SPY is a research proxy, not a Shariah-screened instrument. Same economic mechanism as the STOPPED V2-STR
family (short-horizon reversal); see the predeclaration §0.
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
from backtest import swf
from backtest.v2 import engine as en
from backtest.v2 import metrics as mt
from backtest.v2 import run as v2run
from backtest.v2.data import BENCHMARK_SYMBOL, MarketData, load_stage_h, load_stage_r
from backtest.v2.forward import lf_sha256

RSI_N, ENTRY_RSI, EXIT_RSI, TREND_N, EXIT_SMA_N = 2, 10.0, 70.0, 200, 5
FLAT, LONG, ENTER, EXIT = "FLAT", "LONG", "ENTER", "EXIT"
PREDECLARATION = "artifacts/rsi2/predeclaration.md"
SUBPERIODS = swf.SUBPERIODS                      # P1 2016-11-01..2022-12-30, P2 2023-01-03..2026-06-02
COSTS = v2run.COSTS
MIN_TRADES, GATE_MDD_RATIO, EXCLUDE_BEST = 30, 0.75, 5
STRAT = "RSI2"
LABEL = ("research proxy (SPY), not a Shariah-screened instrument — historical backtest on known data — same "
         "mechanism family as the STOPPED V2-STR (short-horizon reversal) — not forward evidence")


class Rsi2Error(RuntimeError):
    pass


def _refuse(*_a, **_k):
    raise RuntimeError("network access is forbidden during the RSI(2) run")


# ------------------------------------------------------------------ indicators (pure)

def sma(close: np.ndarray, t: int, n: int) -> float | None:
    if t < 0 or t + 1 < n:
        return None
    w = close[t - n + 1: t + 1]
    if np.isnan(w).any():
        return None
    return math.fsum(w) / n


def rsi_wilder(close: np.ndarray, n: int = RSI_N) -> np.ndarray:
    """Wilder RSI; out[k] uses close[0..k] only. NaN before k = n or from the first missing close onward."""
    out = np.full(len(close), np.nan)
    ag = al = None
    gains, losses = [], []
    for k in range(1, len(close)):
        if math.isnan(close[k]) or math.isnan(close[k - 1]):
            break
        d = close[k] - close[k - 1]
        g, l = max(d, 0.0), max(-d, 0.0)
        if ag is None:
            gains.append(g)
            losses.append(l)
            if len(gains) < n:
                continue
            ag, al = sum(gains) / n, sum(losses) / n
        else:
            ag, al = (ag * (n - 1) + g) / n, (al * (n - 1) + l) / n
        out[k] = 50.0 if ag == 0.0 and al == 0.0 else 100.0 if al == 0.0 else 100.0 - 100.0 / (1.0 + ag / al)
    return out


def step(state: str, c: float, sma200: float | None, sma5: float | None, rsi: float) -> str | None:
    """One close of the state machine: the action, or None."""
    if state == FLAT:
        if sma200 is not None and not math.isnan(rsi) and c > sma200 and rsi < ENTRY_RSI:
            return ENTER
        return None
    if (sma5 is not None and c > sma5) or (not math.isnan(rsi) and rsi > EXIT_RSI):
        return EXIT
    return None


def rsi2_actions(close: np.ndarray, first: int, last: int) -> tuple[list[tuple[int, str]], list[dict]]:
    """Evaluate closes first-1 .. last-1 (decision at the segment's last close is never made); start FLAT."""
    rsi = rsi_wilder(close)
    state, actions, trace = FLAT, [], []
    for t in range(first - 1, last):
        s200, s5 = sma(close, t, TREND_N), sma(close, t, EXIT_SMA_N)
        a = step(state, float(close[t]), s200, s5, float(rsi[t]))
        trace.append({"t": t, "state": state, "close": float(close[t]), "sma200": s200, "sma5": s5,
                      "rsi2": None if math.isnan(rsi[t]) else float(rsi[t]), "action": a,
                      "blocked_by_sma200": state == FLAT and not math.isnan(rsi[t]) and rsi[t] < ENTRY_RSI
                      and s200 is not None and close[t] <= s200})
        if a is not None:
            actions.append((t, a))
            state = LONG if a == ENTER else FLAT
    return actions, trace


# ------------------------------------------------------------------ simulation

def simulate_rsi2(st: v2run.Setup, s: float, data: MarketData | None = None) -> en.Result:
    data = data or st.data
    spy = data.col(BENCHMARK_SYMBOL)
    actions, _ = rsi2_actions(data.close[:, spy], st.seg_first, st.seg_last)
    kind = dict(actions)
    return en.simulate_targets(data, lambda t: {spy: 1.0} if kind[t] == ENTER else {}, [t for t, _ in actions], s,
                               st.seg_first, st.seg_last, STRAT)


def pit_checks(st: v2run.Setup, res: en.Result) -> dict:
    """Indicator values and actions at every evaluated close are unchanged by truncation at that close and by
    perturbing every later close; every fill is at the open right after an action close."""
    spy = st.data.col(BENCHMARK_SYMBOL)
    close = st.data.close[:, spy]
    actions, trace = rsi2_actions(close, st.seg_first, st.seg_last)
    trunc_ok = perturb_ok = True
    for row in trace:
        t = row["t"]
        for c2 in (close[:t + 1].copy(), np.concatenate([close[:t + 1], close[t + 1:] * 1.37 + 3.0])):
            r2 = rsi_wilder(c2)[t]
            a2 = step(row["state"], float(c2[t]), sma(c2, t, TREND_N), sma(c2, t, EXIT_SMA_N), float(r2))
            same = a2 == row["action"] and ((math.isnan(r2) and row["rsi2"] is None) or r2 == row["rsi2"])
            if len(c2) == t + 1:
                trunc_ok &= same
            else:
                perturb_ok &= same
    act = {t for t, _ in actions}
    pos = {s.isoformat(): i for i, s in enumerate(st.data.sessions)}
    exec_ok = all(pos[f["session"]] - 1 in act and f["price"] == st.data.open[pos[f["session"]], spy] for f in res.fills)
    return {"closes_evaluated": len(trace), "truncation_invariance": bool(trunc_ok),
            "future_perturbation_invariance": bool(perturb_ok), "fills_at_next_open_after_action_close": bool(exec_ok),
            "fills": len(res.fills), "all_pass": bool(trunc_ok and perturb_ok and exec_ok)}


def run_segment(seg_id: str, data: MarketData, first: date, last: date) -> dict:
    j = data.col(BENCHMARK_SYMBOL)
    k0, k1 = data.index_of(first) - TREND_N, data.index_of(last)
    if k0 < 0 or np.isnan(data.open[k0:k1 + 1, j]).any() or np.isnan(data.close[:k1 + 1, j]).any():
        raise Rsi2Error(f"{seg_id}: SPY has a missing bar in the warm-up or segment")
    st = v2run.Setup(data, {"id": seg_id, "first": first, "last": last})
    results = {c: {STRAT: simulate_rsi2(st, s), "B1": v2run.run_family(st, "B1", s), "B2": v2run.run_family(st, "B2", s)}
               for c, s in COSTS.items()}
    determinism = {}
    for c, s in COSTS.items():
        r1, r2 = results[c][STRAT], simulate_rsi2(st, s)
        determinism[c] = r1.fills == r2.fills and r1.equity == r2.equity and r1.decisions == r2.decisions
    pit = pit_checks(st, results["5bps"][STRAT])
    if not (pit["all_pass"] and all(determinism.values())):
        raise Rsi2Error(f"{seg_id}: validation failed: pit={pit} determinism={determinism}")
    _, trace = rsi2_actions(data.close[:, j], st.seg_first, st.seg_last)
    return {"id": seg_id, "st": st, "results": results, "pit": pit, "determinism": determinism, "trace": trace,
            "segment": {"first": first.isoformat(), "last": last.isoformat(), "sessions": st.seg_last - st.seg_first + 1},
            "warmup": {"first": data.sessions[0].isoformat(), "last": data.sessions[st.seg_first - 1].isoformat(),
                       "sessions": st.seg_first}}


# ------------------------------------------------------------------ trade diagnostics (pure)

def trades_from(res: en.Result, sessions: list[str]) -> list[dict]:
    pos = {s: i for i, s in enumerate(sessions)}
    out = []
    for ep in res.episodes:
        seg_end = ep["end"].endswith(" (segment end)")
        end = ep["end"].replace(" (segment end)", "")
        held = pos[end] - pos[ep["start"]] + (1 if seg_end else 0)
        out.append({"entry_open": ep["start"], "exit_open": None if seg_end else end, "closed_by_segment_end": seg_end,
                    "sessions": held, "net_return": ep["inflow"] / ep["outflow"] - 1.0, "pnl": ep["inflow"] - ep["outflow"]})
    return out


def trade_stats(trades: list[dict]) -> dict:
    r = [x["net_return"] for x in trades]
    if not r:
        return {"n": 0}
    wins, losses = [x for x in r if x > 0], [x for x in r if x <= 0]
    gp, gl = sum(wins), sum(x for x in r if x < 0)        # on trade returns: P1 and P2 start from separate capital
    order = sorted(range(len(r)), key=lambda i: (-r[i], trades[i]["entry_open"]))
    excl = {str(k): float(np.prod([1.0 + r[i] for i in order[k:]]) - 1.0) for k in (0, 1, 3, 5, 10)}
    streak = best_streak = 0
    for x in r:
        streak = streak + 1 if x <= 0 else 0
        best_streak = max(best_streak, streak)
    h = [x["sessions"] for x in trades]
    buckets = {"1": 0, "2": 0, "3": 0, "4-5": 0, "6-10": 0, ">10": 0}
    for v in h:
        buckets["1" if v <= 1 else "2" if v == 2 else "3" if v == 3 else "4-5" if v <= 5 else "6-10" if v <= 10 else ">10"] += 1
    return {"n": len(r), "mean_net_return": float(np.mean(r)), "median_net_return": float(np.median(r)),
            "std_net_return": float(np.std(r, ddof=1)) if len(r) > 1 else None,
            "win_rate": len(wins) / len(r), "avg_win": float(np.mean(wins)) if wins else None,
            "avg_loss": float(np.mean(losses)) if losses else None,
            "profit_factor_on_returns": gp / abs(gl) if gl < 0 else None, "compounded_all": excl["0"],
            "compounded_excluding_best": {k: v for k, v in excl.items() if k != "0"},
            "longest_losing_streak": best_streak, "holding_mean_sessions": float(np.mean(h)),
            "holding_median_sessions": float(np.median(h)), "holding_buckets": buckets,
            "best_10": [trades[i] for i in order[:10]], "worst_10": [trades[i] for i in order[::-1][:10]]}


def gate(m5: dict, m10: dict, sub5: dict, n_closed: int, mean_trade_10: float | None, excl_best5: float) -> dict:
    g1 = m5[STRAT]["sharpe"] is not None and m5["B2"]["sharpe"] is not None and m5[STRAT]["sharpe"] >= m5["B2"]["sharpe"]
    g1_10 = (m10[STRAT]["sharpe"] is not None and m10["B2"]["sharpe"] is not None
             and m10[STRAT]["sharpe"] >= m10["B2"]["sharpe"])
    trade10_pos = mean_trade_10 is not None and mean_trade_10 > 0
    res = {"N_closed_trades": n_closed, "N_ok": n_closed >= MIN_TRADES, "G1": g1,
           "G2": m5[STRAT]["max_drawdown"] <= GATE_MDD_RATIO * m5["B2"]["max_drawdown"],
           "G3": g1_10 and trade10_pos, "G3_detail": {"G1_at_10bps": g1_10, "mean_trade_10bps_positive": trade10_pos},
           "G4": excl_best5 > 0, "G5": {p: (v[STRAT]["sharpe"] is not None and v["B2"]["sharpe"] is not None
                                            and v[STRAT]["sharpe"] >= v["B2"]["sharpe"]) for p, v in sub5.items()}}
    g5 = all(res["G5"].values())
    if (res["N_ok"] and not g1) or not trade10_pos or not res["G4"]:
        res["decision"] = "FAIL"
    elif res["N_ok"] and g1 and res["G2"] and res["G3"] and res["G4"] and g5:
        res["decision"] = "PROMISING"
    else:
        res["decision"] = "INCONCLUSIVE"
    return res


# ------------------------------------------------------------------ analysis

def _metrics(res: dict[str, en.Result], zero: dict[str, en.Result] | None) -> dict:
    m = {STRAT: mt.compute(res[STRAT], res["B1"], res["B2"]),
         "B1": mt.compute(res["B1"], None, None), "B2": mt.compute(res["B2"], None, None)}
    for k, x in m.items():
        sess = res[k].sessions
        for y, row in x["calendar_years"].items():
            days = [s for s in sess if s.startswith(y)]
            row["label"] = "full" if y not in (sess[0][:4], sess[-1][:4]) else f"partial ({days[0]}..{days[-1]})"
        x["worst_year"]["note"] = "the first and last calendar years of the series are partial"
        x["cost_drag"] = (mt.compute(zero[k], None, None)["cagr"] - x["cagr"]) if zero else 0.0
    return m


def analyse(segs: list[dict], full: dict[str, dict[str, en.Result]]) -> dict:
    sessions = full["5bps"][STRAT].sessions
    levels, labels = [], []
    for g in segs:
        st, spy = g["st"], g["st"].data.col(BENCHMARK_SYMBOL)
        lv = st.tr[st.seg_first - 1: st.seg_last + 1, spy]
        if not levels:
            levels, labels = list(lv), [st.data.sessions[st.seg_first - 1].isoformat()]
        else:
            levels += list(lv[1:] / lv[0] * levels[-1])
        labels += g["results"]["5bps"][STRAT].sessions
    spy_levels = np.array(levels)
    out = {}
    for c in COSTS:
        r = {k: mt.returns(v) for k, v in full[c].items()}
        fm = {k: {"sharpe": swf._sharpe(x), "max_drawdown": swf._curve_mdd(x)} for k, x in r.items()}
        sub = {p: {k: {"sharpe": swf._sharpe(swf._slice(x, sessions, a, b)),
                       "max_drawdown": swf._curve_mdd(swf._slice(x, sessions, a, b)),
                       "return": float(np.prod(1.0 + swf._slice(x, sessions, a, b)) - 1.0)} for k, x in r.items()}
               for p, (a, b) in SUBPERIODS.items()}
        trades = [dict(t, segment=g["id"]) for g in segs
                  for t in trades_from(g["results"][c][STRAT], g["results"][c][STRAT].sessions)]
        t_, p_ = mt.hac_t(r[STRAT] - r["B2"])
        eps = swf.drawdown_episodes(spy_levels, labels, r)
        for e in eps:
            inside = [x for x in trades if e["peak"] < x["entry_open"] <= (e["recovered"] or "9999")]
            e["rsi2_trades_entered"] = len(inside)
            e["rsi2_trades_compounded"] = float(np.prod([1 + x["net_return"] for x in inside]) - 1.0) if inside else 0.0
        qr = swf.quarter_regimes(spy_levels, sessions, r)
        for cls, v in qr["summary"].items():
            sel = [x for x in qr["quarters"] if x["regime"] == cls]
            v["quarters_rsi2_ge_b2"] = sum(x[STRAT] >= x["B2"] for x in sel)
        out[c] = {"full": fm, "subperiods": sub,
                  "hac_vs_b2": {"t": t_, "p": p_, "mean_daily_difference_annualised": float(np.mean(r[STRAT] - r["B2"]) * mt.ANN),
                                "note": "diagnostic only; not part of the decision gate"},
                  "calendar_years": swf.calendar_years(r, sessions, sessions[0], sessions[-1]),
                  "regimes_quarterly": qr, "drawdown_episodes": eps,
                  "drawdown_detail": {k: swf.drawdown_detail(x, sessions) for k, x in r.items()},
                  "time_in_market": float(np.mean([n > 0 for n in full[c][STRAT].n_held])),
                  "trades": trades, "trade_stats": trade_stats(trades)}
    # signal-level diagnostics (cost independent)
    entries, ex_div, blocked, per_year = [], 0, 0, {}
    for g in segs:
        st, spy = g["st"], g["st"].data.col(BENCHMARK_SYMBOL)
        for row in g["trace"]:
            blocked += row["blocked_by_sma200"]
            if row["action"] == ENTER:
                s = st.data.sessions[row["t"]].isoformat()
                entries.append((g["id"], row["t"], s))
                per_year[s[:4]] = per_year.get(s[:4], 0) + 1
                ex_div += bool(st.data.d[row["t"], spy])
    gaps = [b[1] - a[1] for a, b in zip(entries, entries[1:]) if a[0] == b[0]]
    out["signals"] = {
        "closes_evaluated": sum(len(g["trace"]) for g in segs),
        "entries": len(entries), "exits": sum(r["action"] == EXIT for g in segs for r in g["trace"]),
        "entries_per_signal_year": dict(sorted(per_year.items())),
        "entry_gap_sessions": ({"min": int(min(gaps)), "p25": float(np.percentile(gaps, 25)), "median": float(np.median(gaps)),
                                "p75": float(np.percentile(gaps, 75)), "max": int(max(gaps)),
                                "within_10_sessions": sum(x <= 10 for x in gaps)} if gaps else None),
        "flat_closes_rsi_below_10_blocked_by_sma200": int(blocked),
        "entries_on_spy_ex_dividend_close": ex_div,
        "notes": ["each segment starts FLAT", "no decision at a segment's last close; open positions are liquidated"]}
    t5, t10 = out["5bps"]["trade_stats"], out["10bps"]["trade_stats"]
    out["gate"] = gate(out["5bps"]["full"], out["10bps"]["full"], out["5bps"]["subperiods"], t5["n"],
                       t10.get("mean_net_return"), t5["compounded_excluding_best"]["5"] if t5["n"] else -1.0)
    return out


def run(out: Path) -> dict:
    if out.exists():
        raise Rsi2Error(f"output directory exists (write-once): {out}")
    pre_raw = hashlib.sha256((ROOT_DIR / PREDECLARATION).read_bytes()).hexdigest()
    pre_lf = lf_sha256(ROOT_DIR / PREDECLARATION)
    r, r_info = load_stage_r()
    h, h_info = load_stage_h()
    _, splice_rep = swf.splice(r, h)
    segs = [run_segment("P1", r, *SUBPERIODS["P1"]), run_segment("P2", h, *SUBPERIODS["P2"])]
    full = {c: {k: swf.chain([g["results"][c][k] for g in segs], k) for k in (STRAT, "B1", "B2")} for c in COSTS}
    metrics = {c: _metrics(full[c], full["0bps"] if c != "0bps" else None) for c in COSTS}
    diag = analyse(segs, full)
    tmp = out.parent / f".{out.name}.tmp-{os.getpid()}"
    if tmp.exists():
        shutil.rmtree(tmp)
    try:
        files: dict[str, str] = {}
        swf._write_results(tmp / "full", full, metrics, "full/", files)
        for g in segs:
            gm = {c: _metrics(g["results"][c], g["results"]["0bps"] if c != "0bps" else None) for c in COSTS}
            swf._write_results(tmp / g["id"], g["results"], gm, f"{g['id']}/", files)
            files[f"{g['id']}/signal_trace.json"] = v2run._dump(tmp / g["id"] / "signal_trace.json", g["trace"])
        files["diagnostics.json"] = v2run._dump(tmp / "diagnostics.json", diag)
        summary = {
            "task": "RSI(2) mean-reversion historical backtest", "label": LABEL,
            "mode": "separate P1 (Stage R) and P2 (Stage H) runs, chained (SW-F Addendum A method, predeclared)",
            "decision": diag["gate"]["decision"], "gate": diag["gate"],
            "predeclaration": {"path": PREDECLARATION, "sha256_raw": pre_raw, "sha256_lf": pre_lf},
            "eligible": {"first": SUBPERIODS["P1"][0].isoformat(), "last": SUBPERIODS["P2"][1].isoformat(),
                         "sessions": len(full["5bps"][STRAT].sessions)},
            "segments": {g["id"]: {"segment": g["segment"], "warmup": g["warmup"], "pit_checks": g["pit"],
                                   "determinism_in_process": g["determinism"]} for g in segs},
            "headline": {c: {k: {"cagr": metrics[c][k]["cagr"], "total_return": metrics[c][k]["total_return"],
                                 "max_drawdown": metrics[c][k]["max_drawdown"], "sharpe": metrics[c][k]["sharpe"]}
                             for k in (STRAT, "B1", "B2")} for c in COSTS},
            "reproducibility": {"data": {"stage_r": r_info, "stage_h": h_info, "splice": splice_rep},
                                "git_commit": v2run._git("rev-parse", "HEAD"),
                                "engine_sha256": {f"backtest/v2/{p.name}": v2run._sha_bytes(p.read_bytes())
                                                  for p in sorted((ROOT_DIR / "backtest" / "v2").glob("*.py"))},
                                "swf_sha256": v2run._sha_bytes((ROOT_DIR / "backtest" / "swf.py").read_bytes()),
                                "rsi2_sha256": v2run._sha_bytes(Path(__file__).read_bytes()),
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
    ap.add_argument("--out", default="artifacts/rsi2/run")
    a = ap.parse_args(argv)
    socket.socket.connect = _refuse
    out = Path(a.out)
    out = out if out.is_absolute() else ROOT_DIR / out
    try:
        s = run(out)
    except Rsi2Error as e:
        print(f"RSI2 REFUSED: {e}", file=sys.stderr)
        return 1
    print(json.dumps({"out": str(out), "decision": s["decision"],
                      "pit_all_pass": all(g["pit_checks"]["all_pass"] for g in s["segments"].values())}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
