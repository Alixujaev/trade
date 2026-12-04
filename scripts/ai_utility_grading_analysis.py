"""scripts/ai_utility_grading_analysis.py: unblinding and arm-level paired analysis of the completed blind grading
pilot (12 signals x 4 responses). Exploratory pilot analysis only.

Gate (all must hold, else nothing is written):
- the integrity audit report (default integrity_audit_report_completed.md) says SAFE_TO_UNBLIND with verdict PASS or
  PASS_WITH_WARNINGS, and the graded-file SHA-256 it records equals the completed file being analysed now;
- unblinding_key.json still has the SHA-256 recorded in pilot_report.md; the original grading_template.csv is
  byte-identical to its generated form;
- the key maps every S01..S12 to A/B/C/P exactly once and agrees with the call log (uid/arm/repeat/raw hash).

Analysis (pre-specified below, in DECISION_RULE, before arm-level results were computed):
- per arm: mean / median of each criterion (0-2) and of total = sum of the four (0-8); confidence counts;
- six paired comparisons on total (X - Y within each signal): mean and median difference, wins/ties/losses, a
  signal-level percentile bootstrap 95% CI (B = 10,000, fixed seed) and an exact two-sided sign-flip permutation test
  (all 2^12 sign assignments); Holm adjustment across the six. Per-criterion paired differences are secondary and
  unadjusted.
No network, no model, read-only sources; outputs are write-once and byte-reproducible.

Usage:
    python scripts/ai_utility_grading_analysis.py --frozen-run ai-utility-pilot-v1_20261129T000000Z \
        --run-id ai-utility-pilot-v1_full_20261130T053448Z
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import io
from itertools import combinations, product
import json
from pathlib import Path
import random
import re
import statistics
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_spec = importlib.util.spec_from_file_location("auga_x", ROOT / "scripts" / "ai_utility_grading_audit.py")
ga = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ga)
gp, aup = ga.gp, ga.aup

ARMS = ("A", "B", "C", "P")
CRITERIA = ("factual_correctness", "evidence_grounding", "trading_usefulness", "non_redundancy")
METRICS = (*CRITERIA, "total")
PAIRS = tuple(combinations(ARMS, 2))          # AB AC AP BC BP CP
BOOT_B = 10_000
BOOT_SEED = "ai-utility-pilot-v1/blind-grading-pilot/analysis/bootstrap"
ALPHA = 0.05
OUTPUTS = ("unblinded_mapping.json", "arm_level_analysis.csv", "arm_level_analysis.md", "final_pilot_report.md")
AUDIT_REPORT = "integrity_audit_report_completed.md"

# Written before any arm-level number was computed. Pooled (arm-blind) score counts had been seen during the
# integrity check (e.g. trading_usefulness: 36 x 0, 12 x 1, no 2); the arm mapping had not.
DECISION_RULE = (
    "Utility is judged against the placebo P (same format as C, wrong signal's window) on the primary metric total, "
    "and on trading_usefulness, because a correct but useless restatement can score well on correctness alone. "
    "UTILITY_SIGNAL_FOUND: some arm X in {A, B, C} has X - P on total with a positive bootstrap 95% CI and a "
    "Holm-adjusted exact permutation p < 0.05, AND mean trading_usefulness of X >= 1.0 (rubric: 'somewhat useful') "
    "with a positive bootstrap 95% CI for X - P on trading_usefulness. "
    "NO_CLEAR_UTILITY_SIGNAL: no arm meets that, and every arm's mean trading_usefulness is < 1.0 (graded below "
    "'somewhat useful' on average). INCONCLUSIVE: anything else. In every case the result is a 12-signal exploratory "
    "pilot finding, never a confirmed utility.")


def _h(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


# ------------------------------------------------------------------------------------------- statistics
def bootstrap_ci(diffs: list[float], b: int = BOOT_B, seed: str = BOOT_SEED) -> tuple[float, float]:
    """Percentile 95% CI of the mean paired difference, resampling signals with replacement."""
    rng = random.Random(seed)
    n = len(diffs)
    means = sorted(sum(diffs[rng.randrange(n)] for _ in range(n)) / n for _ in range(b))
    return means[int(0.025 * b)], means[int(0.975 * b) - 1]


def sign_flip_p(diffs: list[float]) -> float:
    """Exact two-sided paired permutation test: share of all 2^n sign assignments whose |mean| >= observed |mean|."""
    n = len(diffs)
    obs = abs(sum(diffs)) / n
    hits = sum(abs(sum(s * d for s, d in zip(signs, diffs))) / n >= obs - 1e-12
               for signs in product((1, -1), repeat=n))
    return hits / 2 ** n


def holm(pvals: dict[str, float]) -> dict[str, float]:
    order = sorted(pvals, key=lambda k: (pvals[k], k))
    m, out, run = len(order), {}, 0.0
    for i, k in enumerate(order):
        run = max(run, min(1.0, (m - i) * pvals[k]))
        out[k] = run
    return out


def paired(scores: dict[str, dict[str, dict[str, int]]], x: str, y: str, metric: str) -> dict:
    """scores[signal][arm][metric]. Differences X - Y per signal, in signal order."""
    sids = sorted(scores)
    d = [scores[s][x][metric] - scores[s][y][metric] for s in sids]
    lo, hi = bootstrap_ci([float(v) for v in d], seed=f"{BOOT_SEED}|{x}-{y}|{metric}")
    return {"comparison": f"{x} vs {y}", "metric": metric, "n_signals": len(d), "diffs": d,
            "mean_diff": sum(d) / len(d), "median_diff": statistics.median(d),
            "wins": sum(v > 0 for v in d), "ties": sum(v == 0 for v in d), "losses": sum(v < 0 for v in d),
            "ci95": [lo, hi], "p_perm": sign_flip_p([float(v) for v in d])}


# ------------------------------------------------------------------------------------------- data
def read_completed(data: bytes) -> list[dict]:
    header, rows, problems = ga.parse_csv(data)
    if problems or header not in (list(ga.GRADER_COLUMNS), list(gp.TEMPLATE_COLUMNS)) or len(rows) != 48:
        raise ValueError("completed grading file is malformed")
    return rows


def unblind(completed_rows: list[dict], key: list[dict], call_rows: list[dict]) -> list[dict]:
    """Join grades to the key; verify the 12 x 4 mapping and the call log. Returns one record per response."""
    k = {(e["signal_id"], e["response_id"]): e for e in key}
    if len(k) != 48 or len(key) != 48:
        raise ValueError("unblinding key is not 48 unique entries")
    by_idx = {r["call_index"]: r for r in call_rows}
    out = []
    for r in completed_rows:
        e = k.get((r["signal_id"], r["response_id"]))
        if e is None:
            raise ValueError(f"no key entry for {r['signal_id']}/{r['response_id']}")
        src = by_idx.get(e["call_index"])
        if src is None or (src["uid"], src["arm"], src["repeat"], src["raw_sha256"]) != \
                (e["uid"], e["arm"], e["repeat"], e["raw_sha256"]) or src["valid"] is not True:
            raise ValueError(f"key entry {e['signal_id']}/{e['response_id']} disagrees with the call log")
        sc = {c: int(r[c]) for c in CRITERIA}
        if any(v not in (0, 1, 2) for v in sc.values()):
            raise ValueError("score outside 0-2")
        out.append({"signal_id": e["signal_id"], "response_id": e["response_id"], "arm": e["arm"],
                    "repeat": e["repeat"], "uid": e["uid"], "call_index": e["call_index"],
                    "raw_sha256": e["raw_sha256"], **sc, "total": sum(sc.values()),
                    "confidence": r.get("confidence", "").strip().lower(), "grader_notes": r.get("grader_notes", "")})
    for sid in sorted({o["signal_id"] for o in out}):
        arms = sorted(o["arm"] for o in out if o["signal_id"] == sid)
        reps = {o["repeat"] for o in out if o["signal_id"] == sid}
        if arms != list(ARMS) or len(reps) != 1:
            raise ValueError(f"{sid}: arms {arms}, repeats {sorted(reps)}")
    if sorted({o["signal_id"] for o in out}) != [f"S{i:02d}" for i in range(1, 13)]:
        raise ValueError("signals are not S01..S12")
    return sorted(out, key=lambda o: (o["signal_id"], o["response_id"]))


def analyse(records: list[dict]) -> dict:
    scores: dict = {}
    for r in records:
        scores.setdefault(r["signal_id"], {})[r["arm"]] = {m: r[m] for m in METRICS}
    arm = {}
    for a in ARMS:
        rs = [r for r in records if r["arm"] == a]
        arm[a] = {m: {"mean": sum(r[m] for r in rs) / len(rs), "median": statistics.median(r[m] for r in rs)}
                  for m in METRICS}
        arm[a]["n"] = len(rs)
        arm[a]["confidence"] = {c: sum(r["confidence"] == c for r in rs) for c in ("low", "medium", "high")}
        arm[a]["total_per_signal"] = [scores[s][a]["total"] for s in sorted(scores)]
    prim = {f"{x} vs {y}": paired(scores, x, y, "total") for x, y in PAIRS}
    adj = holm({k: v["p_perm"] for k, v in prim.items()})
    for k, v in prim.items():
        v["p_holm"] = adj[k]
    secondary = {f"{x} vs {y}|{m}": paired(scores, x, y, m) for x, y in PAIRS for m in CRITERIA}
    return {"arm": arm, "primary": prim, "secondary": secondary, "scores": scores,
            "decision": decide(arm, prim, secondary)}


def decide(arm: dict, prim: dict, secondary: dict) -> dict:
    per = {}
    for x in ("A", "B", "C"):
        t, u = prim[f"{x} vs P"], secondary[f"{x} vs P|trading_usefulness"]
        meets = (t["ci95"][0] > 0 and t["p_holm"] < ALPHA and arm[x]["trading_usefulness"]["mean"] >= 1.0
                 and u["ci95"][0] > 0)
        per[x] = {"total_vs_P_mean_diff": t["mean_diff"], "total_vs_P_ci95": t["ci95"], "total_vs_P_p_holm": t["p_holm"],
                  "usefulness_mean": arm[x]["trading_usefulness"]["mean"], "usefulness_vs_P_ci95": u["ci95"],
                  "meets_signal_rule": meets}
    if any(v["meets_signal_rule"] for v in per.values()):
        d = "UTILITY_SIGNAL_FOUND"
    elif all(arm[a]["trading_usefulness"]["mean"] < 1.0 for a in ARMS):
        d = "NO_CLEAR_UTILITY_SIGNAL"
    else:
        d = "INCONCLUSIVE"
    return {"decision": d, "rule": DECISION_RULE, "per_arm": per}


# ------------------------------------------------------------------------------------------- outputs
def _n(x) -> str:
    return f"{x:.3f}" if isinstance(x, float) else str(x)


def build_outputs(records: list[dict], res: dict, prov: dict) -> dict[str, str]:
    mapping = {"purpose": "unblinded grading records (after integrity audit SAFE_TO_UNBLIND)", "provenance": prov,
               "records": records}
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["section", "arm_or_comparison", "metric", "n", "mean", "median", "mean_diff", "median_diff", "wins",
                "ties", "losses", "ci95_low", "ci95_high", "p_perm_exact", "p_holm"])
    for a in ARMS:
        for m in METRICS:
            v = res["arm"][a][m]
            w.writerow(["arm", a, m, res["arm"][a]["n"], _n(v["mean"]), _n(v["median"])] + [""] * 9)
    for sec, block in (("pairwise_primary", res["primary"]), ("pairwise_secondary", res["secondary"])):
        for v in block.values():
            w.writerow([sec, v["comparison"], v["metric"], v["n_signals"], "", "", _n(v["mean_diff"]),
                        _n(float(v["median_diff"])), v["wins"], v["ties"], v["losses"], _n(v["ci95"][0]),
                        _n(v["ci95"][1]), _n(v["p_perm"]), _n(v.get("p_holm", "")) if "p_holm" in v else ""])
    md = analysis_md(res, prov)
    return {"unblinded_mapping.json": aup._json_text(mapping), "arm_level_analysis.csv": buf.getvalue(),
            "arm_level_analysis.md": md, "final_pilot_report.md": final_md(res, prov, records)}


def _arm_table(res) -> list[str]:
    L = ["| Arm | Mean /8 | Median /8 | Factual | Evidence | Usefulness | Non-redundancy | confidence (l/m/h) |",
         "|---|---:|---:|---:|---:|---:|---:|---|"]
    for a in ARMS:
        r = res["arm"][a]
        c = r["confidence"]
        L.append(f"| {a} | {r['total']['mean']:.2f} | {r['total']['median']:.1f} | "
                 + " | ".join(f"{r[m]['mean']:.2f}" for m in CRITERIA) + f" | {c['low']}/{c['medium']}/{c['high']} |")
    return L


def _pair_table(block, holm_col=True) -> list[str]:
    L = ["| Comparison | Mean diff | Median diff | Wins | Ties | Losses | 95% CI (bootstrap) | p exact | "
         + ("p Holm |" if holm_col else ""), "|---|---:|---:|---:|---:|---:|---|---:|" + ("---:|" if holm_col else "")]
    for v in block.values():
        L.append(f"| {v['comparison']}{'' if holm_col else ' · ' + v['metric']} | {v['mean_diff']:+.2f} | "
                 f"{float(v['median_diff']):+.1f} | {v['wins']} | {v['ties']} | {v['losses']} | "
                 f"[{v['ci95'][0]:+.2f}, {v['ci95'][1]:+.2f}] | {v['p_perm']:.4f} |"
                 + (f" {v['p_holm']:.4f} |" if holm_col else ""))
    return L


def analysis_md(res: dict, prov: dict) -> str:
    L = ["# Blind grading pilot: arm-level paired analysis", "",
         "Exploratory pilot: 12 signals, one grader, one repeat per signal. Totals are 0-8 per response.", "",
         "## Per arm", ""] + _arm_table(res) + [
         "", "## Per signal totals", "", "| signal | " + " | ".join(ARMS) + " |", "|---|" + "---:|" * 4]
    for s in sorted(res["scores"]):
        L.append(f"| {s} | " + " | ".join(str(res["scores"][s][a]["total"]) for a in ARMS) + " |")
    L += ["", "## Primary: paired differences on total (row arm minus column arm)", "",
          "Exact two-sided sign-flip permutation test over all 2^12 sign assignments; Holm adjustment across the six "
          "comparisons. p-values are descriptive for a 12-signal pilot, not proof.", ""] + _pair_table(res["primary"])
    L += ["", "## Secondary: paired differences per criterion (unadjusted)", ""] + _pair_table(res["secondary"], False)
    L += ["", "## Pre-specified decision rule", "", DECISION_RULE, "",
          f"**Decision: `{res['decision']['decision']}`**", "", "| arm | total − P | CI | p Holm | usefulness mean | "
          "usefulness − P CI | meets rule |", "|---|---:|---|---:|---:|---|---|"]
    for a, v in res["decision"]["per_arm"].items():
        L.append(f"| {a} | {v['total_vs_P_mean_diff']:+.2f} | [{v['total_vs_P_ci95'][0]:+.2f}, "
                 f"{v['total_vs_P_ci95'][1]:+.2f}] | {v['total_vs_P_p_holm']:.4f} | {v['usefulness_mean']:.2f} | "
                 f"[{v['usefulness_vs_P_ci95'][0]:+.2f}, {v['usefulness_vs_P_ci95'][1]:+.2f}] | "
                 f"{v['meets_signal_rule']} |")
    L += ["", "## Provenance", ""] + [f"- {k}: `{v}`" for k, v in prov.items()] + [""]
    return "\n".join(L)


def robustness(res: dict) -> dict:
    """For each arm that meets the rule: how many single usefulness grades (1 -> 0) would push its mean below 1.0,
    and whether its usefulness grades vary at all (a zero-variance bootstrap CI is degenerate, not certain)."""
    out = {}
    for x, v in res["decision"]["per_arm"].items():
        u = [res["scores"][s][x]["trading_usefulness"] for s in sorted(res["scores"])]
        out[x] = {"usefulness_grades": u, "usefulness_sum": sum(u), "zero_variance": len(set(u)) == 1,
                  "grades_to_flip": (sum(u) - len(u) + 1) if v["meets_signal_rule"] else None,
                  "usefulness_2_count": sum(g == 2 for g in u)}
    return out


def final_md(res: dict, prov: dict, records: list[dict]) -> str:
    d = res["decision"]["decision"]
    cp = res["primary"]["C vs P"]
    cps = {m: res["secondary"][f"C vs P|{m}"] for m in CRITERIA}
    L = ["# AI utility pilot v1: blind human grading pilot, final report", "",
         f"**Decision: `{d}`** (pre-specified rule; exploratory 12-signal pilot, not a confirmation).", "",
         "## Scope", "",
         "- Source run `ai-utility-pilot-v1_full_20261130T053448Z`, status PARTIAL_EARLY_STOPPED (1029/1440 calls).",
         "- 12 signals chosen by seeded hash from the 84 eligible complete blocks; one seeded repeat per signal; 4 "
         "blinded responses each (48). One grader, rubric 0-2 on four criteria.",
         f"- Integrity audit: `{prov['audit_verdict']}` / `{prov['audit_decision']}` before unblinding.", "",
         "## Human grading by arm", ""] + _arm_table(res) + [
         "", "## Paired comparisons on total", ""] + _pair_table(res["primary"]) + [
         "", "## C vs P (same input format; P is another signal's window)", "",
         f"- Total: mean diff {cp['mean_diff']:+.2f}, CI [{cp['ci95'][0]:+.2f}, {cp['ci95'][1]:+.2f}], "
         f"W/T/L {cp['wins']}/{cp['ties']}/{cp['losses']}, Holm p {cp['p_holm']:.4f}."]
    for m, v in cps.items():
        L.append(f"- {m}: mean diff {v['mean_diff']:+.2f}, CI [{v['ci95'][0]:+.2f}, {v['ci95'][1]:+.2f}], "
                 f"W/T/L {v['wins']}/{v['ties']}/{v['losses']}.")
    rb = robustness(res)
    arm = res["arm"]
    sec = res["secondary"]
    L += ["", "## Decision rule (fixed before arm-level results)", "", DECISION_RULE, "",
          "## Decision robustness", ""]
    for x, v in rb.items():
        if v["grades_to_flip"] is not None:
            L.append(f"- {x} meets the rule with usefulness grades {v['usefulness_grades']} (sum {v['usefulness_sum']}"
                     f"/12, mean exactly at or above the 1.0 threshold). Lowering {v['grades_to_flip']} of them by one "
                     "would make its mean < 1.0 and change the decision. Zero-variance grades make its usefulness CI "
                     f"degenerate: {v['zero_variance']}. Responses graded 2 ('real added value') on usefulness: "
                     f"{v['usefulness_2_count']}.")
    L.append(f"- Across all 48 responses, usefulness grade 2 was given {sum(r['trading_usefulness'] == 2 for r in records)}"
             " times.")
    L += ["", "## Interpretation (these 12 signals and these repeats only)", "",
          f"- What separates the arms is mainly correctness, not usefulness. A and B score "
          f"{arm['A']['total']['mean']:.2f} and {arm['B']['total']['mean']:.2f}/8; C and P score "
          f"{arm['C']['total']['mean']:.2f} and {arm['P']['total']['mean']:.2f}/8. The gap comes from factual "
          f"correctness and evidence grounding (A − C: {sec['A vs C|factual_correctness']['mean_diff']:+.2f} and "
          f"{sec['A vs C|evidence_grounding']['mean_diff']:+.2f}; B − C: "
          f"{sec['B vs C|factual_correctness']['mean_diff']:+.2f} and {sec['B vs C|evidence_grounding']['mean_diff']:+.2f}).",
          f"- C vs P: total {cp['mean_diff']:+.2f}, CI [{cp['ci95'][0]:+.2f}, {cp['ci95'][1]:+.2f}]: the grader could "
          "not tell the real-window responses from the placebo. Both were graded mostly incorrect and ungrounded, "
          "so the price-window arm showed no usefulness here and no difference from its placebo.",
          f"- A: correct and grounded (factual {arm['A']['factual_correctness']['mean']:.2f}), graded non-redundant "
          f"({arm['A']['non_redundancy']['mean']:.2f}) but with usefulness {arm['A']['trading_usefulness']['mean']:.2f}"
          ": accurate restatement of identifiers that is of no use for a trading decision.",
          f"- B: the only arm graded at all useful (usefulness {arm['B']['trading_usefulness']['mean']:.2f}, i.e. "
          "'somewhat useful', never 'real added value'), with non-redundancy "
          f"{arm['B']['non_redundancy']['mean']:.2f}. B's input fields are all fields of the deterministic control "
          f"report D (checked against the frozen controls_D.json: {res.get('b_input_subset_of_d')}), and the grader saw D "
          "as the reference. "
          "Whether B adds anything beyond D is therefore not shown by this rubric.",
          "- The decision label follows the pre-specified rule. It is a weak, threshold-level pilot signal for B, "
          "not confirmed utility, and it does not show utility relative to the deterministic control D.", ""]
    L += ["## Next step", "",
          "- A confirmation experiment is required before any utility claim: a pre-registered comparison of B "
          "against the deterministic control D itself (does B's text add anything the D report does not already "
          "give?), on new signals not used in this pilot, with at least two independent graders and an "
          "agreement measure.",
          "- A and C need no further investment on this evidence: A was graded useless, and C was indistinguishable "
          "from its placebo.", "",
          "## Limitations", "",
          "- 12 signals, one repeat each, one grader: low power, wide intervals, exploratory only; no extrapolation "
          "to the 85 complete or 120 sampled signals.",
          "- The full 1,440-call design was not completed (85/120 signals); repeat stability is not established, so "
          "results hold only for these 12 signals and these repeats.",
          "- Grader provenance: the design requires a human grader; this has not been independently confirmed in "
          "the record.",
          "- All 48 confidence values are identical, so confidence carries no information here.",
          "- Blinding hides labels but not response form (identifier fields / categorical context / price windows), "
          "which a grader can partly recognise (integrity audit warnings F01/F02).",
          "- Human scores are a separate evidence layer from the automated claim metrics; the two are not combined.",
          "", "## Provenance", ""] + [f"- {k}: `{v}`" for k, v in prov.items()] + [""]
    return "\n".join(L)


# ------------------------------------------------------------------------------------------- main
def gate(pilot: Path, completed: Path, audit_report: Path) -> dict:
    if not completed.is_file():
        raise SystemExit(f"REFUSED: completed grading file {completed} not found")
    if not audit_report.is_file():
        raise SystemExit(f"REFUSED: integrity audit report {audit_report} not found")
    rep = audit_report.read_text(encoding="utf-8")
    verdict = re.search(r"## 1\. Verdict\s+\*\*(\w+)\*\*", rep)
    decision = re.search(r"### `(\w+)`", rep.split("## 11. Decision gate")[-1])
    graded = re.search(r"graded file: `([^`]+)` \(SHA-256 `([0-9a-f]{64})`\)", rep)
    if not (verdict and decision and graded) or verdict.group(1) not in ("PASS", "PASS_WITH_WARNINGS") \
            or decision.group(1) != "SAFE_TO_UNBLIND":
        raise SystemExit("REFUSED: the integrity audit does not allow unblinding")
    if graded.group(2) != _h(completed.read_bytes()) or graded.group(1) != completed.name:
        raise SystemExit("REFUSED: the completed grading file differs from the one the audit checked")
    listed = dict(re.findall(r"- `([^`]+)`: `([0-9a-f]{64})`",
                             (pilot / "pilot_report.md").read_text(encoding="utf-8").split("## Generated file SHA-256")[-1]))
    for n in ("unblinding_key.json", "grading_template.csv"):
        if _h((pilot / n).read_bytes()) != listed.get(n):
            raise SystemExit(f"REFUSED: {n} differs from its generated hash")
    return {"audit_report": audit_report.name, "audit_report_sha256": _h(audit_report.read_bytes()),
            "audit_verdict": verdict.group(1), "audit_decision": decision.group(1),
            "completed_file": completed.name, "completed_sha256": graded.group(2),
            "unblinding_key_sha256": listed["unblinding_key.json"], "template_sha256": listed["grading_template.csv"],
            "bootstrap": f"B={BOOT_B}, seed={BOOT_SEED}", "permutation": "exact sign-flip, 2^12 assignments"}


def run(pilot: Path, frozen: Path, run_dir: Path, completed: Path, audit_report: Path) -> dict[str, str]:
    prov = gate(pilot, completed, audit_report)
    call_rows, _, _, controls, _ = ga.load_sources(frozen, run_dir)
    import backtest.ai_utility_pilot as pl
    b_subset = all(set(pl.B_FIELDS) <= set(c) for c in controls.values())
    key = json.loads((pilot / "unblinding_key.json").read_text(encoding="utf-8"))["entries"]
    records = unblind(read_completed(completed.read_bytes()), key, call_rows)
    res = analyse(records)
    res["b_input_subset_of_d"] = b_subset
    return build_outputs(records, res, prov)


def main() -> None:
    ap = argparse.ArgumentParser(description="unblinding + arm-level paired analysis of the grading pilot")
    ap.add_argument("--frozen-run", required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--completed", default=ga.COMPLETED_NAME)
    ap.add_argument("--audit-report", default=AUDIT_REPORT)
    ap.add_argument("--out", default=None, help="output directory (default: the pilot directory)")
    args = ap.parse_args()
    run_dir = aup.OUT_ROOT / args.run_id
    pilot = run_dir / gp.PILOT_DIR
    out = Path(args.out) if args.out else pilot
    clash = [n for n in OUTPUTS if (out / n).exists()]
    if clash:
        sys.exit(f"REFUSED: outputs already exist (write-once): {clash}")
    before = {p.name: _h(p.read_bytes()) for p in pilot.iterdir() if p.is_file()}
    files = run(pilot, aup.OUT_ROOT / args.frozen_run, run_dir, pilot / args.completed, pilot / args.audit_report)
    if {p.name: _h(p.read_bytes()) for p in pilot.iterdir() if p.is_file()} != before:
        sys.exit("REFUSED: pilot files changed during the analysis; nothing written")
    out.mkdir(parents=True, exist_ok=True)
    for n in OUTPUTS:
        (out / n).write_text(files[n], encoding="utf-8", newline="\n")
    print(f"out={out}")
    print("decision=" + re.search(r"\*\*Decision: `(\w+)`", files["final_pilot_report.md"]).group(1))


if __name__ == "__main__":
    main()
