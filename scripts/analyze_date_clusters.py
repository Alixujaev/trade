"""scripts/analyze_date_clusters.py: date-clustered sample-size analysis of a persisted replay run (offline).

    python -m scripts.analyze_date_clusters --run artifacts/pilot_replay/<run> --seed 20261117 \
        --out <dir>/date_cluster_analysis.json [--markdown <dir>/DATE_CLUSTER_ANALYSIS.md] [--reps 10000]

NOT STRATEGY PERFORMANCE. Reads (read-only) <run>/manifest.json, <run>/batch/semantic_result.json and
execution_metadata.json; checks the manifest hash/canonical form (thesis/batch.py::load_manifest), the semantic
SHA-256 recorded in execution_metadata, and that the replays are exactly universe x market_times; then runs
thesis/date_cluster_analysis.py::analyze_date_clusters. Bundle re-verification is NOT repeated here (it is done by
scripts/analyze_replay_experiment.py, whose report records the same semantic_result SHA-256). Output files are
write-once and never inside the run directory; the output carries no wall-clock time.
"""

from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

from thesis.batch import load_manifest
from thesis.canonical import canonical_bytes, sha256_hex
from thesis.date_cluster_analysis import METRICS, analyze_date_clusters

NY = ZoneInfo("America/New_York")


def _ny_date(ts: str) -> str:
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(NY).date().isoformat()


def load_rows(run_dir: Path) -> tuple[list[dict], dict]:
    run_dir = Path(run_dir)
    batch = run_dir / "batch"
    msha = hashlib.sha256((run_dir / "manifest.json").read_bytes()).hexdigest()
    m = load_manifest(run_dir / "manifest.json", msha)
    sem_bytes = (batch / "semantic_result.json").read_bytes()
    sem, exe = json.loads(sem_bytes), json.loads((batch / "execution_metadata.json").read_bytes())
    errors = []
    if sem.get("manifest_sha256") != msha or exe.get("manifest_sha256") != msha:
        errors.append("manifest_sha256 mismatch between manifest.json and batch results")
    if sha256_hex(sem) != exe.get("semantic_sha256"):
        errors.append("semantic_result content does not match execution_metadata.semantic_sha256")
    expected = {(t, json.loads(canonical_bytes(mt))) for t in m.universe for mt in m.market_times}
    got = [(s["ticker"], s["market_time"]) for s in sem["replays"]]
    if len(got) != len(set(got)) or set(got) != expected:
        errors.append("semantic replays are not exactly universe x market_times")
    if errors:
        raise SystemExit("input integrity check failed: " + "; ".join(errors))
    rows = [{"ticker": s["ticker"], "date": _ny_date(s["market_time"]), "classification": s["classification"]}
            for s in sem["replays"]]
    meta = {"dir": run_dir.name, "experiment_id": m.experiment_id, "manifest_sha256": msha,
            "semantic_result_sha256": hashlib.sha256(sem_bytes).hexdigest(),
            "execution_metadata_semantic_sha256": exe["semantic_sha256"], "replays": len(rows),
            "integrity_checks": ["manifest hash + canonical form", "semantic sha256 == execution_metadata",
                                 "replays == universe x market_times, no duplicates"]}
    return rows, meta


def _p(x) -> str:
    return "—" if x is None else f"{100 * x:.1f}"


def render_markdown(r: dict) -> str:
    su, dl, oc, ss, rq, dd = (r["sampling_unit"], r["date_level"], r["observed_ci"], r["sample_size"],
                              r["half_width_requirement"], r["date_dependence"])
    L = [f"# {r['title']}", "", f"**{r['disclaimer']}**", "",
         f"- Run `{r['run']['dir']}`; semantic_result sha256 `{r['run']['semantic_result_sha256']}`; manifest "
         f"`{r['run']['manifest_sha256']}`",
         f"- Report sha256 `{r['sha256']}`; seed {r['bootstrap']['seed']}; reps {r['bootstrap']['reps']}", "",
         "## Sampling unit", "",
         f"Cluster = date. {su['dates']} dates x tickers per date {su['tickers_per_date']} = {su['observations']} "
         f"replays; same ticker set every date: {su['same_ticker_set_every_date']}. {su['rule']}.", "",
         "## Date-level statistics (shares in %, one value per date)", "",
         "| metric | denominator | pooled | mean | sd | min | q25 | median | q75 | max |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    for m, v in dl.items():
        d = v["date_shares"]
        L.append(f"| {m} | {v['denominator']} | {_p(v['pooled'])} | {_p(d['mean'])} | {_p(d['sd_sample'])} | "
                 f"{_p(d['min'])} | {_p(d['q25'])} | {_p(d['median'])} | {_p(d['q75'])} | {_p(d['max'])} |")
    L += ["", "## Observed 28-date bootstrap 95% CI (date-level, percentile)", "",
          "| metric | estimate | CI95 | half-width pp | boot SE pp |", "|---|---|---|---|---|"]
    for m, v in oc.items():
        L.append(f"| {m} | {_p(v['estimate'])} | {_p(v['ci95_percentile'][0])} – {_p(v['ci95_percentile'][1])} | "
                 f"{v['half_width_pp']:.1f} | {_p(v['boot_se'])} |")
    L += ["", "## Sample-size sensitivity (95% CI half-width, pp)", "",
          "Rows with kind EXTRAPOLATED_SIMULATION are simulations: those dates do not exist in the dataset.", "",
          "| dates | kind | " + " | ".join(f"{m} boot / normal" for m in METRICS) + " |",
          "|---|---|" + "---|" * len(METRICS)]
    for s in ss["scenarios"]:
        L.append(f"| {s['dates']} | {s['kind']} | " + " | ".join(
            f"{s['metrics'][m]['ci95_percentile_width_half_pp']:.1f} / {s['metrics'][m]['normal_half_width_pp']:.1f}"
            for m in METRICS) + " |")
    L += ["", f"## Dates needed for ±{ss['half_width_target_pp']:g} pp (normal approximation)", "",
          "| metric | between-date sd | point | range (sd q10–q90) | range (sd q2.5–q97.5) | if iid (n replays) |",
          "|---|---|---|---|---|---|"]
    for m, v in rq.items():
        L.append(f"| {m} | {_p(v['between_date_sd'])} pp | {v['dates_needed_point']} | "
                 f"{v['dates_needed_range_sd_q10_q90'][0]}–{v['dates_needed_range_sd_q10_q90'][1]} | "
                 f"{v['dates_needed_range_sd_q025_q975'][0]}–{v['dates_needed_range_sd_q025_q975'][1]} | "
                 f"{v['naive_iid_n_needed']} |")
    L += ["", "## Date dependence (ICC(1), one-way ANOVA on binary outcome indicators)", "",
          "| cluster | outcome | ICC | ICC boot CI95 | design effect | effective n | variance ratio | chi2 p |",
          "|---|---|---|---|---|---|---|---|"]
    for lab, key in (("date", "by_date"), ("ticker", "by_ticker_for_comparison")):
        for o, v in dd[key].items():
            ci = v.get("icc_boot_ci95_percentile")
            L.append(f"| {lab} | {o} | {v['icc']:.3f} | {f'{ci[0]:.3f} – {ci[1]:.3f}' if ci else '—'} | "
                     f"{v['design_effect']:.2f} | {v['effective_n']:.0f} | "
                     f"{v['variance_ratio_observed_over_binomial']:.2f} | {v['overdispersion_p_value']:.2g} |")
    return "\n".join(L) + "\n"


def _write_once(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "xb") as f:
        f.write(data)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", required=True, type=int)
    ap.add_argument("--reps", type=int, default=10000)
    ap.add_argument("--markdown", default=None)
    a = ap.parse_args(argv)
    run = Path(a.run).resolve()
    for p in filter(None, (a.out, a.markdown)):
        if run in Path(p).resolve().parents:
            raise SystemExit(f"refusing to write inside the run directory: {p}")
    rows, meta = load_rows(run)
    res = analyze_date_clusters(rows, seed=a.seed, reps=a.reps)
    report = {"run": meta, **{k: v for k, v in res.items() if k != "sha256"}, "analysis_sha256": res["sha256"]}
    report["sha256"] = hashlib.sha256(canonical_bytes(report)).hexdigest()
    _write_once(Path(a.out), canonical_bytes(report))
    if a.markdown:
        _write_once(Path(a.markdown), render_markdown(report).encode("utf-8"))
    print(f"{report['title']}: {meta['replays']} replays, {report['sampling_unit']['dates']} dates, "
          f"seed {a.seed}, sha256 {report['sha256']} -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
