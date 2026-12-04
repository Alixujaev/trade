"""Tests for scripts/ai_utility_grading_audit.py. Every tamper case runs on a copy of the pilot in tmp_path; the real
pilot, run and frozen files are only read."""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import shutil

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("auga", ROOT / "scripts" / "ai_utility_grading_audit.py")
ga = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ga)
gp = ga.gp

PILOT_ROOT = ROOT / "data" / "oos_cache" / "ai_utility_pilot"
RUN = "ai-utility-pilot-v1_full_20261130T053448Z"
FROZEN = "ai-utility-pilot-v1_20261129T000000Z"
RUN_DIR, FROZEN_DIR = PILOT_ROOT / RUN, PILOT_ROOT / FROZEN
REAL = RUN_DIR / gp.PILOT_DIR
pytestmark = pytest.mark.skipif(not (REAL / "unblinding_key.json").is_file(), reason="grading pilot not present")


def _hashes(d: Path) -> dict:
    return {str(p.relative_to(d)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(d.rglob("*"))
            if p.is_file()}


@pytest.fixture
def pilot(tmp_path):
    d = tmp_path / "pilot"
    d.mkdir()
    for n in gp.FILES:                       # the generated pilot only; later-stage files are added per test
        shutil.copy2(REAL / n, d / n)
    return d


def run(d: Path) -> dict:
    return ga.audit(d, FROZEN_DIR, RUN_DIR, run_id=RUN, frozen_run=FROZEN)


def _rows(d):
    return list(csv.DictReader(io.StringIO((d / "grading_template.csv").read_text(encoding="utf-8"), newline="")))


def _write_rows(d, rows, columns=gp.TEMPLATE_COLUMNS):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=columns, lineterminator="\n", extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    (d / "grading_template.csv").write_text(buf.getvalue(), encoding="utf-8", newline="")


def _graded(d, **override):
    rows = _rows(d)
    for i, r in enumerate(rows):
        r.update({c: str((i + k) % 3) for k, c in enumerate(gp.CRITERIA)}, confidence="medium")
        r.update(override)
    return rows


def _failed(res) -> set[str]:
    return {c["check"] for c in res["checks"] if c["status"] == "FAIL"}


def test_ungraded_pilot_is_intact_but_blocks_unblinding(pilot):
    res = run(pilot)
    assert res["info"]["verified"] == 48 and res["info"]["trows"] == 48
    assert res["info"]["dups"] == 0 and res["info"]["missing"] == 0 and res["info"]["graded_rows"] == 0
    assert all(v for s, v in res["section_ok"].items() if s != "grading")
    assert (res["verdict"], res["decision"]) == ("FAIL", "BLOCK_UNBLINDING")


def test_fully_graded_pilot_is_safe_to_unblind(pilot):
    _write_rows(pilot, _graded(pilot))
    res = run(pilot)
    assert res["info"]["graded_rows"] == 48
    assert res["decision"] == "SAFE_TO_UNBLIND" and res["verdict"] == "PASS_WITH_WARNINGS"   # design warnings only


def test_duplicate_row_detected(pilot):
    rows = _graded(pilot)
    rows[1]["response_id"] = "R1"
    _write_rows(pilot, rows)
    res = run(pilot)
    assert {"duplicate signal_id+response_id", "missing signal/response ids"} <= _failed(res)
    assert res["decision"] == "REBUILD_REQUIRED"


def test_missing_row_detected(pilot):
    _write_rows(pilot, _graded(pilot)[:-1])
    res = run(pilot)
    assert {"data rows", "missing signal/response ids"} <= _failed(res)
    assert res["verdict"] == "FAIL"


def test_out_of_range_score_and_bad_confidence(pilot):
    rows = _graded(pilot)
    rows[5]["trading_usefulness"] = "3"
    rows[6]["confidence"] = "very"
    _write_rows(pilot, rows)
    f = _failed(run(pilot))
    assert {"score values within 0-2 (when filled)", "confidence in {blank, low, medium, high}"} <= f


def test_extra_column_detected(pilot):
    rows = _graded(pilot)
    for r in rows:
        r["arm"] = "X"
    _write_rows(pilot, rows, (*gp.TEMPLATE_COLUMNS, "arm"))
    f = _failed(run(pilot))
    assert "header equals the frozen schema" in f and "no arm/repeat/uid column in the template" in f


def test_row_shift_detected_by_source_check(pilot):
    rows = _graded(pilot)
    rows[0]["response_text"], rows[1]["response_text"] = rows[1]["response_text"], rows[0]["response_text"]
    _write_rows(pilot, rows)
    res = run(pilot)
    assert res["info"]["verified"] == 46
    assert res["decision"] == "REBUILD_REQUIRED"


def test_whitespace_only_difference_is_harmless(pilot):
    rows = _graded(pilot)
    rows[0]["response_text"] = rows[0]["response_text"].replace("\n", "\r\n")
    _write_rows(pilot, rows)
    res = run(pilot)
    assert res["info"]["verified"] == 48
    assert any(c["check"] == "whitespace-only differences" and c["status"] == "WARN" for c in res["checks"])


def test_blindness_leak_in_packet_detected(pilot):
    p = pilot / "grading_packet.md"
    p.write_text(p.read_text(encoding="utf-8").replace("### S01 Response R1\n\n", "### S01 Response R1\n\nplacebo "),
                 encoding="utf-8", newline="")
    res = run(pilot)
    assert "no arm / model / runtime words in grader files" in _failed(res)
    assert "grading_packet.md byte-identical to a regeneration from source" in _failed(res)
    assert res["decision"] == "REBUILD_REQUIRED"


def test_tampered_key_detected(pilot):
    p = pilot / "unblinding_key.json"
    k = json.loads(p.read_text(encoding="utf-8"))
    k["entries"][0]["arm"], k["entries"][1]["arm"] = k["entries"][1]["arm"], k["entries"][0]["arm"]
    p.write_text(json.dumps(k), encoding="utf-8")
    f = _failed(run(pilot))
    assert {"R1-R4 mapping equals the seeded shuffle", "unblinding_key.json unchanged since generation"} <= f


def test_inconsistent_repeat_in_key_detected(pilot):
    p = pilot / "unblinding_key.json"
    k = json.loads(p.read_text(encoding="utf-8"))
    k["entries"][0]["repeat"] = k["entries"][0]["repeat"] % 3 + 1
    p.write_text(json.dumps(k), encoding="utf-8")
    f = _failed(run(pilot))
    assert "one repeat per signal, shared by its 4 responses" in f


def test_tampered_selection_detected(pilot):
    p = pilot / "selection.json"
    s = json.loads(p.read_text(encoding="utf-8"))
    s["selected_uids"][0] = "P2|CSCO|2023-07-28"
    p.write_text(json.dumps(s), encoding="utf-8")
    f = _failed(run(pilot))
    assert {"seeded selection recomputed equals selection.json", "partial CSCO block excluded"} <= f


def test_identity_guess_note_detected(pilot):
    rows = _graded(pilot)
    rows[3]["grader_notes"] = "this one is probably the placebo"
    _write_rows(pilot, rows)
    assert "grader notes guessing response identity" in _failed(run(pilot))


def test_unexpected_file_detected(pilot):
    (pilot / "notes.txt").write_text("x", encoding="utf-8")
    assert "no unexpected files in the pilot directory" in _failed(run(pilot))


def test_audit_is_deterministic_and_read_only(pilot):
    before = {"real": _hashes(REAL), "run_log": hashlib.sha256((RUN_DIR / "call_log.jsonl").read_bytes()).hexdigest(),
              "frozen": _hashes(FROZEN_DIR)}
    a, b = ga.report_md(run(REAL)), ga.report_md(run(REAL))
    assert a == b
    assert ga.report_md(run(pilot)) == a          # a byte-identical copy gives the same report
    assert before == {"real": _hashes(REAL),
                      "run_log": hashlib.sha256((RUN_DIR / "call_log.jsonl").read_bytes()).hexdigest(),
                      "frozen": _hashes(FROZEN_DIR)}


def test_report_reveals_no_arm_mapping(pilot):
    _write_rows(pilot, _graded(pilot))
    rep = ga.report_md(run(pilot))
    key = json.loads((REAL / "unblinding_key.json").read_text(encoding="utf-8"))["entries"]
    assert all(k["uid"] not in rep and k["raw_sha256"] not in rep for k in key)
    import re
    # no line pairs a response id with an arm letter
    assert not re.search(r"\bR[1-4]\b[^\n]*\b[ABCP]\b(?![a-z/])", rep)
    assert not re.search(r"\| [ABCP] \|", rep)


def test_cli_write_once(tmp_path, monkeypatch):
    out = tmp_path / "r.md"
    out.write_text("x", encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["x", "--frozen-run", FROZEN, "--run-id", RUN, "--out", str(out)])
    with pytest.raises(SystemExit, match="write-once"):
        ga.main()
    assert out.read_text(encoding="utf-8") == "x"


# ------------------------------------------------------------------------------------------- separate completed file
def _completed(d: Path, rows, columns=ga.GRADER_COLUMNS, crlf=False) -> Path:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=columns, lineterminator="\r\n" if crlf else "\n", extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    p = d / ga.COMPLETED_NAME
    p.write_bytes(buf.getvalue().encode("utf-8"))
    return p


def run_c(d: Path, completed: Path) -> dict:
    return ga.audit(d, FROZEN_DIR, RUN_DIR, run_id=RUN, frozen_run=FROZEN, completed=completed)


def test_completed_file_with_untouched_template_is_safe(pilot):
    p = _completed(pilot, _graded(pilot), crlf=True)
    res = run_c(pilot, p)
    assert res["decision"] == "SAFE_TO_UNBLIND" and res["info"]["graded_rows"] == 48
    assert res["info"]["graded_sha256"] == hashlib.sha256(p.read_bytes()).hexdigest()


def test_completed_mode_requires_original_template(pilot):
    p = _completed(pilot, _graded(pilot))
    _write_rows(pilot, _graded(pilot))                     # grader also wrote into the template
    res = run_c(pilot, p)
    assert "original template byte-identical to the generated template (grading kept separately)" in _failed(res)
    assert res["decision"] != "SAFE_TO_UNBLIND"


def test_completed_file_missing(pilot):
    res = run_c(pilot, pilot / ga.COMPLETED_NAME)
    assert "completed grading file present" in _failed(res) and res["verdict"] == "FAIL"


def test_completed_file_defects_detected(pilot):
    rows = _graded(pilot)
    rows[0], rows[1] = rows[1], rows[0]
    rows[2]["factual_correctness"] = "5"
    rows[3]["evidence_grounding"] = ""
    res = run_c(pilot, _completed(pilot, rows))
    assert {"completed file ids equal template ids (same order)", "score values within 0-2 (when filled)",
            "rows with all four scores filled and valid", "partially scored rows"} <= _failed(res)
    assert res["decision"] != "SAFE_TO_UNBLIND"


def test_completed_file_with_wrong_schema(pilot):
    res = run_c(pilot, _completed(pilot, _graded(pilot), columns=("signal_id", "response_id", "score")))
    assert "completed file: header is the grader schema" in _failed(res)
