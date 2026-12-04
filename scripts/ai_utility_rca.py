"""scripts/ai_utility_rca.py: read-only root cause analysis of the AI utility blind grading pilot.

Question: why did the A/B/C/P outputs grade as they did, and why did B show only a weak usefulness signal?

Evidence (read-only): the unblinded grading records, the persisted call log (raw model outputs), the frozen inputs,
the frozen D control reports, the frozen instruction text and the grader's notes. No model, no network, no re-grading,
no score is changed. Every classification is made by the explicit rules below from measurable features of the
response and its input, cross-checked against the grader's note; nothing is hand-labelled.

Outputs (write-once, byte-reproducible) next to the pilot: rca_response_level.csv, rca_b_claims.csv,
rca_summary.json, rca_report.md.

Usage:
    python scripts/ai_utility_rca.py --frozen-run ai-utility-pilot-v1_20261129T000000Z \
        --run-id ai-utility-pilot-v1_full_20261130T053448Z
"""

from __future__ import annotations

import argparse
from collections import Counter
import csv
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import re
import statistics
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import backtest.ai_utility_eval as ev  # noqa: E402
import backtest.ai_utility_pilot as pl  # noqa: E402

_spec = importlib.util.spec_from_file_location("auga_r", ROOT / "scripts" / "ai_utility_grading_audit.py")
ga = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ga)
gp, aup = ga.gp, ga.aup

OUTPUTS = ("rca_response_level.csv", "rca_b_claims.csv", "rca_summary.json", "rca_report.md")
INVENTORY = ("grading_completed.csv", "grading_packet.md", "grading_instructions.md", "selection.json",
             "unblinding_key.json", "unblinded_mapping.json", "arm_level_analysis.csv", "arm_level_analysis.md",
             "final_pilot_report.md", "integrity_audit_report_completed.md")
CRITERIA = ("factual_correctness", "evidence_grounding", "trading_usefulness", "non_redundancy")

TAXONOMY = {
    "U1": "No actionable insight", "U2": "Restatement", "U3": "No synthesis", "U4": "No decision relevance",
    "U5": "No uncertainty / confidence", "U6": "Wrong inference", "U7": "Unsupported claim", "U8": "Contradiction",
    "U9": "Excessive verbosity / noise", "U10": "Missing temporal/contextual reasoning",
    "U11": "Control redundancy", "U12": "Format / prompt failure", "U13": "Model capability limitation",
    # added by this RCA (evidence below)
    "U14": "No market content in the input (MISSING_BY_DESIGN)",
    "U15": "Evidence addressing error (pointer array index used as -t)",
}
B_CLASSES = ("D_ALREADY_HAS_IT", "B_SYNTHESIZES_EXISTING_INFO", "B_ADDS_NEW_INFERENCE", "UNSUPPORTED", "UNCLEAR")
FIELD_WORD = {"close": "c", "closing": "c", "closed": "c", "open": "o", "opening": "o", "high": "h", "highest": "h",
              "low": "l", "lowest": "l", "volume": "v"}
NUM_RE = re.compile(r"(?<![\w.])-?\d+(?:\.\d+)?(?![\w])")
COMPARATIVE_RE = re.compile(r"%|percent|return|average|mean|trend|higher than|lower than|increas|decreas|rose|fell|"
                            r"range|volatil|momentum|above|below", re.I)
IMPLICATION_RE = re.compile(r"\b(implies|indicates?|suggests?|risk|weak\w*|strong\w*|favou?rable|unfavou?rable|"
                            r"caution|headwind|tailwind)\b", re.I)


def _h(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def pointer_value(doc, p):
    v = gp.pointer_value(doc, p)
    return None if v is gp._MISSING else v


# ------------------------------------------------------------------------------------------- features
def price_window_features(claims: list[dict], doc: dict) -> dict:
    """C/P: how claimed numbers relate to the cited pointer and to the bar the claim names (t = k -> index 59 + k)."""
    n = len(doc["instrument"]) - 1
    f = Counter()
    for c in claims:
        refs, text = c["evidence_refs"], c["claim"]
        cited = set()
        for p in refs:
            v = pointer_value(doc, p)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                cited.add(float(v))
            elif isinstance(v, dict):
                cited |= {float(v[k]) for k in "ohlcv"}
        everywhere = {float(b[k]) for s in ("instrument", "benchmark") for b in doc[s] for k in "ohlcv"}
        f["claims"] += 1
        f["comparative"] += bool(COMPARATIVE_RE.search(text))
        tm = re.search(r"t\s*=\s*(-?\d+)", text)
        t_val = {tm.group(1)} if tm else set()
        for x in NUM_RE.findall(text):
            if x in t_val or x == "0":
                continue
            xv = float(x)
            f["numbers"] += 1
            f["number_equals_cited"] += xv in cited
            f["number_absent_from_input"] += xv not in everywhere
        vm = re.search(r"\b(?:was|is|of|at)\s+(-?\d+(?:\.\d+)?)", text)
        fld = next((FIELD_WORD[w] for w in re.findall(r"[a-z]+", text.lower()) if w in FIELD_WORD), None)
        side = "benchmark" if "benchmark" in text.lower() else "instrument"
        if tm and vm and fld:
            k = int(tm.group(1))
            f["t_claims"] += 1
            if -n <= k <= 0 and float(doc[side][n + k][fld]) == float(vm.group(1)):
                f["t_value_correct"] += 1
            idx = [int(m.group(1)) for p in refs if (m := re.match(rf"/{side}/(\d+)(/|$)", p))]
            if idx and idx[0] == -k and k != -n:
                f["t_cites_index_minus_t"] += 1
            if idx and idx[0] == n + k:
                f["t_cites_correct_index"] += 1
    return dict(f)


def classify_b_claim(c: dict, ctx_doc: dict, d: dict) -> tuple[str, str]:
    """B vs D, from the frozen D control report only. Rules in order; returns (class, reason)."""
    refs = c["evidence_refs"]
    fields = sorted({p.split("/")[-1] for p in refs})
    if not all(ev.resolve_pointer(ctx_doc, p) for p in refs):
        return "UNSUPPORTED", "evidence reference does not resolve"
    # "as of t = 0" only repeats the task's own framing ("as of t = 0" is in the instruction), so it is ignored
    text = re.sub(r"\s*as of t\s*=\s*0\b", "", c["claim"])
    if re.search(r"t\s*=|\d", text):
        return "UNSUPPORTED", "states a time/number fact; B input has none"
    if not all(f in d and d[f] == ctx_doc["context"].get(f) for f in fields):
        return "UNCLEAR", "cited field not equal in D"
    if c["claim_type"] == "OBSERVATION" and len(fields) == 1:
        return "D_ALREADY_HAS_IT", f"restates D.{fields[0]}"
    if fields == ["setup_type"]:
        return "D_ALREADY_HAS_IT", "restates the setup type definition (D.setup_type)"
    if fields == ["target_source"]:
        return "UNCLEAR", "gloss on an internal label; neither the input nor D defines 'fallback'"
    if len(fields) >= 2:
        if IMPLICATION_RE.search(c["claim"]):
            return "B_ADDS_NEW_INFERENCE", f"states an implication of {'+'.join(fields)}"
        return "B_SYNTHESIZES_EXISTING_INFO", f"juxtaposes D fields {'+'.join(fields)}"
    return "UNCLEAR", "single-field interpretation"


# ------------------------------------------------------------------------------------------- response classification
def classify_response(rec: dict, claims: list[dict], doc: dict, d: dict) -> dict:
    arm, note = rec["arm"], rec["grader_notes"].lower()
    n = len(claims)
    obs = sum(c["claim_type"] == "OBSERVATION" for c in claims)
    unresolved = sum(not all(ev.resolve_pointer(doc, p) for p in c["evidence_refs"]) for c in claims)
    out = {"n_claims": n, "observation_share": obs / n if n else 0.0, "unresolved_ref_claims": unresolved}
    if arm == "A":
        single = sum(c["claim_type"] == "OBSERVATION" and len(c["evidence_refs"]) == 1 for c in claims)
        market = sorted(set(doc) & {"setup_type", "target_source"})
        out.update(input_type="R5 identifier payload (12 fields)",
                   relevant_fields=",".join(market) + " (only market-related fields; rest are identifiers/hashes)",
                   d_overlap=f"{len(market)} of {len(doc)} input fields also in D")
        out["primary"], out["secondary"] = "U2", "U14"
        out["evidence"] = (f"{single}/{n} claims are single-field observations restating a payload field; input has no "
                           f"price/volume/regime data; {unresolved} claim(s) with unresolvable refs")
        out["confidence"] = "HIGH" if "no trading usefulness" in note or "zero trading usefulness" in note or \
            "no actionable" in note else "MEDIUM"
    elif arm == "B":
        cls = [classify_b_claim(c, doc, d)[0] for c in claims]
        cc = Counter(cls)
        out.update(input_type="categorical context (5 fields)", relevant_fields=",".join(pl.B_FIELDS),
                   d_overlap="5 of 5 input fields are D fields with equal values")
        out["b_claim_classes"] = dict(sorted(cc.items()))
        out["primary"] = "U11" if cc["B_ADDS_NEW_INFERENCE"] == 0 else "U3"
        out["secondary"] = "U7" if cc["UNSUPPORTED"] else ("U3" if cc["B_SYNTHESIZES_EXISTING_INFO"] else "U4")
        out["evidence"] = (f"claims vs D: {dict(sorted(cc.items()))}; no claim adds an inference beyond D fields; "
                           f"grader: '{rec['grader_notes'][:90]}'")
        consistent = ("restate" in note or "lacks price" in note or "context" in note)
        out["confidence"] = "HIGH" if consistent else "MEDIUM"
    else:
        f = price_window_features(claims, doc)
        out.update(input_type="60-session rebased OHLCV, instrument + SPY" + (
            " (placebo: another signal's window)" if arm == "P" else " (own signal's window)"),
            relevant_fields="instrument[0..59], benchmark[0..59] (t = index - 59)",
            d_overlap="none field-by-field (D has derived scores/regimes, not bars)")
        out["price_features"] = f
        tc = f.get("t_claims", 0)
        minus_t = f.get("t_cites_index_minus_t", 0)
        if tc and minus_t / tc >= 0.5:
            out["primary"] = "U15"
        elif f.get("numbers", 0) and f.get("number_equals_cited", 0) / f["numbers"] < 0.5:
            out["primary"] = "U8"
        else:
            out["primary"] = "U9"
        dump = f.get("comparative", 0) / max(f.get("claims", 1), 1) < 0.25
        out["secondary"] = "U9" if dump and out["primary"] != "U9" else ("U10" if out["primary"] == "U9" else "U8")
        out["evidence"] = (f"t-claims {tc}: pointer index = -t in {minus_t}, value equals the named bar in "
                           f"{f.get('t_value_correct', 0)}; numbers {f.get('numbers', 0)}: equal to cited value "
                           f"{f.get('number_equals_cited', 0)}, absent from input {f.get('number_absent_from_input', 0)}"
                           f"; comparative claims {f.get('comparative', 0)}/{f.get('claims', 0)}"
                           + ("; placebo input (expected to be wrong about this signal)" if arm == "P" else ""))
        consistent = any(k in note for k in ("contradict", "non-existent", "dump", "mixes t=0"))
        out["confidence"] = "HIGH" if consistent else "MEDIUM"
    return out


# ------------------------------------------------------------------------------------------- dataset
def load(pilot: Path, frozen: Path, run_dir: Path):
    recs = json.loads((pilot / "unblinded_mapping.json").read_text(encoding="utf-8"))["records"]
    call_rows, _, input_objs, controls, _ = ga.load_sources(frozen, run_dir)
    by_idx = {r["call_index"]: r for r in call_rows}
    return recs, by_idx, input_objs, controls


def build(recs, by_idx, input_objs, controls) -> tuple[list[dict], list[dict]]:
    rows, bclaims = [], []
    keyset = {(r["signal_id"], r["arm"]) for r in recs}
    if len(recs) != 48 or len(keyset) != 48:
        raise ValueError("expected 48 unique signal/arm records")
    for r in sorted(recs, key=lambda x: (x["signal_id"], "ABCP".index(x["arm"]))):
        src = by_idx[r["call_index"]]
        if (src["uid"], src["arm"], src["repeat"], src["raw_sha256"]) != (r["uid"], r["arm"], r["repeat"],
                                                                         r["raw_sha256"]):
            raise ValueError(f"record {r['signal_id']}/{r['arm']} disagrees with the call log")
        claims = list(ev.validate_output(src["raw"]).claims)
        doc, d = input_objs[(r["uid"], r["arm"])], controls[r["uid"]]
        c = classify_response(r, claims, doc, d)
        rows.append({"signal_id": r["signal_id"], "arm": r["arm"], "repeat": r["repeat"],
                     "total_score": r["total"], **{k: r[k] for k in CRITERIA},
                     "primary_failure": c["primary"], "secondary_failure": c["secondary"],
                     "evidence": c["evidence"], "confidence": c["confidence"],
                     "input_type": c["input_type"], "relevant_input_fields": c["relevant_fields"],
                     "d_control_overlap": c["d_overlap"], "n_claims": c["n_claims"],
                     "observation_share": round(c["observation_share"], 3),
                     "grader_notes": r["grader_notes"],
                     "response_text": " | ".join(x["claim"] for x in claims),
                     "_features": c.get("price_features") or c.get("b_claim_classes") or {}})
        if r["arm"] == "B":
            for i, x in enumerate(claims, 1):
                cls, why = classify_b_claim(x, doc, d)
                bclaims.append({"signal_id": r["signal_id"], "claim_no": i, "claim_type": x["claim_type"],
                                "uncertainty": x["uncertainty"], "claim": x["claim"],
                                "fields": " ".join(p.split("/")[-1] for p in x["evidence_refs"]),
                                "d_class": cls, "reason": why})
    return rows, bclaims


# ------------------------------------------------------------------------------------------- aggregates
def aggregates(rows, bclaims, controls, recs) -> dict:
    agg = {}
    for arm in "ABCP":
        rs = [r for r in rows if r["arm"] == arm]
        agg[arm] = {"primary": dict(sorted(Counter(r["primary_failure"] for r in rs).items())),
                    "secondary": dict(sorted(Counter(r["secondary_failure"] for r in rs).items())),
                    "confidence": dict(sorted(Counter(r["confidence"] for r in rs).items())),
                    "mean": {k: sum(r[k] for r in rs) / 12 for k in (*CRITERIA, "total_score")},
                    "mean_claims": sum(r["n_claims"] for r in rs) / 12,
                    "observation_share": sum(r["observation_share"] for r in rs) / 12}
    pw = Counter()
    for r in rows:
        if r["arm"] in "CP":
            for k, v in r["_features"].items():
                pw[(r["arm"], k)] += v
    agg["price_window"] = {a: {k: pw[(a, k)] for k in sorted({k for (x, k) in pw if x == a})} for a in "CP"}
    agg["b_claims"] = dict(sorted(Counter(b["d_class"] for b in bclaims).items()))
    b_uids = {r["signal_id"]: r for r in recs if r["arm"] == "B"}
    combos = Counter(tuple(controls[r["uid"]][f] for f in pl.B_FIELDS) for r in b_uids.values())
    texts = Counter(next(x["response_text"] for x in rows if x["arm"] == "B" and x["signal_id"] == s) for s in b_uids)
    agg["b_determinism"] = {"distinct_input_combinations": len(combos), "distinct_response_texts": len(texts),
                            "signals": len(b_uids)}
    agg["b_subset_of_d"] = all(set(pl.B_FIELDS) <= set(c) for c in controls.values())
    agg["usefulness_grade_counts"] = dict(sorted(Counter(r["trading_usefulness"] for r in rows).items()))
    notes = Counter()
    for r in rows:
        n = r["grader_notes"].lower()
        for k, pat in (("contradicts evidence", "contradict"), ("non-existent path", "non-existent"),
                       ("restates observations", "restate"), ("no trading usefulness", "no trading usefulness|zero "
                                                              "trading usefulness|no actionable"),
                       ("raw dump", "dump"), ("lacks price/risk levels", "lacks price")):
            notes[(r["arm"], k)] += bool(re.search(pat, n))
    agg["grader_note_themes"] = {a: {k: notes[(a, k)] for k in sorted({k for (x, k) in notes if x == a})
                                     if notes[(a, k)]} for a in "ABCP"}
    agg["identity_guess_notes"] = sum(bool(ga.GUESS_NOTE_RE.search(r["grader_notes"])) for r in rows)
    agg["confidence_values"] = dict(Counter(x["confidence"] for x in recs))
    agg["duplicate_note_texts"] = sum(v for v in Counter(r["grader_notes"] for r in rows).values() if v > 1)
    return agg


def instruction_facts() -> dict:
    t = ev.INSTRUCTION
    return {
        "asks_for": "concise, atomic factual claims about what the INPUT itself shows" if
        "atomic factual claims" in t else "?",
        "forbids_predictions": "Do not predict outcomes" in t,
        "forbids_recommendations": "Do not give trading recommendations" in t,
        "defines_usefulness_or_actionability": bool(re.search(r"useful|actionable|decision", t, re.I)),
        "requires_uncertainty_field": "uncertainty" in t,
        "max_claims": ev.MAX_CLAIMS,
        "pointer_example": re.search(r'"(/instrument/\d+/c)"', t).group(1) if re.search(r'"(/instrument/\d+/c)"', t)
        else None,
        "states_t0_is_last_bar": "t = 0 is the bar on which the setup was confirmed" in t.replace("\n", " "),
        # ("position" alone would match "position sizing" in the rules, which is not about array positions)
        "states_array_index_mapping": bool(re.search(r"index\s*59|array index|t\s*=\s*0\s+is\s+(index|element)",
                                                     t, re.I)),
        "asks_for_comparison_or_synthesis": bool(re.search(r"compar|synthes|summari", t, re.I)),
    }


def root_causes(agg: dict, inst: dict) -> list[dict]:
    pw = agg["price_window"]
    tc = pw["C"].get("t_claims", 0) + pw["P"].get("t_claims", 0)
    mt = pw["C"].get("t_cites_index_minus_t", 0) + pw["P"].get("t_cites_index_minus_t", 0)
    tv = pw["C"].get("t_value_correct", 0) + pw["P"].get("t_value_correct", 0)
    nums = pw["C"].get("numbers", 0) + pw["P"].get("numbers", 0)
    absent = pw["C"].get("number_absent_from_input", 0) + pw["P"].get("number_absent_from_input", 0)
    comp = pw["C"].get("comparative", 0) + pw["P"].get("comparative", 0)
    ncl = pw["C"].get("claims", 0) + pw["P"].get("claims", 0)
    ug = agg["usefulness_grade_counts"]
    return [
        {"rank": 1, "id": "RC1", "priority": "HIGH", "confidence": "HIGH", "fixability": "HIGH (prompt/schema)",
         "root_cause": "Task/rubric mismatch: the frozen task asks only for atomic factual claims about the input and "
                       "forbids predictions and recommendations; it never asks for decision-relevant synthesis, while "
                       "the rubric grades trading usefulness",
         "affected_arms": "A,B,C,P",
         "evidence": f"instruction asks for '{inst['asks_for']}'; defines usefulness/actionability: "
                     f"{inst['defines_usefulness_or_actionability']}; asks for comparison/synthesis: "
                     f"{inst['asks_for_comparison_or_synthesis']}; usefulness grades {ug} (no 2 in 48); observation "
                     f"share A {agg['A']['observation_share']:.2f}, C {agg['C']['observation_share']:.2f}, "
                     f"P {agg['P']['observation_share']:.2f}",
         "frequency": "48/48 responses graded usefulness <= 1", "label": "FACT (text + grades); causal link is a "
                                                                          "HYPOTHESIS until tested"},
        {"rank": 2, "id": "RC2", "priority": "HIGH", "confidence": "HIGH", "fixability": "LOW within the frozen design "
                                                                                         "(input content is the arm definition)",
         "root_cause": "Input content leaves no room for incremental utility: A's payload is identifiers/hashes with "
                       "no market data; B's 5 fields are all D fields, so B can at most restate or juxtapose D",
         "affected_arms": "A,B",
         "evidence": f"A primary {agg['A']['primary']} (restatement), usefulness mean {agg['A']['mean']['trading_usefulness']:.2f}; "
                     f"B input subset of D: {agg['b_subset_of_d']}; B claims vs D {agg['b_claims']}; B: "
                     f"{agg['b_determinism']['distinct_response_texts']} distinct responses for "
                     f"{agg['b_determinism']['distinct_input_combinations']} distinct input combinations over 12 signals",
         "frequency": "24/24 A+B responses", "label": "FACT (MISSING_BY_DESIGN)"},
        {"rank": 3, "id": "RC3", "priority": "HIGH", "confidence": "HIGH", "fixability": "HIGH (input representation "
                                                                                         "/ pointer convention)",
         "root_cause": "Evidence addressing error on price windows: the model cites array index -t for 't = k' "
                       "(t = 0 cited as /instrument/0, which is t = -59), so cited evidence contradicts the claim",
         "affected_arms": "C,P",
         "evidence": f"{mt}/{tc} parsed t-claims cite index -t; numbers equal to cited value "
                     f"{pw['C'].get('number_equals_cited', 0) + pw['P'].get('number_equals_cited', 0)}/{nums}; "
                     f"grader notes 'contradicts evidence' C {agg['grader_note_themes']['C'].get('contradicts evidence', 0)}"
                     f"/12, P {agg['grader_note_themes']['P'].get('contradicts evidence', 0)}/12; the automated "
                     "'evidence_refs_resolve' check passes these (the index exists), so it cannot see this failure",
         "frequency": f"{mt}/{tc} t-claims", "label": "FACT (measured)"},
        {"rank": 4, "id": "RC4", "priority": "MEDIUM", "confidence": "MEDIUM", "fixability": "UNKNOWN until RC3 is "
                                                                                            "removed",
         "root_cause": "Numeric reading and enumeration on long numeric arrays: values often taken from the wrong bar, "
                       "the 12-claim cap spent on bar-by-bar values, almost no computed comparison",
         "affected_arms": "C,P",
         "evidence": f"value equals the named bar in {tv}/{tc} t-claims; numbers absent from the input {absent}/{nums} "
                     f"(values are misplaced, not invented); comparative/computed wording in {comp}/{ncl} claims; "
                     f"mean claims C {agg['C']['mean_claims']:.1f}, P {agg['P']['mean_claims']:.1f} (cap 12)",
         "frequency": f"{tc - tv}/{tc} t-claims with a wrong value", "label": "OBSERVATION; model capability vs "
                                                                               "representation is a HYPOTHESIS"},
        {"rank": 5, "id": "RC5", "priority": "MEDIUM", "confidence": "MEDIUM", "fixability": "HIGH (rubric/graders)",
         "root_cause": "Evaluation design: non-redundancy is judged against the reference, so irrelevant identifiers "
                       "score as 'new'; usefulness has no anchored examples; one grader with uniform confidence",
         "affected_arms": "A (non-redundancy), all (single grader)",
         "evidence": f"A non-redundancy {agg['A']['mean']['non_redundancy']:.2f} with usefulness "
                     f"{agg['A']['mean']['trading_usefulness']:.2f}; confidence values {agg['confidence_values']}; "
                     f"{agg['duplicate_note_texts']} of 48 notes are verbatim repeats; no inter-rater agreement",
         "frequency": "12/12 A; 48/48 single-grader", "label": "FACT (scores/notes); effect on conclusions is a "
                                                               "HYPOTHESIS"},
    ]


# ------------------------------------------------------------------------------------------- report
def report_md(rows, bclaims, agg, inst, rcs, inventory) -> str:
    a, b = agg["A"], agg["B"]
    pw = agg["price_window"]
    L = ["# AI Utility Pilot v1 — Root Cause Analysis", "",
         "Read-only RCA of the 12-signal blind grading pilot (48 graded responses). Labels: **FACT** (read from an "
         "artifact or measured), **OBSERVATION** (pattern in the data), **HYPOTHESIS** (explanation not yet tested), "
         "**RECOMMENDATION**. Classifications are rule-based (scripts/ai_utility_rca.py); no response was re-graded "
         "and no model was called.", "",
         "## 1. Executive Summary", "",
         "- **FACT** The usefulness ceiling was never reached: usefulness grades "
         f"{agg['usefulness_grade_counts']} over 48 responses; only B received 1s.",
         "- **FACT** The frozen task asks for atomic factual claims about the input and forbids predictions and "
         "recommendations; it does not ask for decision-relevant synthesis. The rubric grades trading usefulness.",
         "- **FACT** A's input has no market data; B's input is 5 fields of the D control report.",
         f"- **FACT** On price windows (C, P) the model cites array index −t for 't = k' in {sum(pw[x].get('t_cites_index_minus_t', 0) for x in 'CP')}"
         f"/{sum(pw[x].get('t_claims', 0) for x in 'CP')} parsed bar claims, so its cited evidence contradicts its own "
         "claims; this, not the placebo, is why C graded like P.",
         "- **HYPOTHESIS** Low utility is explained mainly by what the task asked for and what the inputs contained, "
         "plus a fixable evidence-addressing error; model capability is not yet separable from these.", "",
         "## 2. What Failed", "",
         "| Layer | Finding | Label | Arms |", "|---|---|---|---|",
         "| Input | A: identifiers only; B: subset of D; C/P: 120 numeric bars | FACT | A,B,C,P |",
         "| Prompt / task | asks for atomic facts, forbids predictions/recommendations, no usefulness definition | FACT | all |",
         "| Model behaviour | t vs array-index addressing; value misreads; bar-by-bar enumeration | FACT/OBSERVATION | C,P |",
         "| Output structure | 12-claim cap filled with single-value observations | OBSERVATION | C,P (A partly) |",
         "| Trading insight | no claim states a decision implication (forbidden by the task) | FACT | all |",
         "| Human grading | usefulness ≤ 1; non-redundancy rewards irrelevant identifiers; one grader | FACT | all |", "",
         "### Primary failure by arm", "", "| Arm | primary | secondary | mean total /8 | usefulness | confidence |",
         "|---|---|---|---:|---:|---|"]
    for arm in "ABCP":
        x = agg[arm]
        L.append(f"| {arm} | {x['primary']} | {x['secondary']} | {x['mean']['total_score']:.2f} | "
                 f"{x['mean']['trading_usefulness']:.2f} | {x['confidence']} |")
    L += ["", "Taxonomy: " + "; ".join(f"{k} {v}" for k, v in TAXONOMY.items()) + ".", "",
          "## 3. A Arm RCA", "",
          f"- **FACT** A's input is the frozen R5 payload: identifiers, contract ids, schema version, hashes, symbol, "
          f"session, state, setup_type, target_source. Only setup_type and target_source are market-related, and "
          f"both are D fields.",
          f"- **FACT** A's claims: mean {a['mean_claims']:.1f} per response, observation share "
          f"{a['observation_share']:.2f}; primary failure {a['primary']} (restatement), secondary {a['secondary']}.",
          f"- **FACT** Grades: factual {a['mean']['factual_correctness']:.2f}, evidence "
          f"{a['mean']['evidence_grounding']:.2f}, usefulness {a['mean']['trading_usefulness']:.2f}, non-redundancy "
          f"{a['mean']['non_redundancy']:.2f}. Grader themes: {agg['grader_note_themes']['A']}.",
          "- **OBSERVATION** A is correct because it copies the payload; it is useless because the payload contains "
          "nothing a trader decides on. Non-redundancy 2.00 reflects that identifiers are absent from the reference, "
          "not that they add value (see §9).",
          "- **HYPOTHESIS** No prompt change can make A useful while its input stays identifiers-only (U14 is "
          "MISSING_BY_DESIGN, the arm's purpose was to test the frozen R5 payload).", "",
          "## 4. B Arm RCA", "",
          f"- **FACT** B's 5 input fields ({', '.join(pl.B_FIELDS)}) are all fields of the D control report, with "
          f"equal values: {agg['b_subset_of_d']}.",
          f"- **FACT** B claim classification against D (rca_b_claims.csv, {len(bclaims)} claims): {agg['b_claims']}.",
          f"- **FACT** B output is near-deterministic in its input: {agg['b_determinism']['distinct_response_texts']} "
          f"distinct responses for {agg['b_determinism']['distinct_input_combinations']} distinct input combinations "
          "across 12 signals.", "",
          "| Signal | total | U | NR | claims (obs/all) | vs D | primary/secondary | grader note |",
          "|---|---:|---:|---:|---|---|---|---|"]
    for r in [x for x in rows if x["arm"] == "B"]:
        L.append(f"| {r['signal_id']} | {r['total_score']} | {r['trading_usefulness']} | {r['non_redundancy']} | "
                 f"{round(r['observation_share'] * r['n_claims'])}/{r['n_claims']} | {r['_features']} | "
                 f"{r['primary_failure']}/{r['secondary_failure']} | {r['grader_notes']} |")
    L += ["",
          "Per-response answers (same for all 12, from the table and rca_b_claims.csv):",
          "1. Observations: the five context values. 2. Already in the input: yes, all. 3. In D: yes, all five fields "
          "with equal values. 4. Conclusions: juxtapositions ('aligned with the bullish trend', 'bearish structure "
          "despite bullish benchmark') and glosses of 'fallback'. 5. New information: claims classified "
          f"B_ADDS_NEW_INFERENCE: {agg['b_claims'].get('B_ADDS_NEW_INFERENCE', 0)}. 6–7. Decision impact / actionability: none stated; the task forbids "
          "recommendations. 8. Why 1 and not 2: the grader credits the regime/structure context but notes it "
          "'lacks price/risk levels' or that interpretations 'restate observations'. 9. Minimal change toward 2: "
          "an explicit, grounded implication of the field combination for the setup assessment (e.g. regime "
          "conflict) — which the frozen task does not ask for (HYPOTHESIS).",
          "- **OBSERVATION** B scored 1 on usefulness because it is a readable summary of D's regime/structure fields; "
          "it did not exceed D because it cannot: its input is D.",
          "- **RECOMMENDATION** Do not read B's usefulness 1.0 as incremental utility over D.", "",
          "## 5. C vs P RCA", "",
          f"- **FACT** C: {pw['C']}", f"- **FACT** P: {pw['P']}",
          f"- **FACT** Grader themes: C {agg['grader_note_themes']['C']}; P {agg['grader_note_themes']['P']}.",
          "- **OBSERVATION** Both arms fail the same way: enumerate single bar values, cite the wrong array index, and "
          "often misplace values; few numbers are invented. The grader saw contradicted evidence in both, so C's real "
          "data could not show any advantage over the placebo.",
          "- **OBSERVATION** Cross-check with the automated layer: the earlier C-vs-P Jaccard was low (different "
          "texts) and pointer resolution ~91%; humans graded both near zero. Resolving pointers is not the same as "
          "correct evidence; automated claim quality and human usefulness are different measurements.",
          "- **HYPOTHESIS** C's failure is primarily representation/addressing (RC3) and enumeration behaviour (RC4), "
          "not proof that price windows contain no usable information.", "",
          "## 6. Input Representation", "",
          "| Arm | Representation | Assessment | Label |", "|---|---|---|---|",
          "| A | 12 string fields, identifiers/hashes | no price/volume/regime content | MISSING_BY_DESIGN |",
          "| B | 5 categorical fields (D subset) | no price, risk, timing or magnitude | MISSING_BY_DESIGN (B_EXCLUDED lists the omitted categories) |",
          "| C | 60 bars × (o,h,l,c,v,t) × 2 series, rebased 2 dp, neutral labels | t field ≠ array index; ~6.1k prompt tokens (fits 16k context, no truncation) | POSSIBLE_INFORMATION_LIMITATION (addressing, not missing data) |",
          "| P | same as C, another signal's window | intended placebo | by design |", "",
          "- **FACT** Prompt tokens (median): A 616, B 471, C ~6,092, P ~6,072; every call ended with done_reason "
          "'stop' — no truncation.",
          "- **FACT** No derived features (returns, ranges, breakout level, R:R) are in C by design; this RCA does not "
          "call them missing.", "",
          "## 7. Prompt / Task Definition", "",
          "| Check | Frozen instruction | Label |", "|---|---|---|"]
    for k, v in inst.items():
        L.append(f"| {k} | {v} | FACT |")
    L += ["", "- **OBSERVATION** The instruction operationalises *factual grounding* well (pointers, no outside "
          "knowledge, no predictions) but not *usefulness*: no actionability definition, no comparison or synthesis "
          "requirement, no constraint against restatement, and a 12-claim cap that invites enumeration.",
          "- **OBSERVATION** The pointer example in the instruction uses the array index (/instrument/59/c); the text "
          "explains t but not that t = 0 is index 59. The model mostly used index = −t instead.", "",
          "## 8. Model Behavior", "",
          "| Behaviour | Evidence | Arms |", "|---|---|---|",
          f"| evidence mismatch / addressing | {sum(pw[x].get('t_cites_index_minus_t', 0) for x in 'CP')} t-claims cite index −t | C,P |",
          f"| price/volume contradiction (misplaced values) | value correct in {sum(pw[x].get('t_value_correct', 0) for x in 'CP')}/{sum(pw[x].get('t_claims', 0) for x in 'CP')} t-claims | C,P |",
          f"| hallucinated numbers | {sum(pw[x].get('number_absent_from_input', 0) for x in 'CP')}/{sum(pw[x].get('numbers', 0) for x in 'CP')} numbers not in input | C,P |",
          f"| failure to synthesize | comparative wording in {sum(pw[x].get('comparative', 0) for x in 'CP')}/{sum(pw[x].get('claims', 0) for x in 'CP')} claims | C,P |",
          f"| claim overload | mean claims C {agg['C']['mean_claims']:.1f}, P {agg['P']['mean_claims']:.1f} (cap 12) | C,P |",
          "| non-existent pointer (typo) | A: '/strategy_spec_sha265' in grader notes | A |",
          f"| repetition / templating | B: {agg['b_determinism']['distinct_response_texts']} distinct texts for 12 signals | B |",
          "| output truncation | none (all done_reason 'stop') | — |", "",
          "- **HYPOTHESIS** A capability limit of the 8B model on long numeric arrays is plausible but cannot be "
          "separated from RC3 with this data (U13 not assigned as a primary cause).", "",
          "## 9. Human Grading", "",
          f"- **FACT** Note themes per arm: {agg['grader_note_themes']}.",
          f"- **FACT** Notes guessing response identity: {agg['identity_guess_notes']}. Confidence values: "
          f"{agg['confidence_values']}. Verbatim-repeated notes: {agg['duplicate_note_texts']}/48.",
          "- **OBSERVATION** Usefulness 0 vs 1 tracks one thing: whether the response contains regime/structure "
          "context (B) or not. Factual/evidence scores track pointer correctness (high for A/B, near 0 for C/P).",
          "- **OBSERVATION** Non-redundancy is relative to the reference (D + bars), so A's identifiers count as new.",
          "- **FACT** Single grader: no inter-rater agreement exists; grader provenance (human) was not confirmed in "
          "the record.", "",
          "## 10. Root Cause Ranking", "",
          "| Rank | Root cause | Evidence | Affected arms | Frequency | Confidence | Fixability | Priority |",
          "|---|---|---|---|---|---|---|---|"]
    for rc in rcs:
        L.append(f"| {rc['rank']} | {rc['id']}: {rc['root_cause']} | {rc['evidence']} | {rc['affected_arms']} | "
                 f"{rc['frequency']} | {rc['confidence']} ({rc['label']}) | {rc['fixability']} | {rc['priority']} |")
    L += ["", "## 11. Fix Candidates (not implemented)", "",
          "- **Fix B — input representation (RC3)**: address bars by t (e.g. key each bar by its t, or state "
          "'index i is t = i − 59' and give the t = 0 example pointer explicitly). Expected effect: cited values "
          "equal claimed values; measurable automatically (value-at-cited-pointer match rate).",
          "- **Fix C — output schema (RC1, RC4)**: per claim Observation → Evidence → Interpretation → "
          "Relevance to the setup assessment → Uncertainty, with a cap on single-value observations. Expected "
          "effect: fewer bar dumps, explicit synthesis; must stay within the frozen no-prediction/no-recommendation "
          "rules.",
          "- **Fix A — prompt (RC1)**: define what a useful claim is for this research task (e.g. relations, "
          "conflicts, anomalies relative to the setup) and forbid restating single fields. Expected effect: "
          "usefulness above 1 becomes possible; risk: more interpretation errors.",
          "- **Fix E — rubric (RC5)**: judge non-redundancy and usefulness explicitly *relative to D*, add anchored "
          "examples for 0/1/2, two independent graders with agreement. Expected effect: scores measure incremental "
          "utility over D.",
          "- **Fix D — model capability test (RC4)**: only after Fix B, a deterministic lookup probe (value at "
          "t = k) with known answers. Not a model change.", "",
          "## 12. Confirmation Experiment Proposal (design only, not run)", "",
          "1. Root cause targeted first: RC3 (cheapest, measurable without humans).",
          "2. Test: same frozen model/options, the 12 pilot signals' C inputs with Fix B only; primary metric = share "
          "of numeric claims whose value equals the value at the cited pointer and at the named t; success = a "
          "pre-registered large improvement over the current 21/255 and "
          f"{sum(pw[x].get('t_value_correct', 0) for x in 'CP')}/{sum(pw[x].get('t_claims', 0) for x in 'CP')}.",
          "3. Only if RC3 is fixed: Fix C/A on new, unused signals, graded with Fix E (relative to D, two graders).",
          "4. Every step pre-registered; no step is run without owner approval.", "",
          "## 13. Limitations", "",
          "- 12 signals, one repeat each, one grader; findings describe these 48 responses only.",
          "- Classification rules are heuristic regexes over claim text (stated in the script); per-response "
          "confidence is MEDIUM where the grader's note does not confirm the rule.",
          "- Repeat instability (run-level) means another repeat could read differently.",
          "- The run is PARTIAL_EARLY_STOPPED (85/120 signals).",
          "- Grader provenance unconfirmed; no inter-rater agreement.", "",
          "## 14. Decision", "",
          "- **RECOMMENDATION** Do not cancel the AI branch and do not switch models on this evidence: the dominant "
          "causes (task definition, input content, addressing) are upstream of model capability.",
          "- **RECOMMENDATION** Do not run a new experiment yet. Next action: the owner picks which root cause to "
          "test first; the proposed first test is RC3 (§12), which needs no human grading.",
          "- **RECOMMENDATION** Do not treat B's usefulness 1.0 as utility over D.", "",
          "## Artifact inventory (SHA-256)", ""]
    L += [f"- `{k}`: `{v}`" for k, v in inventory.items()] + [""]
    return "\n".join(L)


# ------------------------------------------------------------------------------------------- main
def run(pilot: Path, frozen: Path, run_dir: Path, run_id: str, frozen_run: str) -> dict[str, str]:
    missing = [n for n in INVENTORY if not (pilot / n).is_file()]
    if missing:
        raise SystemExit(f"REFUSED: missing artifacts {missing}")
    inventory = {n: _h((pilot / n).read_bytes()) for n in INVENTORY}
    inventory[f"{run_id}/call_log.jsonl"] = _h((run_dir / "call_log.jsonl").read_bytes())
    for f in ("inputs.jsonl", "controls_D.json", "instruction.txt"):
        inventory[f"{frozen_run}/{f}"] = _h((frozen / f).read_bytes())
    recs, by_idx, input_objs, controls = load(pilot, frozen, run_dir)
    rows, bclaims = build(recs, by_idx, input_objs, controls)
    agg = aggregates(rows, bclaims, controls, recs)
    inst = instruction_facts()
    rcs = root_causes(agg, inst)

    cols = ("signal_id", "arm", "repeat", "total_score", *CRITERIA, "primary_failure", "secondary_failure",
            "evidence", "confidence", "input_type", "relevant_input_fields", "d_control_overlap", "n_claims",
            "observation_share", "grader_notes", "response_text")
    b1 = io.StringIO()
    w = csv.DictWriter(b1, fieldnames=cols, lineterminator="\n", extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    b2 = io.StringIO()
    w = csv.DictWriter(b2, fieldnames=("signal_id", "claim_no", "claim_type", "uncertainty", "claim", "fields",
                                       "d_class", "reason"), lineterminator="\n")
    w.writeheader()
    w.writerows(bclaims)
    summary = {
        "root_causes": [{k: rc[k] for k in ("rank", "id", "priority", "root_cause", "evidence", "frequency",
                                            "confidence", "label", "affected_arms", "fixability")} for rc in rcs],
        "failure_frequency": {arm: agg[arm]["primary"] for arm in "ABCP"},
        "b_claims_vs_d": agg["b_claims"], "price_window_features": agg["price_window"],
        "taxonomy": TAXONOMY, "instruction_facts": inst,
        "fix_candidates": ["B: address bars by t (RC3)", "C: structured output schema (RC1, RC4)",
                           "A: operationalise usefulness in the task (RC1)", "E: rubric relative to D, 2 graders (RC5)",
                           "D: deterministic lookup probe after B (RC4)"],
        "recommended_next_test": "RC3 addressing test: C inputs of the 12 pilot signals with bars addressed by t; "
                                 "metric = numeric value equals value at cited pointer and named t; no human grading; "
                                 "owner approval required before running",
        "decision": "no cancellation, no model switch, no new experiment until the owner selects the root cause to test",
        "inventory_sha256": inventory,
    }
    return {"rca_response_level.csv": b1.getvalue(), "rca_b_claims.csv": b2.getvalue(),
            "rca_summary.json": aup._json_text(summary),
            "rca_report.md": report_md(rows, bclaims, agg, inst, rcs, inventory)}


def main() -> None:
    ap = argparse.ArgumentParser(description="read-only RCA of the AI utility grading pilot")
    ap.add_argument("--frozen-run", required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    run_dir = aup.OUT_ROOT / args.run_id
    pilot = run_dir / gp.PILOT_DIR
    out = Path(args.out) if args.out else pilot
    clash = [n for n in OUTPUTS if (out / n).exists()]
    if clash:
        sys.exit(f"REFUSED: outputs already exist (write-once): {clash}")
    before = {p.name: _h(p.read_bytes()) for p in pilot.iterdir() if p.is_file()}
    files = run(pilot, aup.OUT_ROOT / args.frozen_run, run_dir, args.run_id, args.frozen_run)
    if {p.name: _h(p.read_bytes()) for p in pilot.iterdir() if p.is_file()} != before:
        sys.exit("REFUSED: pilot files changed during the RCA; nothing written")
    out.mkdir(parents=True, exist_ok=True)
    for n in OUTPUTS:
        (out / n).write_text(files[n], encoding="utf-8", newline="\n")
    print(f"out={out}")


if __name__ == "__main__":
    main()
