"""scripts/sample_design_feasibility.py: can N independent, non-overlapping replay dates fit the protocol window?

    python -m scripts.sample_design_feasibility --coverage-from artifacts/pilot_replay/<robustness-v1 run> \
        --out <dir>/feasibility.json [--markdown <dir>/FEASIBILITY.md]

SAMPLE-DESIGN FEASIBILITY ONLY: no replay, no data fetch, no network. Uses the pinned XNYS calendar
(exchange_calendars, local), the robustness-v1 rules from thesis/experiment_design.py (first quarter 2019Q1, horizon
10, history_start 2018-01-02, protocol boundary 2026-06-02 close, frozen 25-ticker universe + SPY) and the per-symbol
coverage recorded in the persisted robustness-v1 pilot_report.json (read-only). Output is write-once, deterministic,
and never inside the source run directory.
"""

from __future__ import annotations

import argparse
from datetime import date
import hashlib
import json
from pathlib import Path
import sys

from config.day_universe import FROZEN_DAY_UNIVERSE
from config.settings import EMA_SLOW_PERIOD
from thesis.calendar import xnys_schedule
from thesis.canonical import canonical_bytes
from thesis.experiment_design import (PROTOCOL_BOUNDARY_SESSION, ROBUSTNESS_V1_BENCHMARKS, ROBUSTNESS_V1_HISTORY_START,
                                      ROBUSTNESS_V1_HORIZON, ROBUSTNESS_V1_QUARTERS)
from thesis.replay import fixture_expiry
from thesis.experiment_design import NEW_YORK
from thesis.sample_design import feasibility, market_time

SEED = "replay-sample-design-v1"
CANDIDATES = (50, 75, 80, 100, 110, 120, 130, 140, 145)
SCHEMA = "replay-sample-design-feasibility/1.0"


def load_coverage(run_dir: Path) -> tuple[dict, dict]:
    p = Path(run_dir) / "pilot_report.json"
    raw = p.read_bytes()
    rep = json.loads(raw)
    need = sorted(set(FROZEN_DAY_UNIVERSE) | set(ROBUSTNESS_V1_BENCHMARKS))
    by = {c["symbol"]: c for c in rep["coverage"]}
    absent = [s for s in need if s not in by]
    if absent:
        raise SystemExit(f"coverage missing for {absent}")
    cov = {}
    for s in need:
        c = by[s]
        e = {"first_session": c["first_session"], "last_session": c["last_session"],
             "missing_sessions": int(c["missing_sessions"]), "quality": c["quality"]}
        if len(c.get("missing_sample", [])) == int(c["missing_sessions"]):
            e["missing_sessions_list"] = sorted(c.get("missing_sample", []))
        cov[s] = e
    exe = json.loads((Path(run_dir) / "batch" / "execution_metadata.json").read_bytes())
    cost = {"robustness_v1_replays": len(exe["replays"]), "robustness_v1_total_duration_s": exe["total_duration_s"],
            "mean_replay_s": round(exe["total_duration_s"] / len(exe["replays"]), 6),
            "http_requests_total": rep["alpaca"]["http_requests_total"]}
    src = {"pilot_report.json": hashlib.sha256(raw).hexdigest(),
           "batch/execution_metadata.json": hashlib.sha256(
               (Path(run_dir) / "batch" / "execution_metadata.json").read_bytes()).hexdigest()}
    return cov, {"cost": cost, "source_sha256": src, "run": Path(run_dir).name,
                 "robustness_v1_sessions": rep["design"]["sessions"]}


def build(run_dir: Path) -> dict:
    cov, meta = load_coverage(run_dir)
    first = date(ROBUSTNESS_V1_QUARTERS[0][0], 3 * ROBUSTNESS_V1_QUARTERS[0][1] - 2, 1)
    common = dict(boundary=PROTOCOL_BOUNDARY_SESSION, horizon=ROBUSTNESS_V1_HORIZON, seed=SEED, coverage=cov,
                  min_history=EMA_SLOW_PERIOD, history_start=ROBUSTNESS_V1_HISTORY_START)
    primary = feasibility(first=first, candidates=CANDIDATES, expiry_fn=fixture_expiry, **common)
    # sensitivity: earliest session with EMA_SLOW_PERIOD covered sessions before it (capacity only)
    hist = xnys_schedule(ROBUSTNESS_V1_HISTORY_START, first)
    warm_first = hist[EMA_SLOW_PERIOD].session
    sens = feasibility(first=warm_first, candidates=(), **common)
    rv1 = [date.fromisoformat(x) for x in meta.pop("robustness_v1_sessions")]
    rv1_spans = [(d, fixture_expiry(market_time(d), ROBUSTNESS_V1_HORIZON).astimezone(NEW_YORK).date()) for d in rv1]
    for r in primary["candidates"]:
        ds = [date.fromisoformat(x) for x in r.get("dates", [])]
        spans = [(d, fixture_expiry(market_time(d), ROBUSTNESS_V1_HORIZON).astimezone(NEW_YORK).date()) for d in ds]
        r["robustness_v1_overlap"] = {
            "same_market_date": sum(1 for d in ds if d in set(rv1)),
            "span_overlaps_a_robustness_v1_span": sum(1 for a, b in spans if any(a <= y and x <= b for x, y in rv1_spans))}
        r["replays"] = r["target"] * len(FROZEN_DAY_UNIVERSE)
        r["est_replay_execution_h"] = round(r["replays"] * meta["cost"]["mean_replay_s"] / 3600, 3)
    report = {"schema_version": SCHEMA, **primary,
              "universe": sorted(FROZEN_DAY_UNIVERSE), "benchmarks": list(ROBUSTNESS_V1_BENCHMARKS),
              "coverage_source": meta, "coverage": cov,
              "sensitivity_ema_warm_start": {"first_session_floor": warm_first.isoformat(),
                                             "available": sens["available"],
                                             "maximum_independent_dates": sens["capacity"]["maximum_independent_dates"]}}
    report["sha256"] = hashlib.sha256(canonical_bytes(report)).hexdigest()
    return report


def render_markdown(r: dict) -> str:
    a, c, ru = r["available"], r["capacity"], r["rules"]
    L = [f"# {r['title']}", "",
         "Sample-design feasibility only. No replay was run and no data was fetched. A larger sample improves the "
         "precision of descriptive estimates; it does not improve any strategy.", "",
         f"- Report sha256 `{r['sha256']}`; selection seed `{ru['selection_seed']}`",
         f"- Rules: full XNYS sessions from {ru['first_session_floor']}; market time {ru['market_time']}; horizon "
         f"{ru['horizon_sessions']} sessions; {ru['non_overlap']}; boundary {ru['boundary_session']} close "
         f"({ru['boundary_close_utc']}); >= {ru['min_history_sessions']} covered sessions before each date "
         f"(history from {ru['history_start']}).", "",
         "## A. Available range", "",
         f"- Earliest eligible date {a['earliest_eligible']}; latest eligible date {a['latest_eligible']} (expiry "
         f"{a['latest_eligible_expiry_utc']}); eligible dates {a['eligible_dates']} of {a['calendar_sessions']} "
         f"sessions ({a['half_day_sessions']} half days excluded as market dates).", "",
         "## B. Non-overlapping capacity", "",
         f"- Maximum independent dates: **{c['maximum_independent_dates']}** ({c['method']}); upper bound "
         f"sessions/(horizon+1) = {c['upper_bound_sessions_over_span']}; stratified-block algorithm maximum "
         f"{c['stratified_block_algorithm_max']}.",
         f"- Sensitivity (EMA-{ru['min_history_sessions']} warm start {r['sensitivity_ema_warm_start']['first_session_floor']}): "
         f"maximum {r['sensitivity_ema_warm_start']['maximum_independent_dates']}.", "",
         "## C. Candidate designs", "",
         "| target | feasible | selected | first | last | min gap | overlaps | boundary violations | missing ticker-dates | replays | est. exec h | spans overlapping robustness-v1 |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for x in r["candidates"]:
        L.append(f"| {x['target']} | {'YES' if x['feasible'] else 'NO'} | {x['selected']} | {x.get('first_date', '—')} | "
                 f"{x.get('last_date', '—')} | {x.get('min_gap_sessions', '—')} | {x.get('overlap_count', '—')} | "
                 f"{len(x.get('boundary_violations', [])) if 'boundary_violations' in x else '—'} | "
                 f"{len(x['missing_ticker_date']) if 'missing_ticker_date' in x else '—'} | {x['replays']} | "
                 f"{x['est_replay_execution_h']} | {x['robustness_v1_overlap']['span_overlaps_a_robustness_v1_span']} |")
    L += ["", "## Dates per year", "", "| target | " + " | ".join(str(y) for y in range(2019, 2027)) + " |",
          "|---|" + "---|" * 8]
    for x in r["candidates"]:
        py = x.get("per_year", {})
        L.append(f"| {x['target']} | " + " | ".join(str(py.get(str(y), 0)) for y in range(2019, 2027)) + " |")
    return "\n".join(L) + "\n"


def _write_once(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "xb") as f:
        f.write(data)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--coverage-from", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--markdown", default=None)
    a = ap.parse_args(argv)
    run = Path(a.coverage_from).resolve()
    for p in filter(None, (a.out, a.markdown)):
        if run in Path(p).resolve().parents:
            raise SystemExit(f"refusing to write inside the run directory: {p}")
    r = build(run)
    _write_once(Path(a.out), canonical_bytes(r))
    if a.markdown:
        _write_once(Path(a.markdown), render_markdown(r).encode("utf-8"))
    print(f"{r['title']}: max {r['capacity']['maximum_independent_dates']} dates; "
          + ", ".join(f"{x['target']}={'Y' if x['feasible'] else 'N'}" for x in r["candidates"])
          + f"; sha256 {r['sha256']} -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
