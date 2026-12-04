"""scripts/ai_utility_grading_audit.py: read-only integrity audit of the blind grading pilot
(`<run_dir>/blind_grading_pilot/`, made by scripts/ai_utility_grading_pilot.py).

It answers one question: are the grading artifacts intact, is the blind design unbroken, and is there enough
integrity evidence to unblind? It computes no arm-level result and the report never states which response belongs to
which arm (the unblinding key is used only to verify mappings).

Everything is recomputed from the persisted sources: the call log (strictly validated against the canonical call
sequence built from the frozen inputs.jsonl), the frozen run files and the pilot code's own deterministic rules. The
pilot is regenerated in memory (scripts/ai_utility_grading_pilot.build_pilot) and compared byte for byte with the
files on disk; the grader's score columns are the only fields allowed to differ in grading_template.csv.

No network, no model, no write except the report (write-once; same inputs -> identical report bytes).

Usage:
    python scripts/ai_utility_grading_audit.py --frozen-run ai-utility-pilot-v1_20261129T000000Z \
        --run-id ai-utility-pilot-v1_full_20261130T053448Z [--out PATH]
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import backtest.ai_utility_eval as ev  # noqa: E402
import backtest.ai_utility_pilot as pl  # noqa: E402

_spec = importlib.util.spec_from_file_location("augp_a", ROOT / "scripts" / "ai_utility_grading_pilot.py")
gp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gp)
aupf, aup = gp.aupf, gp.aup

REPORT_NAME = "integrity_audit_report.md"
COMPLETED_NAME = "grading_completed.csv"
GRADER_COLUMNS = ("signal_id", "response_id", "factual_correctness", "evidence_grounding", "trading_usefulness",
                  "non_redundancy", "confidence", "grader_notes")
# files that later stages legitimately add next to the pilot (reports, the completed grading, the unblinded analysis)
ALLOWED_EXTRA_RE = re.compile(r"^(integrity_audit_report[\w.-]*\.md|grading_completed\.csv|unblinded_mapping\.json|"
                              r"arm_level_analysis\.(csv|md)|final_pilot_report\.md|rca_[\w.-]+\.(csv|md|json)|"
                              r"rc3_confirmation_design)$")   # RC3 design-only dir (scripts/ai_utility_rc3.py)
SCORE_VALUES = {"0", "1", "2"}
CONFIDENCE_VALUES = {"", "low", "medium", "high"}
GRADER_FILES = ("grading_instructions.md", "grading_packet.md", "grading_template.csv")
PARTIAL_UID = "P2|CSCO|2023-07-28"
INVALID_CALL = 1017
INVALID_UID = "P2|CRM|2024-11-19"
EXPLICIT_LEAK_RE = re.compile(r"\b(arms?|placebo|qwen\w*|ollama|llama|gpt|claude|model[ _]?(id|digest|name)|"
                              r"temperature|num_ctx|seed\s*[:=])\b", re.I)
GUESS_NOTE_RE = re.compile(r"\b(arms?|placebo|model|AI|generated|machine|LLM|from input|input type|"
                           r"[ABCP] ?(arm|response)|response [ABCP])\b", re.I)


def _h(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


class Audit:
    def __init__(self):
        self.checks: list[dict] = []
        self.findings: list[dict] = []

    def check(self, section: str, name: str, expected, actual, ok: bool, *, severity_if_fail: str = "HIGH",
              evidence: str = "", warn: bool = False) -> bool:
        status = "PASS" if ok else ("WARN" if warn else "FAIL")
        self.checks.append({"section": section, "check": name, "expected": str(expected), "actual": str(actual),
                            "status": status, "severity": "NONE" if ok else severity_if_fail, "evidence": evidence})
        return ok

    def find(self, severity, category, evidence, impact, action):
        self.findings.append({"id": f"F{len(self.findings) + 1:02d}", "severity": severity, "category": category,
                              "evidence": evidence, "impact": impact, "action": action})

    def section_ok(self, section: str) -> bool:
        return all(c["status"] != "FAIL" for c in self.checks if c["section"] == section)


# ------------------------------------------------------------------------------------------- sources
def load_sources(frozen: Path, run_dir: Path):
    inputs, input_objs, controls, manifest = gp.load_frozen(frozen)
    arm_inputs = [pl.ArmInput(d["uid"], d["arm"], json.loads(d["input"]), d["input"], d["input_sha256"])
                  for d in inputs]
    seq = aupf.build_sequence(arm_inputs, aup.N_REPEATS)
    rows, _ = aupf.read_call_log(run_dir / "call_log.jsonl")
    aupf.validate_persisted_calls(rows, seq)          # strict: contiguous, canonical, digest, raw hash, re-validation
    return rows, seq, input_objs, controls, manifest


def parse_csv(data: bytes) -> tuple[list[str] | None, list[dict], list[str]]:
    """(header, rows, problems). Strict UTF-8, csv module parsing; extra fields are reported, never dropped."""
    problems = []
    try:
        text = data.decode("utf-8", errors="strict")
    except UnicodeDecodeError as e:
        return None, [], [f"not valid UTF-8: {e}"]
    if text.startswith("﻿"):
        problems.append("byte-order mark present")
        text = text[1:]
    try:
        rd = csv.reader(io.StringIO(text, newline=""), strict=True)
        table = list(rd)
    except csv.Error as e:
        return None, [], [f"CSV parse error: {e}"]
    if not table:
        return None, [], ["empty file"]
    header, out = table[0], []
    for i, rec in enumerate(table[1:], 2):
        if len(rec) != len(header):
            problems.append(f"line-record {i}: {len(rec)} fields, header has {len(header)}")
        out.append(dict(zip(header, rec)) | {"__n_fields": len(rec), "__record": i})
    return header, out, problems


def packet_responses(packet: str) -> dict[tuple[str, str], str]:
    pat = re.compile(r"^### (S\d\d) Response (R\d)\n\n(.*?)\n\n(?=### |## Signal |\Z)", re.S | re.M)
    return {(m.group(1), m.group(2)): m.group(3) for m in pat.finditer(packet)}


# ------------------------------------------------------------------------------------------- audit
def audit(pilot_dir: Path, frozen: Path, run_dir: Path, *, run_id: str, frozen_run: str,
          completed: Path | None = None) -> dict:
    """completed=None audits grading recorded in grading_template.csv itself; with completed (a separate file such as
    grading_completed.csv) the template must be byte-identical to its generated form and the scores are read from
    the completed file, joined on signal_id + response_id."""
    a = Audit()
    rows, seq, input_objs, controls, manifest = load_sources(frozen, run_dir)
    files = {n: (pilot_dir / n).read_bytes() if (pilot_dir / n).is_file() else None for n in gp.FILES}
    present = sorted(p.name for p in pilot_dir.iterdir())
    S = "files"
    a.check(S, "expected pilot files present", sorted(gp.FILES), sorted(n for n, b in files.items() if b is not None),
            all(b is not None for b in files.values()), severity_if_fail="CRITICAL")
    extra = sorted(n for n in set(present) - set(gp.FILES) if not ALLOWED_EXTRA_RE.match(n))
    a.check(S, "no unexpected files in the pilot directory", "[]", extra, not extra, severity_if_fail="MEDIUM")
    if completed is not None:
        a.check(S, "completed grading file present", str(completed.name), "present" if completed.is_file() else
                "missing", completed.is_file(), severity_if_fail="CRITICAL")
    if any(b is None for b in files.values()) or (completed is not None and not completed.is_file()):
        return finish(a, None)
    completed_bytes = completed.read_bytes() if completed is not None else None

    sel = json.loads(files["selection.json"])
    key = json.loads(files["unblinding_key.json"])["entries"]
    by_idx = {r["call_index"]: r for r in rows}

    # ---------------------------------------------------------------- 1/6 grading CSV
    S = "csv"
    header, trows, problems = parse_csv(files["grading_template.csv"])
    a.check(S, "UTF-8 / CSV parse / escaping", "no problems", problems or "none", not problems,
            severity_if_fail="CRITICAL")
    a.check(S, "header equals the frozen schema", list(gp.TEMPLATE_COLUMNS), header,
            header == list(gp.TEMPLATE_COLUMNS), severity_if_fail="CRITICAL")
    a.check(S, "data rows", 48, len(trows), len(trows) == 48, severity_if_fail="CRITICAL")
    grows = trows
    if completed_bytes is not None:
        g_header, grows, g_problems = parse_csv(completed_bytes)
        a.check(S, "completed file: UTF-8 / CSV parse / escaping", "no problems", g_problems or "none",
                not g_problems, severity_if_fail="CRITICAL")
        a.check(S, "completed file: header is the grader schema", list(GRADER_COLUMNS), g_header,
                g_header in (list(GRADER_COLUMNS), list(gp.TEMPLATE_COLUMNS)), severity_if_fail="CRITICAL")
        a.check(S, "completed file: data rows", 48, len(grows), len(grows) == 48, severity_if_fail="CRITICAL")
        if g_header == list(gp.TEMPLATE_COLUMNS):
            t_text = {(r["signal_id"], r["response_id"]): r["response_text"] for r in trows}
            same = all(t_text.get((r.get("signal_id"), r.get("response_id"))) == r.get("response_text")
                       for r in grows)
            a.check(S, "completed file: response_text equals the template", "equal", "equal" if same else "differs",
                    same, severity_if_fail="CRITICAL")
        t_ids = [(r.get("signal_id"), r.get("response_id")) for r in trows]
        g_ids = [(r.get("signal_id"), r.get("response_id")) for r in grows]
        a.check(S, "completed file ids equal template ids (same order)", "equal", "equal" if g_ids == t_ids else
                "differs", g_ids == t_ids, severity_if_fail="CRITICAL")
    ids = [(r.get("signal_id"), r.get("response_id")) for r in grows]
    dups = sorted({i for i in ids if ids.count(i) > 1})
    a.check(S, "duplicate signal_id+response_id", 0, len(dups), not dups, severity_if_fail="CRITICAL",
            evidence=str(dups[:5]))
    exp_ids = {(f"S{i:02d}", f"R{j}") for i in range(1, 13) for j in range(1, 5)}
    a.check(S, "missing signal/response ids", 0, len(exp_ids - set(ids)), not exp_ids - set(ids),
            severity_if_fail="CRITICAL", evidence=str(sorted(exp_ids - set(ids))[:5]))
    a.check(S, "unexpected signal/response ids", 0, len(set(ids) - exp_ids), not set(ids) - exp_ids,
            severity_if_fail="CRITICAL", evidence=str(sorted(set(ids) - exp_ids)[:5]))
    a.check(S, "rows in canonical order (S01R1..S12R4)", "sorted", "sorted" if ids == sorted(exp_ids) else "not sorted",
            ids == sorted(exp_ids), severity_if_fail="LOW", warn=True)
    a.check(S, "response_text non-empty", 48, sum(bool(r.get("response_text", "").strip()) for r in trows),
            all(r.get("response_text", "").strip() for r in trows), severity_if_fail="CRITICAL")
    bad_scores = [(r["signal_id"], r["response_id"], c, r.get(c)) for r in grows for c in gp.CRITERIA
                  if r.get(c, "") not in SCORE_VALUES | {""}]
    a.check(S, "score values within 0-2 (when filled)", 0, len(bad_scores), not bad_scores, severity_if_fail="HIGH",
            evidence=str(bad_scores[:5]))
    bad_conf = [(r["signal_id"], r["response_id"], r.get("confidence")) for r in grows
                if r.get("confidence", "").strip().lower() not in CONFIDENCE_VALUES]
    a.check(S, "confidence in {blank, low, medium, high}", 0, len(bad_conf), not bad_conf, severity_if_fail="MEDIUM",
            evidence=str(bad_conf[:5]))
    filled = [r for r in grows if all(r.get(c, "") in SCORE_VALUES for c in gp.CRITERIA)]
    partial = [r for r in grows if any(r.get(c, "") for c in gp.CRITERIA) and r not in filled]
    graded_rows = len(filled)
    a.check("grading", "rows with all four scores filled and valid", 48, graded_rows, graded_rows == 48,
            severity_if_fail="HIGH")
    a.check("grading", "partially scored rows", 0, len(partial), not partial, severity_if_fail="HIGH",
            evidence=str([(r["signal_id"], r["response_id"]) for r in partial][:5]))
    guess = [(r["signal_id"], r["response_id"]) for r in grows if GUESS_NOTE_RE.search(r.get("grader_notes", ""))]
    a.check("grading", "grader notes guessing response identity", 0, len(guess), not guess, severity_if_fail="MEDIUM",
            evidence=str(guess[:5]))

    # ---------------------------------------------------------------- 2 selection
    S = "selection"
    eligible, excluded = gp.eligible_uids(rows, seq)
    complete = set(gp.pa.block_coverage(rows, seq)["complete_uids"])
    period = {s["uid"]: s["period"] for s in manifest}
    chosen, alloc = gp.select_signals(eligible, period)
    a.check(S, "complete uid blocks (population)", 85, len(complete), len(complete) == 85, severity_if_fail="CRITICAL")
    a.check(S, "eligible (complete and all 12 calls valid)", 84, sel.get("eligible"),
            sel.get("eligible") == len(eligible) == 84, severity_if_fail="HIGH")
    a.check(S, "selected signals", 12, sel.get("n_selected"),
            sel.get("n_selected") == 12 == len(sel.get("selected_uids", [])), severity_if_fail="CRITICAL")
    a.check(S, "seeded selection recomputed equals selection.json", "equal",
            "equal" if sorted(chosen) == sel.get("selected_uids") else "differs",
            sorted(chosen) == sel.get("selected_uids"), severity_if_fail="CRITICAL")
    a.check(S, "allocation recomputed equals selection.json", alloc, sel.get("allocation"),
            alloc == sel.get("allocation"), severity_if_fail="HIGH")
    a.check(S, "seeds and rules equal the code constants", "equal", "equal" if (
        sel.get("selection_seed") == gp.SELECTION_SEED and gp.REPEAT_SEED in sel.get("repeat_rule", "")
        and gp.ORDER_SEED in sel.get("order_rule", "")) else "differs",
        sel.get("selection_seed") == gp.SELECTION_SEED and gp.REPEAT_SEED in sel.get("repeat_rule", "")
        and gp.ORDER_SEED in sel.get("order_rule", ""), severity_if_fail="HIGH")
    a.check(S, "excluded set recomputed equals selection.json", "equal",
            "equal" if excluded == sel.get("excluded") else "differs", excluded == sel.get("excluded"),
            severity_if_fail="HIGH")
    a.check(S, "selected subset of the 85 complete blocks", 12, len(set(sel["selected_uids"]) & complete),
            set(sel["selected_uids"]) <= complete, severity_if_fail="CRITICAL")
    a.check(S, "partial CSCO block excluded", "excluded", "selected" if PARTIAL_UID in sel["selected_uids"] else
            "excluded", PARTIAL_UID not in sel["selected_uids"] and PARTIAL_UID in excluded, severity_if_fail="CRITICAL")
    a.check(S, "CRM block with invalid call 1017 excluded", "excluded", "selected" if INVALID_UID in
            sel["selected_uids"] else "excluded", INVALID_UID not in sel["selected_uids"]
            and f"{INVALID_CALL}/P1/RUNNER_ERROR" in excluded.get(INVALID_UID, ""), severity_if_fail="CRITICAL")
    key_uids = sorted({k["uid"] for k in key})
    a.check(S, "key uids equal selected uids", 12, len(key_uids), key_uids == sel["selected_uids"],
            severity_if_fail="CRITICAL")
    sid_order = [k["uid"] for k in key if k["response_id"] == "R1"]
    a.check(S, "S01..S12 follow the seeded rank order", "rank order", "rank order" if sid_order == chosen else
            "differs", sid_order == chosen and [k["signal_id"] for k in key if k["response_id"] == "R1"]
            == [f"S{i:02d}" for i in range(1, 13)], severity_if_fail="HIGH")

    # ---------------------------------------------------------------- 4 repeat
    S = "repeat"
    rep_table = []
    for i in range(1, 13):
        sid = f"S{i:02d}"
        ks = [k for k in key if k["signal_id"] == sid]
        reps = {k["repeat"] for k in ks}
        uid = ks[0]["uid"] if ks else None
        log_ok = all(by_idx.get(k["call_index"], {}).get("repeat") == k["repeat"] for k in ks)
        rule = uid is not None and reps == {gp.repeat_for(uid)}
        rep_table.append({"signal_id": sid, "repeat": sorted(reps), "responses": len(ks), "single_repeat":
                          len(reps) == 1, "rule": rule, "log": log_ok})
    a.check(S, "one repeat per signal, shared by its 4 responses", 12, sum(r["single_repeat"] and r["responses"] == 4
                                                                          for r in rep_table),
            all(r["single_repeat"] and r["responses"] == 4 for r in rep_table), severity_if_fail="HIGH")
    a.check(S, "repeat equals the seeded rule", 12, sum(r["rule"] for r in rep_table),
            all(r["rule"] for r in rep_table), severity_if_fail="HIGH")
    a.check(S, "repeat equals the call log record", 48, sum(by_idx.get(k["call_index"], {}).get("repeat")
                                                           == k["repeat"] for k in key),
            all(r["log"] for r in rep_table), severity_if_fail="CRITICAL")

    # ---------------------------------------------------------------- 8 key
    S = "key"
    a.check(S, "key entries", 48, len(key), len(key) == 48, severity_if_fail="CRITICAL")
    a.check(S, "key covers S01..S12 x R1..R4 exactly once", 48,
            len({(k["signal_id"], k["response_id"]) for k in key}),
            {(k["signal_id"], k["response_id"]) for k in key} == exp_ids and len(key) == 48,
            severity_if_fail="CRITICAL")
    once = all(sorted(k["arm"] for k in key if k["signal_id"] == s) == list(gp.ARMS)
               for s in {k["signal_id"] for k in key})
    a.check(S, "each signal has A/B/C/P exactly once", 12, sum(
        sorted(k["arm"] for k in key if k["signal_id"] == f"S{i:02d}") == list(gp.ARMS) for i in range(1, 13)),
        once, severity_if_fail="CRITICAL")
    order_ok = sum(gp.response_order(k["uid"])[int(k["response_id"][1:]) - 1] == k["arm"] for k in key)
    a.check(S, "R1-R4 mapping equals the seeded shuffle", 48, order_ok, order_ok == 48, severity_if_fail="CRITICAL")
    a.check(S, "one uid per signal", 12, sum(len({k["uid"] for k in key if k["signal_id"] == f"S{i:02d}"}) == 1
                                             for i in range(1, 13)),
            all(len({k["uid"] for k in key if k["signal_id"] == f"S{i:02d}"}) == 1 for i in range(1, 13)),
            severity_if_fail="CRITICAL")

    # ---------------------------------------------------------------- 5 response-source
    S = "source"
    pkt = files["grading_packet.md"].decode("utf-8")
    pkt_resp = packet_responses(pkt)
    tpl_text = {(r["signal_id"], r["response_id"]): r.get("response_text", "") for r in trows}
    verified, failures, harmless = 0, [], 0
    for k in key:
        sid_rid = (k["signal_id"], k["response_id"])
        r = by_idx.get(k["call_index"])
        why = []
        if r is None:
            why.append("call_index not in call log")
        else:
            if (r["uid"], r["arm"], r["repeat"]) != (k["uid"], k["arm"], k["repeat"]):
                why.append("key uid/arm/repeat differ from the call log")
            if r["valid"] is not True or r["error_class"] is not None or r["call_index"] == INVALID_CALL:
                why.append("source call is not a valid result")
            if r["raw"] is None or _h(r["raw"].encode("utf-8")) != r["raw_sha256"] or r["raw_sha256"] != k["raw_sha256"]:
                why.append("raw output hash mismatch")
            else:
                claims = ev.validate_output(r["raw"]).claims
                if len(claims) != k.get("n_claims"):
                    why.append("claim count differs from the key")
                expected = gp.render_response(claims, input_objs[(k["uid"], k["arm"])])
                for where, got in (("template", tpl_text.get(sid_rid)), ("packet", pkt_resp.get(sid_rid))):
                    if got == expected:
                        continue
                    if got is not None and " ".join(got.split()) == " ".join(expected.split()):
                        harmless += 1
                    else:
                        why.append(f"{where} text differs from the source rendering")
        if why:
            failures.append(f"{sid_rid[0]}/{sid_rid[1]}: {'; '.join(why)}")
        else:
            verified += 1
    a.check(S, "responses verified against the call log (hash, re-validation, rendering)", 48, verified,
            verified == 48, severity_if_fail="CRITICAL", evidence="; ".join(failures[:5]))
    a.check(S, "whitespace-only differences", 0, harmless, harmless == 0, severity_if_fail="LOW", warn=True)
    a.check(S, "packet response blocks parsed", 48, len(pkt_resp), len(pkt_resp) == 48, severity_if_fail="HIGH")

    # ---------------------------------------------------------------- 3 blindness
    S = "blindness"
    grader = {n: files[n].decode("utf-8") for n in GRADER_FILES}
    # the template's grader-written columns are excluded from the generic scan (notes are checked separately)
    scan = {**grader, "grading_template.csv": "\n".join(f"{r.get('signal_id')},{r.get('response_id')},"
                                                        f"{r.get('response_text')}" for r in trows)}
    hits = sorted({(n, m.group(0)) for n, t in scan.items() for m in EXPLICIT_LEAK_RE.finditer(t)})
    a.check(S, "no arm / model / runtime words in grader files", 0, len(hits), not hits, severity_if_fail="CRITICAL",
            evidence=str(hits[:5]))
    instr_lines = [ln for ln in ev.INSTRUCTION.splitlines() if len(ln) > 40]
    prompt_hits = sum(ln in t for ln in instr_lines for t in scan.values())
    a.check(S, "model instruction/prompt text absent from grader files", 0, prompt_hits, prompt_hits == 0,
            severity_if_fail="HIGH")
    all_uids = [s["uid"] for s in manifest]
    uid_hits = sorted({u for u in all_uids for t in scan.values() if u in t})
    a.check(S, "no sample uid in grader files", 0, len(uid_hits), not uid_hits, severity_if_fail="HIGH",
            evidence=str(uid_hits[:3]))
    secret = [k["raw_sha256"] for k in key] + [json.dumps(k, sort_keys=True) for k in key]
    secret_hits = sum(s in t for s in secret for t in scan.values())
    a.check(S, "no unblinding key content (hashes, entries) in grader files", 0, secret_hits, secret_hits == 0,
            severity_if_fail="CRITICAL")
    a.check(S, "no arm/repeat/uid column in the template", "none",
            [c for c in (header or []) if c.lower() in {"arm", "repeat", "uid", "model", "call_index"}] or "none",
            not [c for c in (header or []) if c.lower() in {"arm", "repeat", "uid", "model", "call_index"}],
            severity_if_fail="CRITICAL")
    # explicit leak in grader-controlled text (headers / references) vs incidental metadata inside responses
    sections = re.split(r"(?m)^## Signal (S\d\d)\n", pkt)
    ref_leaks, incidental = [], 0
    uid_of = {k["signal_id"]: k["uid"] for k in key}
    for i in range(1, len(sections), 2):
        sid, body = sections[i], sections[i + 1]
        _, sym, session = uid_of[sid].split("|")
        ref = body.split("### ", 2)[1] if "### " in body else body          # the Reference block
        if re.search(rf"\b{re.escape(sym)}\b", ref) or session in ref:
            ref_leaks.append(sid)
        for rid in ("R1", "R2", "R3", "R4"):
            t = pkt_resp.get((sid, rid), "")
            if re.search(rf"\b{re.escape(sym)}\b", t) or session in t:
                incidental += 1
    a.check(S, "explicit identity leak (symbol/date in references or headers)", 0, len(ref_leaks), not ref_leaks,
            severity_if_fail="HIGH", evidence=str(ref_leaks))
    a.check(S, "incidental source metadata (symbol/date inside response text)", 0, incidental, incidental == 0,
            severity_if_fail="LOW", warn=True,
            evidence="responses quote their own input; counted only, ids withheld so the count reveals no mapping")
    hdr = re.findall(r"(?m)^### (S\d\d) Response (R\d)$", pkt)
    a.check(S, "packet labels responses only as R1-R4 per signal", 48, len(hdr),
            hdr == sorted(exp_ids) and not re.search(r"(?m)^### .*\b(Output|Arm) [A-Z]\b", pkt),
            severity_if_fail="HIGH")
    form = form_signature_counts(key, pkt_resp)
    a.check(S, "response form does not reveal the input type", "indistinguishable", form["summary"],
            form["distinguishable"] == 0, severity_if_fail="MEDIUM", warn=True,
            evidence="evidence pointers show the input form (identifier fields / categorical context / price "
                     "window); labels are hidden but the form is inherent to the frozen design")

    # ---------------------------------------------------------------- 7 cross-file + 9 tamper
    S = "crossfile"
    regen = gp.build_pilot(rows, seq, input_objs, controls, manifest, run_id=run_id,
                           source_hashes=sel.get("source_sha256", {}))
    for n in gp.FILES:
        if n == "grading_template.csv":
            continue
        a.check(S, f"{n} byte-identical to a regeneration from source", "identical",
                "identical" if regen[n].encode("utf-8") == files[n] else "differs",
                regen[n].encode("utf-8") == files[n], severity_if_fail="CRITICAL")
    _, regen_rows, _ = parse_csv(regen["grading_template.csv"].encode("utf-8"))
    fixed = ("signal_id", "response_id", "response_text")
    same_fixed = [tuple(r.get(c) for c in fixed) for r in trows] == [tuple(r.get(c) for c in fixed) for r in regen_rows]
    a.check(S, "template id/text columns identical to regeneration (only grader columns may differ)", "identical",
            "identical" if same_fixed else "differs", same_fixed, severity_if_fail="CRITICAL")
    tpl_untouched = regen["grading_template.csv"].encode("utf-8") == files["grading_template.csv"]
    if completed_bytes is None:
        a.check(S, "template byte-identical to the generated (ungraded) template", "informational",
                "identical (no grading recorded)" if tpl_untouched else "differs (grader columns edited)", True)
    else:
        a.check(S, "original template byte-identical to the generated template (grading kept separately)",
                "identical", "identical" if tpl_untouched else "differs", tpl_untouched, severity_if_fail="CRITICAL")
    rep = files["pilot_report.md"].decode("utf-8")
    listed = dict(re.findall(r"- `([^`]+)`: `([0-9a-f]{64})`", rep.split("## Generated file SHA-256")[-1]))
    for n, h in sorted(listed.items()):
        cur = _h(files[n]) if n in files and files[n] is not None else None
        if n == "grading_template.csv" and cur != h and completed_bytes is None:
            a.check(S, f"{n} hash vs pilot_report (grader edits expected)", h[:12], (cur or "missing")[:12], True)
            continue
        a.check(S, f"{n} hash equals pilot_report", h[:12], (cur or "missing")[:12], cur == h,
                severity_if_fail="CRITICAL")
    a.check(S, "counts agree: selection 12 / key 48 / template 48 / packet 48", "12/48/48/48",
            f"{sel.get('n_selected')}/{len(key)}/{len(grows)}/{len(pkt_resp)}",
            (sel.get("n_selected"), len(key), len(grows), len(trows), len(pkt_resp)) == (12, 48, 48, 48, 48),
            severity_if_fail="HIGH")
    S = "tamper"
    src_cur = {f"{run_id}/call_log.jsonl": _h((run_dir / "call_log.jsonl").read_bytes()),
               **{f"{frozen_run}/{f}": _h((frozen / f).read_bytes()) for f in aupf.FROZEN_FILES}}
    a.check(S, "source artifact hashes equal selection.json", len(src_cur),
            sum(sel.get("source_sha256", {}).get(k) == v for k, v in src_cur.items()),
            src_cur == sel.get("source_sha256"), severity_if_fail="CRITICAL")
    run_inputs_ok = all(_h((run_dir / f).read_bytes()) == _h((frozen / f).read_bytes()) for f in aupf.FROZEN_FILES)
    a.check(S, "run directory input files equal the frozen run", "equal", "equal" if run_inputs_ok else "differs",
            run_inputs_ok, severity_if_fail="CRITICAL")
    a.check(S, "unblinding_key.json unchanged since generation", "regeneration + report hash",
            "match" if regen["unblinding_key.json"].encode() == files["unblinding_key.json"] else "differs",
            regen["unblinding_key.json"].encode() == files["unblinding_key.json"], severity_if_fail="CRITICAL")
    return finish(a, {"rep_table": rep_table, "graded_rows": graded_rows, "trows": len(grows), "dups": len(dups),
                      "graded_file": completed.name if completed is not None else "grading_template.csv",
                      "graded_sha256": _h(completed_bytes if completed_bytes is not None
                                          else files["grading_template.csv"]),
                      "missing": len(exp_ids - set(ids)), "invalid_rows": 48 - graded_rows if len(trows) == 48 else
                      None, "verified": verified, "selected": sel.get("n_selected"), "form": form["summary"]})


def form_signature_counts(key: list[dict], pkt_resp: dict) -> dict:
    """How many responses have a pointer form that differs from at least one other response of the same signal.
    Reported as a count only (never per response), so it reveals no mapping."""
    def sig(t: str) -> str:
        roots = sorted(set(re.findall(r"(?m)(?:^|; |evidence: )(/[A-Za-z_]+)", t)))
        return ",".join(roots) or "none"
    distinct = 0
    for s in sorted({k["signal_id"] for k in key}):
        sigs = [sig(pkt_resp.get((s, r), "")) for r in ("R1", "R2", "R3", "R4")]
        distinct += len(set(sigs))
    return {"distinguishable": distinct - 12 if distinct > 12 else 0,
            "summary": f"{distinct} distinct pointer forms over 12 signals (12 = all forms identical)"}


def finish(a: Audit, info: dict | None) -> dict:
    fails = [c for c in a.checks if c["status"] == "FAIL"]
    warns = [c for c in a.checks if c["status"] == "WARN"]
    material = [c for c in fails if c["section"] not in ("grading",)]
    grading_fail = [c for c in fails if c["section"] == "grading"]
    for c in fails + warns:
        sev = c["severity"]
        if c["section"] == "grading" and c["check"].startswith("rows with all four"):
            a.find(sev, "grading", f"{c['actual']}/48 rows carry four valid scores",
                   "there is no grading data to unblind; unblinding now would expose the mapping before grading",
                   "complete the blind grading in grading_template.csv, then re-run this audit (new report path)")
        else:
            a.find(sev, c["section"], f"{c['check']}: expected {c['expected']}, actual {c['actual']}"
                   + (f" ({c['evidence']})" if c["evidence"] else ""),
                   "integrity of the blind design" if c["status"] == "FAIL" else "known limitation; no data defect",
                   "investigate before unblinding" if c["status"] == "FAIL" else "document; no action required")
    if material and any(c["severity"] in ("CRITICAL", "HIGH") for c in material):
        decision, verdict = "REBUILD_REQUIRED", "FAIL"
    elif material or grading_fail:
        decision, verdict = "BLOCK_UNBLINDING", "FAIL"
    else:
        decision, verdict = "SAFE_TO_UNBLIND", "PASS_WITH_WARNINGS" if warns else "PASS"
    return {"checks": a.checks, "findings": a.findings, "verdict": verdict, "decision": decision, "info": info,
            "section_ok": {s: a.section_ok(s) for s in ("files", "csv", "grading", "selection", "repeat", "key",
                                                        "source", "blindness", "crossfile", "tamper")}}


# ------------------------------------------------------------------------------------------- report
def report_md(res: dict) -> str:
    i, ok = res["info"] or {}, res["section_ok"]
    st = lambda s: "PASS" if ok[s] else "FAIL"  # noqa: E731

    def table(section, cols=("Check", "Expected", "Actual", "Status")):
        L = ["| " + " | ".join(cols) + " |", "|" + "|".join("---" for _ in cols) + "|"]
        for c in res["checks"]:
            if c["section"] == section:
                if cols[1] == "Result":
                    L.append(f"| {c['check']} | {c['status']} (expected {c['expected']}, actual {c['actual']}) | "
                             f"{c['severity']} | {c['evidence'] or '-'} |")
                else:
                    L.append(f"| {c['check']} | {c['expected']} | {c['actual']} | {c['status']} |")
        return L

    L = ["# Blind grading pilot: integrity audit", "",
         "Read-only audit (scripts/ai_utility_grading_audit.py). No arm-level result is computed and no "
         "response-to-arm mapping is shown in this report.", "",
         "## 1. Verdict", "", f"**{res['verdict']}**", "",
         "## 2. Dataset summary", "",
         f"- graded file: `{i.get('graded_file')}` (SHA-256 `{i.get('graded_sha256')}`)",
         f"- selected signals: {i.get('selected')}", "- expected responses: 48",
         f"- actual responses: {i.get('trows')}",
         f"- valid (fully graded) rows: {i.get('graded_rows')}",
         f"- invalid / ungraded rows: {i.get('invalid_rows')}",
         f"- duplicate rows: {i.get('dups')}", f"- missing rows: {i.get('missing')}",
         f"- response materials verified against source: {i.get('verified')}/48", "",
         "## 3. Selection integrity", ""] + table("selection") + [
         "", "## 4. Blindness integrity", ""] + table("blindness", ("Check", "Result", "Severity", "Evidence")) + [
         "", "## 5. Repeat integrity", "", "| signal | repeat | responses | one repeat | seeded rule | call log |",
         "|---|---|---|---|---|---|"]
    for r in i.get("rep_table", []):
        L.append(f"| {r['signal_id']} | {r['repeat']} | {r['responses']} | {r['single_repeat']} | {r['rule']} | "
                 f"{r['log']} |")
    L += [""] + table("repeat") + ["", "### Unblinding key structure (mapping not shown)", ""] + table("key")
    L += ["", "## 6. Response-source integrity", "",
          f"**{i.get('verified')}/48 verified**: call log record exists and is valid, raw SHA-256 recomputed, "
          "re-validated, rendered text equals both the template and the packet.", ""] + table("source")
    L += ["", "## 7. Grading integrity", ""] + table("csv") + table("grading")[2:]
    L += ["", "## 8. Cross-file consistency", ""] + table("crossfile") + [
          "", "## 9. Tamper / modification checks", "",
          "Evidence used: recomputed SHA-256 of sources, hashes recorded in selection.json / pilot_report.md, and a "
          "byte-for-byte regeneration of every pilot file. Filesystem timestamps are not used as evidence.", ""] \
        + table("tamper") + table("files")[2:]
    L += ["", "## 10. Findings", "", "| ID | Severity | Category | Evidence | Impact | Recommended action |",
          "|---|---|---|---|---|---|"]
    L += [f"| {f['id']} | {f['severity']} | {f['category']} | {f['evidence']} | {f['impact']} | {f['action']} |"
          for f in res["findings"]] or ["| - | NONE | - | - | - | - |"]
    gate = {"SAFE_TO_UNBLIND": "Integrity is sufficient; unblinding may follow in the next stage.",
            "BLOCK_UNBLINDING": "An integrity condition is not met; resolve it before unblinding.",
            "REBUILD_REQUIRED": "Grading artifacts are unreliable or corrupted; regenerate the pilot."}
    only_grading = res["decision"] == "BLOCK_UNBLINDING" and all(ok[s] for s in ok if s != "grading")
    note = (" The generated artifacts themselves are intact (every non-grading section passes), so no rebuild is "
            "needed: the blocking condition is that no grading has been recorded yet.") if only_grading else ""
    L += ["", "## 11. Decision gate", "", f"### `{res['decision']}`", "", gate[res["decision"]] + note, "",
          "Section status: " + ", ".join(f"{s} {st(s)}" for s in ok), ""]
    return "\n".join(L)


def main() -> None:
    ap = argparse.ArgumentParser(description="read-only integrity audit of the blind grading pilot")
    ap.add_argument("--frozen-run", required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--out", default=None, help="report path (must not exist)")
    ap.add_argument("--completed", default=None,
                    help=f"separate completed grading file (name in the pilot directory or a path), e.g. {COMPLETED_NAME}")
    args = ap.parse_args()
    run_dir = aup.OUT_ROOT / args.run_id
    pilot = run_dir / gp.PILOT_DIR
    completed = None
    if args.completed:
        completed = Path(args.completed) if Path(args.completed).is_absolute() or Path(args.completed).exists() \
            else pilot / args.completed
    out = Path(args.out) if args.out else pilot / REPORT_NAME
    if out.exists():
        sys.exit(f"REFUSED: {out} already exists (write-once)")
    before = {p.name: _h(p.read_bytes()) for p in pilot.iterdir() if p.is_file()}
    res = audit(pilot, aup.OUT_ROOT / args.frozen_run, run_dir, run_id=args.run_id, frozen_run=args.frozen_run,
                completed=completed)
    if {p.name: _h(p.read_bytes()) for p in pilot.iterdir() if p.is_file()} != before:
        sys.exit("REFUSED: pilot files changed during the audit; nothing written")
    out.write_text(report_md(res), encoding="utf-8", newline="\n")
    print(f"report={out}")
    print(f"verdict={res['verdict']} decision={res['decision']} verified={res['info']['verified'] if res['info'] else 0}"
          f"/48 graded_rows={res['info']['graded_rows'] if res['info'] else 0}/48")


if __name__ == "__main__":
    main()
