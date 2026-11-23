"""scripts/analyze_replay_experiment.py: post-pilot PIPELINE VALIDATION analysis (offline; no network).

    python -m scripts.analyze_replay_experiment --run artifacts/pilot_replay/<run> --out <dir>/analysis.json
                                               [--markdown <dir>/ANALYSIS.md]

NOT STRATEGY PERFORMANCE. Reads <run>/manifest.json, <run>/batch/semantic_result.json, execution_metadata.json, the
journal and the artifact store (all read-only), re-verifies every completed replay bundle (verify_replay_bundle) and
derives per replay:
- gap_open  : from the verified outcome;
- case_f    : the verified outcome-basis record has outcome-window split events;
- regime    : the SPY TREND_REGIME technical value in the verified snapshot (date-level label; UNKNOWN when no
              completed replay exists for that date; conflicting labels for one date -> error).
The report combines thesis/experiment_analysis.py::analyze (unchanged), breakdowns (year / quarter / ticker x regime),
the AMBIGUOUS cases with their resolving bars, and a mechanics/integrity audit (duplicates, metadata, references,
split guards, outcome basis, run-level hashes). Output is canonical JSON with a SHA-256 over its content; it contains
no wall-clock time, so the same run always yields the same bytes. Files are written once (never overwritten); --out is
required so that historical pilot directories are never written to implicitly.
"""

from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

from thesis.artifacts import ArtifactStore, verify_replay_bundle
from thesis.batch import load_manifest
from thesis.canonical import canonical_bytes, sha256_hex
from thesis.experiment_analysis import (DISCLAIMER, ERROR, FINAL, TITLE, ambiguous_cases, analyze, audit_replays,
                                        breakdowns)
from thesis.journal import ThesisJournal
from thesis.splits import OUTCOME_BASIS

NY = ZoneInfo("America/New_York")
REGIME_SUBJECT = "SPY"
REPORT_SCHEMA = "replay-experiment-analysis/1.0"
SEM_REQUIRED = ("ticker", "market_time", "classification", "verified", "data_quality", "price_quality",
                "technical_quality", "levels_quality", "bars_evaluated")
EXE_REQUIRED = ("thesis_id", "context_sha256", "snapshot_sha256", "thesis_sha256", "outcome_sha256")


def _ny_date(ts: str) -> str:
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(NY).date().isoformat()


def _ts(dt) -> str:
    return json.loads(canonical_bytes(dt))


def _file_sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _bar(b) -> dict:
    return {"session": b.session.isoformat(), "open": b.open, "high": b.high, "low": b.low, "close": b.close}


def collect(run_dir: Path) -> dict:
    """Read-only pass over one run. Returns rows (analyze input), audit records, AMBIGUOUS details, run-level facts."""
    run_dir = Path(run_dir)
    batch = run_dir / "batch"
    sem_bytes = (batch / "semantic_result.json").read_bytes()
    sem, exe = json.loads(sem_bytes), json.loads((batch / "execution_metadata.json").read_bytes())
    run_errors = []
    manifest_sha = _file_sha(run_dir / "manifest.json")
    m = load_manifest(run_dir / "manifest.json", manifest_sha)               # canonical + valid, else raises
    for name, v in (("semantic_result", sem.get("manifest_sha256")), ("execution_metadata", exe.get("manifest_sha256"))):
        if v != manifest_sha:
            run_errors.append(f"{name}.manifest_sha256 {v} != manifest.json sha256 {manifest_sha}")
    if sha256_hex(sem) != exe.get("semantic_sha256"):
        run_errors.append("execution_metadata.semantic_sha256 does not match semantic_result content")
    store, state = ArtifactStore(batch / "artifacts"), ThesisJournal(batch / "journal.jsonl").replay()
    integ = exe.get("integrity", {})
    if state.head_hash != integ.get("journal_head") or state.n_events != integ.get("journal_events"):
        run_errors.append("journal head/event count differs from execution_metadata.integrity")
    if len(sem["replays"]) != len(exe["replays"]):
        run_errors.append("semantic and execution replay lists differ in length")
    expected = [(t, _ts(mt)) for t in m.universe for mt in m.market_times]
    per_replay_norms = 1 + len(m.benchmarks)

    exe_by = {}
    for x in exe["replays"]:
        exe_by.setdefault((x["ticker"], x["market_time"]), []).append(x)
    rows, audits, details, regimes = [], [], [], {}
    for s in sem["replays"]:
        key = (s["ticker"], s["market_time"])
        d = _ny_date(s["market_time"])
        xs = exe_by.get(key, [])
        x = xs[0] if len(xs) == 1 else {}
        missing = [f"semantic.{k}" for k in SEM_REQUIRED if s.get(k) is None]
        completed = s["classification"] != ERROR
        if completed:
            missing += [f"execution.{k}" for k in EXE_REQUIRED if x.get(k) is None]
        row = {"ticker": s["ticker"], "date": d, "regime": None, "classification": s["classification"],
               "error_category": s["error_category"], "gap_open": None, "case_f": None}
        a = {"replay_id": x.get("thesis_id"), "ticker": s["ticker"], "market_time": s["market_time"], "date": d,
             "classification": s["classification"], "regime": None, "missing_metadata": missing,
             "verified": bool(s.get("verified")) or not completed, "verify_error": None, "reference_errors": [],
             "split_guard_statuses": [], "outcome_basis_issues": []}
        if completed and x.get("thesis_id"):
            try:
                b = verify_replay_bundle(store, state, x["thesis_id"])
            except Exception as exc:                                        # reported, never swallowed silently
                a["verify_error"] = f"{type(exc).__name__}: {exc}"
                b = None
            if b is not None:
                o, ref = b.outcome, a["reference_errors"]
                for k, got in (("context_sha256", b.context_sha256), ("snapshot_sha256", b.snapshot_sha256),
                               ("thesis_sha256", b.thesis_sha256),
                               ("outcome_sha256", b.outcome_sha256s[-1] if b.outcome_sha256s else None)):
                    if x.get(k) != got:
                        ref.append(f"execution.{k} != verified bundle")
                if o is None or o.status.value != s["classification"]:
                    ref.append("semantic classification != verified outcome status")
                elif (o.resolving_session.isoformat() if o.resolving_session else None) != s.get("resolving_session"):
                    ref.append("semantic resolving_session != verified outcome")
                elif o.realized_r != s.get("realized_r") or o.bars_evaluated != s.get("bars_evaluated"):
                    ref.append("semantic realized_r/bars_evaluated != verified outcome")
                if b.thesis.ticker != s["ticker"] or b.context.ticker != s["ticker"]:
                    ref.append("ticker differs between semantic row and bundle")
                if _ts(b.context.market_time) != s["market_time"] or _ts(b.thesis.created_at) != s["market_time"]:
                    ref.append("market_time differs between semantic row and bundle")
                a["split_guard_statuses"] = sorted(n.guard.status for n in b.split_normalizations)
                ob, iss = b.outcome_basis, a["outcome_basis_issues"]
                if len(ob) != 1:
                    iss.append(f"{len(ob)} outcome_basis records (expected 1)")
                else:
                    r0 = ob[0]
                    if r0.basis != OUTCOME_BASIS:
                        iss.append(f"basis {r0.basis!r}")
                    if r0.guard.status != "PASS":
                        iss.append(f"window guard {r0.guard.status}")
                    if r0.outcome_sha256 != x.get("outcome_sha256") or r0.thesis_sha256 != x.get("thesis_sha256"):
                        iss.append("outcome/thesis reference mismatch")
                    if r0.symbol != s["ticker"] or r0.expires_at != b.thesis.expires_at \
                            or r0.market_time != b.thesis.created_at:
                        iss.append("symbol/market_time/expiry mismatch")
                row["gap_open"] = bool(o.gap_open) if o else None
                row["case_f"] = bool(ob and ob[0].window_events)
                reg = [t.value for t in b.snapshot.technical if t.subject == REGIME_SUBJECT and t.name == "TREND_REGIME"]
                if len(reg) == 1 and reg[0] is not None:
                    a["regime"] = str(reg[0])
                    regimes.setdefault(d, set()).add(str(reg[0]))
                if o is not None and o.status.value == "AMBIGUOUS" and len(ob) == 1:
                    if any(f != 1.0 for _, f in ob[0].factors):
                        raise ValueError(f"{key}: AMBIGUOUS case with outcome-window split factors is not handled")
                    p = b.thesis.prediction
                    details.append({
                        "classification": "AMBIGUOUS", "ticker": s["ticker"], "thesis_id": x["thesis_id"],
                        "market_time": s["market_time"], "expires_at": _ts(b.thesis.expires_at),
                        "direction": p.direction.value, "entry": p.entry_reference, "invalidation": p.invalidation,
                        "target": p.target, "resolving_session": o.resolving_session.isoformat(),
                        "reason": o.reason, "gap_open": o.gap_open,
                        "bars": [_bar(sb.bar) for sb in ob[0].raw_window.bars
                                 if sb.close_utc > b.thesis.created_at]})
        rows.append(row)
        audits.append(a)
    for d, v in regimes.items():
        if len(v) != 1:
            raise ValueError(f"{d}: conflicting {REGIME_SUBJECT} regime labels {sorted(v)}")
    for r in rows:
        r["regime"] = next(iter(regimes[r["date"]])) if r["date"] in regimes else "UNKNOWN"
    inputs = {"manifest.json": manifest_sha, "batch/semantic_result.json": hashlib.sha256(sem_bytes).hexdigest(),
              "batch/execution_metadata.json": _file_sha(batch / "execution_metadata.json"),
              "batch/journal.jsonl": _file_sha(batch / "journal.jsonl")}
    return {"rows": rows, "audits": audits, "details": details, "expected_keys": expected,
            "per_replay_norms": per_replay_norms, "run_errors": run_errors, "inputs": inputs,
            "experiment_id": m.experiment_id, "adjustment_basis": getattr(m, "adjustment_basis", None),
            "manifest_schema": m.schema_version, "journal": {"events": state.n_events, "head": state.head_hash}}


def collect_rows(run_dir: Path) -> list[dict]:
    return collect(run_dir)["rows"]


def build_report(run_dir: Path) -> dict:
    c = collect(run_dir)
    report = {
        "schema_version": REPORT_SCHEMA, "title": TITLE, "disclaimer": DISCLAIMER,
        "run": {"dir": Path(run_dir).name, "experiment_id": c["experiment_id"], "manifest_schema": c["manifest_schema"],
                "adjustment_basis": c["adjustment_basis"], "input_sha256": c["inputs"], "journal": c["journal"]},
        "analysis": analyze(c["rows"]),
        "breakdowns": breakdowns(c["rows"]),
        "ambiguous_cases": ambiguous_cases(c["details"]),
        "audit": audit_replays(c["audits"], expected_keys=c["expected_keys"],
                               split_normalizations_per_replay=c["per_replay_norms"], run_level_errors=c["run_errors"]),
    }
    report["sha256"] = hashlib.sha256(canonical_bytes(report)).hexdigest()
    return report


# ------------------------------------------------------------------------------------------------ markdown rendering

def _f(x) -> str:
    return "—" if x is None else (f"{x:.1f}" if isinstance(x, float) else str(x))


def _table(groups: dict, label: str) -> list[str]:
    head = f"| {label} | n | " + " | ".join(FINAL) + " | % TARGET_HIT (of n) | % INVALIDATED (of n) | % EXPIRED (of n) |"
    out = [head, "|" + "---|" * (head.count("|") - 1)]
    for k, v in groups.items():
        p = v["percent_of_n"]
        out.append(f"| {k}{' (small n)' if v['small_n'] else ''} | {v['n']} | "
                   + " | ".join(str(v["counts"][o]) for o in FINAL)
                   + f" | {_f(p['TARGET_HIT'])} | {_f(p['INVALIDATED'])} | {_f(p['EXPIRED'])} |")
    return out


def render_markdown(r: dict) -> str:
    bd, an, au = r["breakdowns"], r["analysis"], r["audit"]
    ov = bd["overall"]
    L = [f"# {r['title']}", "", f"**{r['disclaimer']}**", "",
         "Descriptive statistics of fixture outcome mechanics. TARGET_HIT share is NOT a win rate; ticker or regime "
         "differences are NOT an edge.", "",
         f"- Run: `{r['run']['dir']}`; experiment `{r['run']['experiment_id']}`; manifest schema "
         f"`{r['run']['manifest_schema']}`; adjustment basis `{r['run']['adjustment_basis']}`",
         f"- Report SHA-256: `{r['sha256']}`; inner analyze() SHA-256: `{an['sha256']}`",
         f"- Journal: {r['run']['journal']['events']} events, head `{r['run']['journal']['head']}`", "",
         "## Input files (SHA-256, read-only)", ""]
    L += [f"- `{k}`: `{v}`" for k, v in r["run"]["input_sha256"].items()]
    L += ["", "## Overall outcome distribution", "", f"Denominator: n = {ov['n']} replays (all requested).", "",
          "| classification | count | % of n |", "|---|---|---|"]
    L += [f"| {k} | {ov['counts'][k]} | {_f(ov['percent_of_n'][k])} |" for k in ov["counts"]]
    L += ["", f"Gap-open share of FINAL: {_f(an['mechanics']['gap_open_rate'] * 100 if an['mechanics']['gap_open_rate'] is not None else None)} %; "
          f"Case F (outcome-window split) replays: {an['mechanics']['case_f_count']}.", "",
          "## Ticker breakdown", "", f"Denominator per row: that ticker's replays (n). Small-n flag: n < {bd['small_n_threshold']}.", ""]
    L += _table(bd["ticker"], "ticker")
    L += ["", "### Ticker dispersion (descriptive)", "", "| outcome | min % (tickers) | max % (tickers) | range pp | sd pp across tickers | binomial sd pp at pooled rate |", "|---|---|---|---|---|---|"]
    for k, v in bd["ticker_dispersion"].items():
        L.append(f"| {k} | {_f(v['min_percent'])} ({', '.join(v['min_groups'])}) | {_f(v['max_percent'])} "
                 f"({', '.join(v['max_groups'])}) | {_f(v['range_pp'])} | {_f(v['sd_pp_across_groups'])} | "
                 f"{_f(v['binomial_sd_pp_at_pooled_rate'])} |")
    L += ["", "## Year breakdown", ""] + _table(bd["year"], "year")
    L += ["", "## Quarter breakdown", "", "One session per quarter in this design: each quarter = one date x 25 tickers.", ""]
    L += _table(bd["quarter"], "quarter")
    L += ["", "## SPY regime breakdown", "", f"Regime = SPY TREND_REGIME in each verified snapshot (date-level label).", ""]
    L += _table(bd["regime"], "regime")
    L += ["", "Dates per regime: " + "; ".join(
        f"{g}: {sum(1 for x in an['date_regime'].values() if x == g)}" for g in bd["regime"]), "",
          "## Ticker x regime", "", "Every cell is small (n = sessions with that regime); shown for completeness only.", "",
          "| ticker | " + " | ".join(f"{g} n / TH / INV / EXP / AMB" for g in bd["regime"]) + " |",
          "|---|" + "---|" * len(bd["regime"])]
    for t, cells in bd["ticker_regime"].items():
        L.append(f"| {t} | " + " | ".join(
            (f"{c['n']} / {c['counts']['TARGET_HIT']} / {c['counts']['INVALIDATED']} / {c['counts']['EXPIRED']} / "
             f"{c['counts']['AMBIGUOUS']}") if (c := cells.get(g)) else "0" for g in bd["regime"]) + " |")
    L += ["", "## AMBIGUOUS cases", ""]
    for a in r["ambiguous_cases"]:
        rb = a["resolving_bar"]
        L += [f"### {a['ticker']} — market time {a['market_time']}", "",
              f"- thesis_id `{a['thesis_id']}`; direction {a['direction']}; expiry {a['expires_at']}",
              f"- entry {a['entry']:.4f}; invalidation {a['invalidation']:.4f}; target {a['target']:.4f}",
              f"- resolving session {a['resolving_session']}: O {rb['open']} H {rb['high']} L {rb['low']} C {rb['close']}",
              f"- target touched: {a['target_touched_in_resolving_bar']}; invalidation touched: "
              f"{a['invalidation_touched_in_resolving_bar']}; open beyond a level: {a['open_beyond_a_level']}; "
              f"earlier bar touched a level: {a['earlier_bar_touched_a_level']}; consistent with rule: "
              f"{a['consistent_with_ambiguous_rule']}",
              f"- resolver reason: {a['reason']}", ""]
    L += ["## Mechanics / integrity audit", "", f"Overall: **{au['status']}**; records {au['n_records']} / expected "
          f"{au['n_expected']}; split guards PASS {au['split_guards_pass']} / {au['split_guards_checked']}.", "",
          "| check | count | status |", "|---|---|---|"]
    L += [f"| {k} | {v['count']} | {v['status']} |" for k, v in au["checks"].items()]
    return "\n".join(L) + "\n"


def _write_once(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "xb") as f:                                       # write-once: never overwrite
        f.write(data)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--markdown", default=None)
    a = ap.parse_args(argv)
    run = Path(a.run).resolve()
    for p in (Path(a.out), Path(a.markdown) if a.markdown else None):
        if p is not None and run in p.resolve().parents:
            raise SystemExit(f"refusing to write inside the run directory: {p}")
    report = build_report(run)
    _write_once(Path(a.out), canonical_bytes(report))
    if a.markdown:
        _write_once(Path(a.markdown), render_markdown(report).encode("utf-8"))
    print(f"{report['title']}: {report['analysis']['coverage']['n']} replays, audit {report['audit']['status']}, "
          f"sha256 {report['sha256']} -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
