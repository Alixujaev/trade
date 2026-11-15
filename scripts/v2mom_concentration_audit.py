"""scripts/v2mom_concentration_audit.py: V2-MOM trading-day stability and ticker concentration audit (2026-11-15).

    .venv/Scripts/python.exe -m scripts.v2mom_concentration_audit

Arithmetic consolidation on the pinned DAY-19 (research) and DAY-21 (holdout) run artifacts. Nothing is re-simulated,
no engine is run and no market data is read. The design is fixed in the module constants below, before any output was
computed (owner decision 2026-11-15: lightweight protocol, no freeze ceremony).

Label: DERIVED FROM PRIOR OBSERVATION — descriptive arithmetic on reused historical data — outcome-dependent rankings
— survivor universe — not independent or forward evidence. No threshold, decision rule or statistical test exists here.

- Inputs: equity.csv and metrics.json of V2-MOM and B1 per segment and cost, verified by raw SHA-256 against the run
  summaries' `result_files_sha256` (DAY-29 S1/S2 rule). Cross-check citations: DAY-29 T0/T2, DAY-30 O1, DAY-25B D1/D2,
  each verified against its own run-summary pin.
- Day diagnostics: simple active return a = r_MOM - r_B1 and additive contribution c = (dE_MOM - dE_B1)/E0.
- Ticker diagnostics: metrics.json `symbol_pnl_contribution` (net dollar flows per ticker); leave-out is accounting
  subtraction, not a counterfactual.
- Any failed reconciliation raises AuditError and nothing is written. Outputs are written to a temporary directory and
  renamed into place; an existing output directory is never overwritten.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from fractions import Fraction
import json
import math
import os
from pathlib import Path
import shutil
import socket
import statistics
import sys

from acquisition.contract import ROOT_DIR
from scripts.day29_stability import FROZEN_SPEC, Segment, _canon, _dump, _git, _parse_equity, _sha, fingerprint

# ------------------------------------------------------------------ fixed design (plan of 2026-11-15)

LABEL = ("DERIVED FROM PRIOR OBSERVATION — descriptive arithmetic on reused historical data — outcome-dependent "
         "rankings — survivor universe — not independent or forward evidence")
COST_LABELS = {"5bps": "primary analysis (5 bps)",
               "10bps": "secondary cost sensitivity (10 bps) — not primary evidence"}
SEGMENTS: tuple[Segment, ...] = FROZEN_SPEC.segments          # research 2017-02-01..2022-12-30, holdout 2023-01-03..2026-06-02
COSTS = ("5bps", "10bps")
DAY_KS = (1, 3, 5, 10)
TICKER_KS = (1, 2, 5)
BOTTOM_N = 5
UNIVERSE_SIZE = 25
PNL_REL_TOL = 1e-12          # fsum(symbol_pnl_contribution) vs ending - starting; DAY-30 §2 observed ~1e-15
CROSS_TOL = 1e-12            # float sums vs pinned exact-rational DAY-30 totals
DEFAULT_OUT = ROOT_DIR / "artifacts" / "v2mom_concentration_audit"
CITATIONS = {   # path -> (pin manifest, key in its result_files_sha256)
    **{f"artifacts/day29/run/{c}/{t}.json": ("artifacts/day29/run/run_summary.json", f"{c}/{t}.json")
       for c in COSTS for t in ("t0", "t2")},
    **{f"artifacts/day30/run/{c}/o1.json": ("artifacts/day30/run/run_summary.json", f"{c}/o1.json") for c in COSTS},
    **{f"artifacts/day25b/run/{d}.json": ("artifacts/day25b/run/run_summary.json", f"{d}.json") for d in ("d1", "d2")},
}
# docs/v2-mom-holdout-daily-concentration-2026-10-17.md §4 (holdout, 5 bps, additive contribution, 4 d.p.)
DOC_HOLDOUT_5BPS = {"net": 1.9543, "top5": 1.3490, "top10": 2.1250}


class AuditError(RuntimeError):
    pass


def _refuse(*_a, **_k):
    raise RuntimeError("network access is forbidden during the concentration audit")


def _check(cond: bool, what: str, **detail) -> None:
    if not cond:
        raise AuditError(f"{what}: {json.dumps(detail, default=str)}")


# ------------------------------------------------------------------ pure diagnostics (synthetic-tested)

def rank_desc(values: dict[str, float]) -> list[str]:
    """Keys by value descending; ties in ASCII order of the key (deterministic)."""
    return sorted(values, key=lambda k: (-values[k], k))


def daily_series(sessions: list[str], e_mom: list[float], e_b1: list[float], e0: float) -> dict:
    """r = E(d)/E(d-1) - 1 with E(0) = e0 (backtest/v2/metrics.py::returns arithmetic, in float64 scalars)."""
    pm, pb = [e0] + list(e_mom), [e0] + list(e_b1)
    r_m = [pm[i + 1] / pm[i] - 1.0 for i in range(len(sessions))]
    r_b = [pb[i + 1] / pb[i] - 1.0 for i in range(len(sessions))]
    a = [x - y for x, y in zip(r_m, r_b)]
    c = [((pm[i + 1] - pm[i]) - (pb[i + 1] - pb[i])) / e0 for i in range(len(sessions))]
    c_exact = [(Fraction(pm[i + 1]) - Fraction(pm[i]) - Fraction(pb[i + 1]) + Fraction(pb[i])) / Fraction(e0)
               for i in range(len(sessions))]
    return {"sessions": list(sessions), "r_mom": r_m, "r_b1": r_b, "a": a, "c": c, "c_exact": c_exact}


def day_stats(sessions: list[str], x: list[float]) -> dict:
    i_max = max(range(len(x)), key=lambda i: (x[i], -i))
    i_min = min(range(len(x)), key=lambda i: (x[i], i))
    return {"n": len(x), "positive_days": sum(v > 0 for v in x), "negative_days": sum(v < 0 for v in x),
            "zero_days": sum(v == 0 for v in x), "mean": statistics.fmean(x), "median": statistics.median(x),
            "std_sample": statistics.stdev(x), "sum": math.fsum(x),
            "max": {"session": sessions[i_max], "value": x[i_max]},
            "min": {"session": sessions[i_min], "value": x[i_min]},
            "gross_positive": math.fsum(v for v in x if v > 0), "gross_negative": math.fsum(v for v in x if v < 0)}


def day_removal(sessions: list[str], x: list[float], ks=DAY_KS) -> dict:
    """Largest-positive and largest-negative days, removed by descriptive subtraction (not a re-simulation)."""
    vals = dict(zip(sessions, x))
    _check(len(vals) == len(sessions), "duplicate session in day series")
    net, gross_pos, gross_neg = (math.fsum(x), math.fsum(v for v in x if v > 0), math.fsum(v for v in x if v < 0))
    exact_net = sum((Fraction(v) for v in x), Fraction(0))
    best = [s for s in rank_desc(vals) if vals[s] > 0]
    worst = [s for s in rank_desc({s: -v for s, v in vals.items()}) if vals[s] < 0]
    out = {"net": net, "gross_positive": gross_pos, "gross_negative": gross_neg, "best": {}, "worst": {}}
    for side, order, gross in (("best", best, gross_pos), ("worst", worst, gross_neg)):
        for k in ks:
            sel = order[:k]
            removed = math.fsum(vals[s] for s in sel)
            ex_removed = sum((Fraction(vals[s]) for s in sel), Fraction(0))
            remaining = float(exact_net - ex_removed)
            _check(ex_removed + (exact_net - ex_removed) == exact_net, "removal does not reconcile", k=k)
            out[side][str(k)] = {
                "k_requested": k, "k_available": len(sel), "sessions": sel,
                "values": [vals[s] for s in sel], "removed_sum": removed,
                "share_of_net": removed / net if net != 0 else None,
                "share_of_gross_same_sign": removed / gross if gross != 0 else None,
                "remaining_net": remaining,
                "years": {y: sum(s[:4] == y for s in sel) for y in sorted({s[:4] for s in sel})},
            }
    return out


def ticker_concentration(mom: dict[str, float], b1: dict[str, float], universe: list[str], e0: float,
                         ks=TICKER_KS, bottom_n=BOTTOM_N) -> dict:
    """Ticker shares of V2-MOM net dollar P&L and accounting leave-out of the top-k contributors."""
    _check(set(mom) <= set(universe), "V2-MOM ticker outside the universe", extra=sorted(set(mom) - set(universe)))
    _check(set(b1) <= set(universe), "B1 ticker outside the universe", extra=sorted(set(b1) - set(universe)))
    m = {t: float(mom.get(t, 0.0)) for t in universe}
    b = {t: float(b1.get(t, 0.0)) for t in universe}
    ex_m = {t: Fraction(v) for t, v in m.items()}
    ex_b = {t: Fraction(v) for t, v in b.items()}
    tot_m, tot_b = sum(ex_m.values(), Fraction(0)), sum(ex_b.values(), Fraction(0))
    gross_pos = sum((v for v in ex_m.values() if v > 0), Fraction(0))
    abs_tot = sum((abs(v) for v in ex_m.values()), Fraction(0))
    order = rank_desc(m)
    rows = [{"rank": i + 1, "ticker": t, "pnl": m[t], "held": t in mom,
             "share_of_net": float(ex_m[t] / tot_m) if tot_m else None,
             "share_of_gross_positive": float(ex_m[t] / gross_pos) if gross_pos and m[t] > 0 else None,
             "share_of_abs": float(abs(ex_m[t]) / abs_tot) if abs_tot else None,
             "b1_pnl": b[t]} for i, t in enumerate(order)]
    top, leave_out = {}, {}
    for k in ks:
        sel = order[:k]
        rem_m = sum((ex_m[t] for t in sel), Fraction(0))
        rem_b = sum((ex_b[t] for t in sel), Fraction(0))
        _check(rem_m + (tot_m - rem_m) == tot_m, "ticker leave-out does not reconcile", k=k)
        top[str(k)] = {"tickers": sel, "pnl": float(rem_m),
                       "share_of_net": float(rem_m / tot_m) if tot_m else None,
                       "share_of_gross_positive": float(sum((ex_m[t] for t in sel if ex_m[t] > 0), Fraction(0))
                                                        / gross_pos) if gross_pos else None}
        res_m, res_b = tot_m - rem_m, tot_b - rem_b
        leave_out[str(k)] = {
            "removed": sel, "mom_residual_pnl": float(res_m), "mom_residual_return": float(res_m / Fraction(e0)),
            "b1_full_return": float(tot_b / Fraction(e0)),
            "b1_minus_same_tickers_return": float(res_b / Fraction(e0)),
            "excess_vs_b1_full": float((res_m - tot_b) / Fraction(e0)),
            "excess_vs_b1_minus_same_tickers": float((res_m - res_b) / Fraction(e0)),
            "note": "accounting subtraction of realised flows; not what V2-MOM would have earned without these tickers",
        }
    abs_order = sorted(m, key=lambda t: (-abs(m[t]), t))
    return {
        "universe_size": len(universe), "tickers_never_held": sorted(set(universe) - set(mom)),
        "mom_total_pnl": float(tot_m), "b1_total_pnl": float(tot_b),
        "full_excess_return": float((tot_m - tot_b) / Fraction(e0)),
        "mom_gross_positive_pnl": float(gross_pos), "mom_gross_negative_pnl": float(tot_m - gross_pos),
        "hhi_abs_share": float(sum(((abs(v) / abs_tot) ** 2 for v in ex_m.values()), Fraction(0))) if abs_tot else None,
        "top2_abs_share": float(sum((abs(ex_m[t]) for t in abs_order[:2]), Fraction(0)) / abs_tot) if abs_tot else None,
        "rows": rows, "top": top, "bottom": rows[::-1][:bottom_n], "leave_out": leave_out,
    }


# ------------------------------------------------------------------ inputs

PIN_FORMS: dict[str, str] = {}      # rel -> "raw" | "crlf_to_lf"; recorded in run_summary


def _read_pinned(root: Path, rel: str, pins: dict, key: str) -> bytes:
    """Bytes whose SHA-256 equals the pin exactly. A checkout with core.autocrlf=true stores CRLF copies of the LF
    artifacts the engine wrote; such a file is accepted only if replacing every CRLF with LF reproduces the pinned
    hash exactly, and the form that matched is recorded (never silent)."""
    raw = (root / rel).read_bytes()
    lf = raw.replace(b"\r\n", b"\n")
    for form, b in (("raw", raw), ("crlf_to_lf", lf)):
        if key in pins and _sha(b) == pins[key]:
            PIN_FORMS[rel] = form
            return b
    raise AuditError(f"input pin mismatch: {json.dumps({'file': rel, 'expected': pins.get(key), 'raw': _sha(raw), 'crlf_to_lf': _sha(lf)})}")


def load_segment(root: Path, seg: Segment, cost: str) -> dict:
    prov = json.loads((root / seg.run_dir / "run_provenance.json").read_bytes())
    s_bytes = _read_pinned(root, f"{seg.run_dir}/run_summary.json", {"s": prov.get("run_summary_sha256")}, "s")
    summary = json.loads(s_bytes)
    _check({k: summary["segment"].get(k) for k in ("first", "last", "sessions")}
           == {"first": seg.first, "last": seg.last, "sessions": seg.sessions}, "segment definition", segment=seg.id)
    pins, out = summary["result_files_sha256"], {"pins": {}}
    for role, run in (("mom", seg.mom), ("b1", seg.b1)):
        eq_rel, m_rel = f"{seg.run_dir}/{run}/{cost}/equity.csv", f"{seg.run_dir}/{run}/{cost}/metrics.json"
        eq_b = _read_pinned(root, eq_rel, pins, f"{run}/{cost}/equity.csv")
        m_b = _read_pinned(root, m_rel, pins, f"{run}/{cost}/metrics.json")
        sess, eq, _nh = _parse_equity(eq_b)
        metrics = json.loads(m_b)
        _check(len(sess) == seg.sessions and len(set(sess)) == len(sess) and sess == sorted(sess)
               and sess[0] == seg.first and sess[-1] == seg.last, "equity.csv sessions", file=eq_rel)
        _check(eq[-1] == metrics["ending_equity"], "last equity != metrics.ending_equity", file=eq_rel)
        _check(all(math.isfinite(v) and v > 0 for v in eq), "non-finite or non-positive equity", file=eq_rel)
        out[role] = {"sessions": sess, "equity": eq, "metrics": metrics}
        out["pins"][eq_rel], out["pins"][m_rel] = _sha(eq_b), _sha(m_b)
    _check(out["mom"]["sessions"] == out["b1"]["sessions"], "V2-MOM and B1 session lists differ", segment=seg.id)
    _check(out["mom"]["metrics"]["starting_capital"] == out["b1"]["metrics"]["starting_capital"],
           "starting capital differs", segment=seg.id)
    return out


def load_citations(root: Path) -> tuple[dict, dict]:
    manifests: dict[str, dict] = {}
    data, pins = {}, {}
    for rel, (man, key) in CITATIONS.items():
        if man not in manifests:     # the citation manifests are themselves unpinned here; their content pins the rest
            manifests[man] = json.loads((root / man).read_bytes())["result_files_sha256"]
        b = _read_pinned(root, rel, manifests[man], key)
        data[rel], pins[rel] = json.loads(b), _sha(b)
    return data, pins


# ------------------------------------------------------------------ computation + reconciliation

def audit_segment(seg: Segment, cost: str, inp: dict, cites: dict) -> dict:
    mom, b1 = inp["mom"], inp["b1"]
    e0 = mom["metrics"]["starting_capital"]
    ds = daily_series(mom["sessions"], mom["equity"], b1["equity"], e0)
    rec = {}

    # R1: Σc reconciles exactly to the total-return difference
    exact_tr_diff = (Fraction(mom["equity"][-1]) - Fraction(b1["equity"][-1])) / Fraction(e0)
    _check(sum(ds["c_exact"], Fraction(0)) == exact_tr_diff, "Σc != total-return difference", segment=seg.id)
    rec["R1_sum_c_equals_total_return_difference"] = float(exact_tr_diff)

    # R2: daily returns equal DAY-29 T0 rows exactly
    t0 = cites[f"artifacts/day29/run/{cost}/t0.json"]["results"][seg.id]["rows"]
    _check([r["session"] for r in t0] == ds["sessions"], "DAY-29 T0 sessions differ", segment=seg.id)
    _check(all(r["r_mom"] == x and r["r_b1"] == y for r, x, y in zip(t0, ds["r_mom"], ds["r_b1"])),
           "daily returns differ from DAY-29 T0", segment=seg.id)
    rec["R2_returns_equal_day29_t0"] = True

    # R3: Σa matches the DAY-30 O1 exact-rational total
    o1_total = cites[f"artifacts/day30/run/{cost}/o1.json"]["results"][seg.id]["5"]["best"]["total"]
    diff = math.fsum(ds["a"]) - o1_total
    _check(abs(diff) <= CROSS_TOL, "Σa differs from DAY-30 O1 total", segment=seg.id, diff=diff)
    rec["R3_sum_a_minus_day30_o1_total"] = diff

    # R4: ticker P&L sums to ending - starting equity (both series)
    for role, s in (("mom", mom), ("b1", b1)):
        m = s["metrics"]
        rel = (math.fsum(m["symbol_pnl_contribution"].values()) - (m["ending_equity"] - e0)) / (m["ending_equity"] - e0)
        _check(abs(rel) <= PNL_REL_TOL, "ticker P&L does not reconcile", segment=seg.id, role=role, rel=rel)
        rec[f"R4_{role}_ticker_pnl_rel_error"] = rel

    universe = sorted(b1["metrics"]["symbol_pnl_contribution"])
    _check(len(universe) == UNIVERSE_SIZE, "B1 universe size", segment=seg.id, n=len(universe))
    tick = ticker_concentration(mom["metrics"]["symbol_pnl_contribution"], b1["metrics"]["symbol_pnl_contribution"],
                                universe, e0)

    # R5: top-2 equals DAY-25B D2 tickers; |P&L| top-2 share equals metrics.top2_concentration
    d2 = [r["ticker"] for r in cites["artifacts/day25b/run/d2.json"]["results"][seg.id]["removed"]]
    _check(tick["top"]["2"]["tickers"] == d2, "top-2 tickers differ from DAY-25B D2", segment=seg.id, d2=d2)
    t2c = mom["metrics"]["top2_concentration"]
    _check(abs(tick["top2_abs_share"] - t2c) <= CROSS_TOL, "top-2 |P&L| share differs from metrics",
           segment=seg.id, ours=tick["top2_abs_share"], metrics=t2c)
    rec["R5_top2_equals_day25b_d2"] = d2

    out = {
        "segment": {"id": seg.id, "first": seg.first, "last": seg.last, "sessions": seg.sessions,
                    "mom_run": seg.mom, "b1_run": seg.b1},
        "headline_copied_from_metrics": {k: mom["metrics"][k] for k in
                                         ("cagr", "b1_cagr", "cagr_minus_b1", "total_return", "b1_total_return",
                                          "total_return_minus_b1", "hac_p_value", "hac_tstat_active_vs_b1")},
        "log_ending_equity_ratio": math.log(mom["equity"][-1] / b1["equity"][-1]),
        "days": {
            "definitions": {"a": "r_MOM - r_B1 (daily simple active return)",
                            "c": "((E_MOM,t - E_MOM,t-1) - (E_B1,t - E_B1,t-1)) / E0; Σc = total-return difference"},
            "stats_a": day_stats(ds["sessions"], ds["a"]),
            "stats_c": day_stats(ds["sessions"], ds["c"]),
            "removal_c": day_removal(ds["sessions"], ds["c"]),
            "removal_a": day_removal(ds["sessions"], ds["a"]),
            "by_year_c": {y: math.fsum(v for s, v in zip(ds["sessions"], ds["c"]) if s[:4] == y)
                          for y in sorted({s[:4] for s in ds["sessions"]})},
            "day29_t2_spliced_cited": {
                k: {side: {f: v[side][f] for f in ("active_cagr", "active_total_return", "sessions_removed")}
                    for side in ("best_removed", "worst_removed")}
                for k, v in cites[f"artifacts/day29/run/{cost}/t2.json"]["results"][seg.id]["by_k"].items()},
        },
        "tickers": tick,
        "day25b_resimulation_cited": {
            "d2_top2_removed": cites["artifacts/day25b/run/d2.json"]["results"][seg.id]["per_cost"][cost],
            "d1_drop_one_min_active_vs_b1": min(
                ({"dropped": r["dropped"], "active_vs_b1": r["active_vs_b1"]}
                 for r in cites["artifacts/day25b/run/d1.json"]["results"][seg.id][cost]["rows"]),
                key=lambda r: (r["active_vs_b1"], r["dropped"])),
            "d1_count_positive": sum(r["active_vs_b1"] > 0
                                     for r in cites["artifacts/day25b/run/d1.json"]["results"][seg.id][cost]["rows"]),
            "note": "re-simulations (other symbols replace removed ones), measured in CAGR; a different estimand",
        },
        "reconciliation": rec,
    }
    if seg.id == "holdout" and cost == "5bps":       # R6: values published in the 2026-10-17 holdout doc
        rc = out["days"]["removal_c"]
        got = {"net": rc["net"], "top5": rc["best"]["5"]["removed_sum"], "top10": rc["best"]["10"]["removed_sum"]}
        _check(all(round(got[k], 4) == v for k, v in DOC_HOLDOUT_5BPS.items()), "holdout doc values differ", got=got)
        rec["R6_matches_holdout_doc_2026_10_17"] = True
    return out


def compute(root: Path) -> tuple[dict, dict]:
    cites, cite_pins = load_citations(root)
    results, pins = {}, {"citations": cite_pins}
    for cost in COSTS:
        results[cost] = {}
        for seg in SEGMENTS:
            inp = load_segment(root, seg, cost)
            pins.update(inp["pins"])
            results[cost][seg.id] = audit_segment(seg, cost, inp, cites)
    return results, pins


def run(root: Path, out_dir: Path, extra_repro: dict | None = None) -> dict:
    _check(not out_dir.exists(), "output directory exists; refusing to overwrite", path=str(out_dir))
    first, pins = compute(root)
    second, _ = compute(root)
    _check(_canon(first) == _canon(second), "two in-process executions differ")
    tmp = out_dir.parent / f".{out_dir.name}.tmp-{os.getpid()}"
    if tmp.exists():
        shutil.rmtree(tmp)
    try:
        files = {f"{c}.json": _dump(tmp / f"{c}.json", {"label": LABEL, "cost": c, "cost_label": COST_LABELS[c],
                                                        "descriptive_only": True, "results": first[c]})
                 for c in COSTS}
        summary = {"task": "V2-MOM day/ticker concentration audit (2026-11-15)", "status": "COMPLETED",
                   "label": LABEL, "descriptive_only": True, "decision_rule": "none",
                   "design": {"costs": COSTS, "day_ks": DAY_KS, "ticker_ks": TICKER_KS, "bottom_n": BOTTOM_N,
                              "segments": {s.id: {"first": s.first, "last": s.last, "sessions": s.sessions}
                                           for s in SEGMENTS}},
                   "determinism_in_process": True,
                   "reproducibility": {"environment": fingerprint(), "input_pins_verified": pins,
                                       "pin_match_form": dict(sorted(PIN_FORMS.items())),
                                       "script_sha256": _sha(Path(__file__).read_bytes())} | (extra_repro or {}),
                   "result_files_sha256": files}
        _dump(tmp / "run_summary.json", summary)
        os.replace(tmp, out_dir)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return summary


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    a = ap.parse_args(argv)
    socket.socket.connect = _refuse
    try:
        summary = run(ROOT_DIR, a.out, extra_repro={"git_commit": _git("rev-parse", "HEAD")})
    except AuditError as e:
        print(f"AUDIT FAILED: {e}", file=sys.stderr)
        return 1
    print(json.dumps({"status": summary["status"], "out": str(a.out),
                      "files": summary["result_files_sha256"]}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
