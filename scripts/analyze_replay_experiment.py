"""scripts/analyze_replay_experiment.py: post-pilot PIPELINE VALIDATION analysis (offline; no network).

    python -m scripts.analyze_replay_experiment --run artifacts/pilot_replay/<run> --out <analysis.json>

NOT STRATEGY PERFORMANCE. Reads <run>/batch/semantic_result.json and execution_metadata.json, re-verifies every
completed replay bundle (verify_replay_bundle) and derives per replay:
- gap_open  : from the verified outcome;
- case_f    : the verified outcome-basis record has outcome-window split events;
- regime    : the SPY TREND_REGIME technical value in the verified snapshot (date-level label; UNKNOWN when no
              completed replay exists for that date; conflicting labels for one date -> error).
Writes a write-once analysis JSON (thesis/experiment_analysis.py::analyze). --out is required so that historical pilot
directories are never written to implicitly.
"""

from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

from thesis.artifacts import ArtifactStore, verify_replay_bundle
from thesis.canonical import canonical_bytes
from thesis.experiment_analysis import ERROR, analyze
from thesis.journal import ThesisJournal

NY = ZoneInfo("America/New_York")
REGIME_SUBJECT = "SPY"


def _ny_date(ts: str) -> str:
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(NY).date().isoformat()


def collect_rows(run_dir: Path) -> list[dict]:
    batch = Path(run_dir) / "batch"
    sem = json.loads((batch / "semantic_result.json").read_bytes())
    exe = json.loads((batch / "execution_metadata.json").read_bytes())
    tid = {(x["ticker"], x["market_time"]): x["thesis_id"] for x in exe["replays"]}
    store, state = ArtifactStore(batch / "artifacts"), ThesisJournal(batch / "journal.jsonl").replay()
    rows, regimes = [], {}
    for s in sem["replays"]:
        d = _ny_date(s["market_time"])
        row = {"ticker": s["ticker"], "date": d, "regime": None, "classification": s["classification"],
               "error_category": s["error_category"], "gap_open": None, "case_f": None}
        if s["classification"] != ERROR:
            b = verify_replay_bundle(store, state, tid[(s["ticker"], s["market_time"])])
            o = b.outcomes[-1]
            row["gap_open"] = bool(o.gap_open)
            row["case_f"] = bool(b.outcome_basis and b.outcome_basis[0].window_events)
            reg = [t.value for t in b.snapshot.technical if t.subject == REGIME_SUBJECT and t.name == "TREND_REGIME"]
            if len(reg) == 1 and reg[0] is not None:
                regimes.setdefault(d, set()).add(str(reg[0]))
        rows.append(row)
    for d, v in regimes.items():
        if len(v) != 1:
            raise ValueError(f"{d}: conflicting {REGIME_SUBJECT} regime labels {sorted(v)}")
    for r in rows:
        r["regime"] = next(iter(regimes[r["date"]])) if r["date"] in regimes else "UNKNOWN"
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    result = analyze(collect_rows(Path(a.run)))
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "xb") as f:                                       # write-once
        f.write(canonical_bytes(result))
    print(f"{result['title']}: {result['coverage']['n']} replays, sha256 {result['sha256']} -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
