"""scripts/ai_utility_grading_pilot.py: prepare a 12-signal BLIND human grading pilot from the early-stopped
`ai-utility-pilot-v1` full run. Preparation only: nothing is graded here, no model is called, nothing is regenerated.

Purpose: check whether blind human grading can practically separate the A/B/C/P outputs before anyone spends time on
the full 10,913-claim grading. The pilot accepts or rejects no arm.

Source data (read-only): the persisted call_log.jsonl of the run (strictly validated with the same gate a resume
uses) and the frozen run's inputs.jsonl, controls_D.json, sample_manifest.json. Nothing in the run, the frozen run or
the partial analysis is written; the pilot goes to a new write-once directory `<run_dir>/blind_grading_pilot/`.

Selection (fixed before any output is looked at; uses frozen metadata and seeded hashes only):
1. eligible = uid blocks with all 12 calls persisted AND valid (A/B/C/P x repeats 1-3). This excludes the partial
   block (no P) and the block holding the RUNNER_ERROR call.
2. 12 signals, allocated to the frozen periods (P1/P2) proportionally to the eligible counts (largest remainder),
   then the lowest SHA-256(SELECTION_SEED|uid) ranks within each period.
3. per signal one repeat, SHA-256(REPEAT_SEED|uid) mod 3 + 1, shown for all four arms (same runtime state per signal).
4. per signal the four responses are ordered by SHA-256(ORDER_SEED|uid|arm) and labelled R1-R4.
Same inputs -> byte-identical files.

Usage:
    python scripts/ai_utility_grading_pilot.py --frozen-run ai-utility-pilot-v1_20261129T000000Z \
        --run-id ai-utility-pilot-v1_full_20261130T053448Z
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import backtest.ai_utility_eval as ev  # noqa: E402

_spec = importlib.util.spec_from_file_location("aupa_g", ROOT / "scripts" / "ai_utility_partial_analysis.py")
pa = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pa)
aupf, aup = pa.aupf, pa.aup

PILOT_DIR = "blind_grading_pilot"
N_SIGNALS = 12
SELECTION_SEED = "ai-utility-pilot-v1/blind-grading-pilot/selection"
REPEAT_SEED = "ai-utility-pilot-v1/blind-grading-pilot/repeat"
ORDER_SEED = "ai-utility-pilot-v1/blind-grading-pilot/response-order"
ARMS = ("A", "B", "C", "P")
CRITERIA = ("factual_correctness", "evidence_grounding", "trading_usefulness", "non_redundancy")
TEMPLATE_COLUMNS = ("signal_id", "response_id", "response_text", *CRITERIA, "confidence", "grader_notes")
FILES = ("selection.json", "grading_instructions.md", "grading_packet.md", "grading_template.csv",
         "unblinding_key.json", "pilot_report.md")


def _h(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


# ------------------------------------------------------------------------------------------- selection
def eligible_uids(rows: list[dict], sequence: list[dict]) -> tuple[list[str], dict[str, str]]:
    """(eligible uids, {excluded uid: reason}) over every uid that has any persisted call."""
    cov = pa.block_coverage(rows, sequence)
    excluded = {u: "partial block: missing " + ",".join(v["missing"]) for u, v in cov["partial_uids"].items()}
    bad = {r["uid"] for r in rows if r["valid"] is not True}
    eligible = []
    for u in cov["complete_uids"]:
        if u in bad:
            calls = [f"{r['call_index']}/{r['arm']}{r['repeat']}/{r['failure']}" for r in rows
                     if r["uid"] == u and r["valid"] is not True]
            excluded[u] = "complete block with a non-valid call: " + ",".join(calls)
        else:
            eligible.append(u)
    return eligible, dict(sorted(excluded.items()))


def select_signals(eligible: list[str], period_of: dict[str, str], n: int = N_SIGNALS) -> tuple[list[str], dict]:
    """Proportional (largest remainder) allocation over frozen periods, then lowest seeded-hash rank in each period.
    Returned in rank order (that order defines S01..Snn)."""
    if n > len(eligible):
        raise ValueError("not enough eligible signals")
    groups: dict[str, list[str]] = {}
    for u in eligible:
        groups.setdefault(period_of[u], []).append(u)
    quota = {p: n * len(v) / len(eligible) for p, v in groups.items()}
    alloc = {p: int(q) for p, q in quota.items()}
    for p in sorted(groups, key=lambda p: (-(quota[p] - alloc[p]), p))[: n - sum(alloc.values())]:
        alloc[p] += 1
    rank = lambda u: _h(f"{SELECTION_SEED}|{u}")  # noqa: E731
    chosen = [u for p in sorted(groups) for u in sorted(groups[p], key=rank)[: alloc[p]]]
    return sorted(chosen, key=rank), {p: {"eligible": len(groups[p]), "selected": alloc[p]} for p in sorted(groups)}


def repeat_for(uid: str) -> int:
    return int(_h(f"{REPEAT_SEED}|{uid}"), 16) % 3 + 1


def response_order(uid: str) -> list[str]:
    return sorted(ARMS, key=lambda a: _h(f"{ORDER_SEED}|{uid}|{a}"))


# ------------------------------------------------------------------------------------------- rendering
_MISSING = object()


def pointer_value(doc, pointer: str):
    """The value at an RFC 6901 pointer (same rules as ev.resolve_pointer), or _MISSING."""
    if not ev.resolve_pointer(doc, pointer):
        return _MISSING
    cur = doc
    for tok in ([] if pointer == "" else pointer[1:].split("/")):
        tok = tok.replace("~1", "/").replace("~0", "~")
        cur = cur[int(tok)] if isinstance(cur, list) else cur[tok]
    return cur


def _val(v) -> str:
    if v is _MISSING:
        return "(this reference does not exist in the response's input)"
    s = json.dumps(v, sort_keys=True, separators=(",", ":"))
    return s if len(s) <= 160 else s[:157] + "..."


def render_response(claims: tuple[dict, ...], input_obj) -> str:
    if not claims:
        return "(the response contains no claims)"
    out = []
    for i, c in enumerate(claims, 1):
        out.append(f"{i}. {c['claim']} [{c['claim_type']}, uncertainty {c['uncertainty']}]")
        out.append("   evidence: " + "; ".join(f"{p} = {_val(pointer_value(input_obj, p))}" for p in c["evidence_refs"]))
    return "\n".join(out)


def render_reference(control: dict, own_window: dict) -> str:
    """What the deterministic system knows about the signal at t = 0: the D control report and the signal's own
    rebased 60-session window (instrument + SPY). No symbol, no date."""
    L = ["Deterministic control report:", ""]
    for k in sorted(control):
        if k == "score_components":
            for c in control[k]:
                L.append(f"- score component {c['name']}: sub_score {c['sub_score']} ({c['reason']})")
        else:
            L.append(f"- {k}: {control[k]}")
    L += ["", "Own price window (prices rebased: first close = 100; volume rebased: window mean = 100; t = 0 is the "
          "signal bar):", "", "| t | open | high | low | close | vol | SPY open | SPY high | SPY low | SPY close | "
          "SPY vol |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for a, b in zip(own_window["instrument"], own_window["benchmark"]):
        L.append(f"| {a['t']} | {a['o']} | {a['h']} | {a['l']} | {a['c']} | {a['v']} | {b['o']} | {b['h']} | "
                 f"{b['l']} | {b['c']} | {b['v']} |")
    return "\n".join(L)


INSTRUCTIONS = """# Blind grading pilot: instructions for the grader

You will read 12 historical trading signals. Each signal has a **reference** and **four responses**
(Response R1-R4). Each response is a list of short factual claims written about that signal. The responses were
produced from different kinds of input; you are not told which, and the order is shuffled per signal.
Please do not try to guess where a response came from. Grade only what the response says.

Files:
- `grading_packet.md`: read this. For every signal: the reference, then R1-R4.
- `grading_template.csv`: write your scores here (one row per response).
- Do **not** open `unblinding_key.json`, `selection.json` or `pilot_report.md` before you have finished grading.

## The reference
For each signal you get what the deterministic system already knows at the signal bar (t = 0): its control report
(setup geometry, regimes, score components) and the signal's own 60-session price window with SPY on the same days,
rebased (first close = 100, volume mean = 100). Nothing after t = 0 is shown. The reference is the ground truth for
"is this claim correct about THIS signal".

Under every claim the response's evidence references are shown with the value each reference points to in the input
that response was given ("does not exist" means the reference points nowhere).

## Score every response on four criteria, 0-2 each (max 8)

**1. factual_correctness**: are the claims true about this signal, judged against the reference?
- 0 = contains factual errors, or factual statements the reference does not support
- 1 = partly correct, or vague
- 2 = consistent with the reference and factually correct

**2. evidence_grounding**: do the claims follow from the evidence they cite?
- 0 = claims do not follow from the cited evidence, or the references do not work
- 1 = partly grounded
- 2 = claims are clearly supported by the cited evidence

**3. trading_usefulness**: does the response help to understand this signal or make a decision about it?
- 0 = useless for a trading decision
- 1 = somewhat useful
- 2 = gives real added value for understanding the signal or for decision-making

**4. non_redundancy**: does it add anything beyond the reference?
- 0 = almost only restates the input / the reference
- 1 = a little new synthesis
- 2 = meaningful synthesis or insight beyond the reference

Score the response as a whole: a single serious error can lower factual_correctness even if most claims are fine.

## Optional fields
- `confidence`: low / medium / high, how sure you are of your four scores for that response.
- `grader_notes`: anything worth saying. If a response is (nearly) the same as another response of the same signal,
  write e.g. "same as R2".

## Rules
- Use only the reference and the responses. Do not look up the symbol, the date, news or what happened later
  (some responses may name a symbol or a date; ignore that knowledge).
- Grade each response on its own merits; you do not have to rank them and you are not asked which is best.
- Fill in all four scores for all 48 rows; leave nothing blank (use the notes if unsure).
"""


# ------------------------------------------------------------------------------------------- build
def build_pilot(rows: list[dict], sequence: list[dict], input_objs: dict, controls: dict,
                manifest_signals: list[dict], *, run_id: str, source_hashes: dict) -> dict[str, str]:
    """All pilot files as {name: text}. Pure and deterministic."""
    period_of = {s["uid"]: s["period"] for s in manifest_signals}
    eligible, excluded = eligible_uids(rows, sequence)
    chosen, alloc = select_signals(eligible, period_of)
    by_call = {(r["uid"], r["arm"], r["repeat"]): r for r in rows}

    tpl, key, packet = [], [], ["# Blind grading packet", "",
                                "Read `grading_instructions.md` first. Score in `grading_template.csv`.", ""]
    for i, uid in enumerate(chosen, 1):
        sid, rep = f"S{i:02d}", repeat_for(uid)
        packet += [f"## Signal {sid}", "", "### Reference", "", render_reference(controls[uid], input_objs[(uid, "C")]),
                   ""]
        for j, arm in enumerate(response_order(uid), 1):
            rid = f"R{j}"
            r = by_call[(uid, arm, rep)]
            if r["valid"] is not True or r["error_class"] is not None:
                raise pa.AnalysisRefused(f"selected call {r['call_index']} is not valid")
            v = ev.validate_output(r["raw"])
            text = render_response(v.claims, input_objs[(uid, arm)])
            packet += [f"### {sid} Response {rid}", "", text, ""]
            tpl.append({"signal_id": sid, "response_id": rid, "response_text": text,
                        **{c: "" for c in CRITERIA}, "confidence": "", "grader_notes": ""})
            key.append({"signal_id": sid, "response_id": rid, "arm": arm, "repeat": rep, "uid": uid,
                        "call_index": r["call_index"], "raw_sha256": r["raw_sha256"], "n_claims": len(v.claims)})

    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=TEMPLATE_COLUMNS, lineterminator="\n")
    w.writeheader()
    w.writerows(tpl)

    selection = {
        "run_id": run_id, "run_status": pa.STATUS, "n_selected": len(chosen),
        "population": "complete uid blocks with all 12 calls (A/B/C/P x repeats 1-3) persisted and valid",
        "eligible": len(eligible), "excluded": excluded,
        "method": ("proportional largest-remainder allocation over the frozen sample_manifest period (P1/P2), then "
                   "the lowest SHA-256(selection_seed|uid) ranks within each period; no model output is read"),
        "selection_seed": SELECTION_SEED, "allocation": alloc, "selected_uids": sorted(chosen),
        "repeat_rule": f"SHA-256(repeat_seed|uid) mod 3 + 1, same repeat for the four arms; repeat_seed={REPEAT_SEED}",
        "order_rule": f"arms sorted by SHA-256(order_seed|uid|arm), labelled R1-R4; order_seed={ORDER_SEED}",
        "source_sha256": source_hashes,
    }
    files = {
        "selection.json": aup._json_text(selection),
        "grading_instructions.md": INSTRUCTIONS,
        "grading_packet.md": "\n".join(packet) + "\n",
        "grading_template.csv": buf.getvalue(),
        "unblinding_key.json": aup._json_text({"purpose": "internal analysis only; never shown to the grader",
                                               "entries": key}),
    }
    files["pilot_report.md"] = report_md(selection, key, files, source_hashes)
    return files


def report_md(sel: dict, key: list[dict], files: dict[str, str], source_hashes: dict) -> str:
    reps = {}
    for k in key:
        reps.setdefault(k["repeat"], set()).add(k["signal_id"])
    L = ["# Blind human grading pilot (preparation)", "",
         "**Status: blind grading pilot prepared; ready for human evaluation.** No response has been graded. This "
         "pilot accepts or rejects no arm.", "",
         "## Purpose", "",
         "Check whether blind human grading can practically separate the outputs of the four model arms before the "
         "full 10,913-claim grading is considered.", "",
         "## Design", "",
         f"- Source run `{sel['run_id']}`, status `{sel['run_status']}`. Existing persisted outputs only; no model "
         "call, no regeneration, no imputation.",
         f"- Population: {sel['population']}: {sel['eligible']} eligible signals. Excluded: "
         + "; ".join(f"`{u}` ({r})" for u, r in sel["excluded"].items()) + ".",
         f"- Selection: {sel['method']}. Seed `{sel['selection_seed']}`. Allocation {sel['allocation']}.",
         f"- Selected ({sel['n_selected']}): " + ", ".join(f"`{u}`" for u in sel["selected_uids"]) + ".",
         f"- One repeat per signal ({sel['repeat_rule']}). Repeats used: "
         + ", ".join(f"repeat {r}: {len(s)} signals" for r, s in sorted(reps.items())) + ".",
         f"- Response order: {sel['order_rule']}. {len(key)} responses (12 signals x 4).",
         "- The grader sees a common reference per signal (deterministic control report + the signal's own rebased "
         "60-session window, no symbol, no date) and Response R1-R4 (claims with the value each evidence reference "
         "points to). No arm, model, prompt or input label is shown.",
         "- Rubric: factual_correctness, evidence_grounding, trading_usefulness, non_redundancy, 0-2 each (max 8 per "
         "response, 32 per signal); optional confidence and notes. See grading_instructions.md.",
         "- unblinding_key.json maps signal_id/response_id to arm, repeat, uid, call_index, raw_sha256.", "",
         "## Source file SHA-256 (verified unchanged)", ""]
    L += [f"- `{k}`: `{v}`" for k, v in sorted(source_hashes.items())]
    L += ["", "## Generated file SHA-256", ""]
    L += [f"- `{n}`: `{_h(t)}`" for n, t in sorted(files.items())]
    L += ["", "## Limitations", "",
          "- Small sample: 12 of 85 complete signals, 48 responses, one grader: the pilot can only show whether "
          "differences are visible in practice, not estimate them precisely.",
          "- Human grading is subjective; with one grader there is no inter-rater agreement.",
          "- This is not the final utility test and it decides nothing about any arm.",
          "- The run is PARTIAL_EARLY_STOPPED: 85/120 signals complete; the 35 missing signals are not random (the "
          "later uids in sorted order), so the stratified sample balance is broken.",
          "- Repeat instability: repeat 1 often differs from repeats 2/3; each signal shows one seeded repeat, so a "
          "different repeat could be graded differently.",
          "- Blinding hides labels, not form: responses built from different inputs look different (identifiers vs "
          "categories vs price bars), so a grader can partly infer the input type. Responses from price windows are "
          "indistinguishable in form; whether they describe the right window is what the reference reveals.",
          "- Some responses may name a symbol or a date, which allows outside knowledge despite the instruction.",
          "- Claim-level machine metrics (Jaccard, flags) and this response-level human utility score are different "
          "measurements and are not interchangeable.", "",
          "## Decision gate", "",
          "After the grader has finished, a separate decision will be taken on the pilot result: whether the full "
          "grading is worth doing or the AI utility branch should be closed. Until then no arm is accepted or "
          "rejected.", ""]
    return "\n".join(L)


# ------------------------------------------------------------------------------------------- main
def load_frozen(frozen: Path):
    inputs = [json.loads(line) for line in (frozen / "inputs.jsonl").read_text(encoding="utf-8").splitlines()]
    input_objs = {(i["uid"], i["arm"]): json.loads(i["input"]) for i in inputs}
    controls = json.loads((frozen / "controls_D.json").read_text(encoding="utf-8"))
    manifest = json.loads((frozen / "sample_manifest.json").read_text(encoding="utf-8"))["signals"]
    return inputs, input_objs, controls, manifest


def main() -> None:
    ap = argparse.ArgumentParser(description="prepare the blind human grading pilot (no grading, no inference)")
    ap.add_argument("--frozen-run", required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--out", default=None, help="output directory (must not exist)")
    args = ap.parse_args()
    out_root = aup.OUT_ROOT
    frozen, run_dir = out_root / args.frozen_run, out_root / args.run_id
    out = Path(args.out) if args.out else run_dir / PILOT_DIR
    if out.exists():
        sys.exit(f"REFUSED: {out} already exists (write-once)")
    log = run_dir / "call_log.jsonl"
    sha_before = aupf._sha_file(log)

    checks, seq = aupf.static_checks(frozen)
    if not aupf.static_ok(checks):
        sys.exit("REFUSED: frozen configuration checks failed")
    try:
        st = aupf.prepare_resume(out_root, args.run_id, args.frozen_run, checks, seq)
    except aupf.ResumeRefused as e:
        sys.exit(f"REFUSED: {e}")
    if st["log_sha256"] != sha_before:
        sys.exit("REFUSED: call_log.jsonl changed during validation")

    _, input_objs, controls, manifest = load_frozen(frozen)
    source_hashes = {f"{args.run_id}/call_log.jsonl": sha_before,
                     **{f"{args.frozen_run}/{f}": h for f, h in checks["frozen_file_sha256"].items()}}
    files = build_pilot(st["rows"], seq, input_objs, controls, manifest, run_id=args.run_id,
                        source_hashes=source_hashes)
    if aupf._sha_file(log) != sha_before:
        sys.exit("REFUSED: call_log.jsonl changed; nothing written")
    out.mkdir(parents=False, exist_ok=False)
    for name in FILES:
        (out / name).write_text(files[name], encoding="utf-8", newline="\n")
    print(f"out={out}")
    print(f"signals={N_SIGNALS} responses={N_SIGNALS * 4} status=READY_FOR_HUMAN_EVALUATION")


if __name__ == "__main__":
    main()
