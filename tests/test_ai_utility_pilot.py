"""tests/test_ai_utility_pilot.py: offline AI utility pilot harness (`ai-utility-pilot-v1`).

Focused on the pilot's guarantees: deterministic outcome-free sampling, the signal-time cutoff, no future bars or
outcome fields in any input, point-in-time SPY regime, fixed arm construction, placebo pairing, hashing, strict
output validation, repeat handling, protected files and the absence of network/provider code.
No model is called: the only runner used here is a local fake that returns canned JSON.
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import socket

import pandas as pd
import pytest

import backtest.ai_utility_eval as ev
import backtest.ai_utility_pilot as pl
from backtest.baseline_data import PINS
from execution.store import _canonical

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("aup", ROOT / "scripts" / "ai_utility_pilot.py")
aup = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(aup)

_HAVE_DATA = all((p.snapshot_dir / "manifest.json").exists() for p in PINS.values()) and \
    (ROOT / pl.BASELINE_RUN / "P1" / "NET" / "trades.csv").exists()
needs_data = pytest.mark.skipif(not _HAVE_DATA, reason="pinned snapshots / baseline run not present locally")


class _NoNetwork:
    """Any socket connection attempt fails the test run."""

    def __enter__(self):
        self.mp = pytest.MonkeyPatch()

        def _blocked(*a, **k):
            raise AssertionError("network access attempted")

        self.mp.setattr(socket.socket, "connect", _blocked)
        self.mp.setattr(socket.socket, "connect_ex", _blocked)
        self.mp.setattr(socket, "create_connection", _blocked)
        return self

    def __exit__(self, *exc):
        self.mp.undo()


class FakeRunner:
    """Deterministic local stand-in. Test only: its output is never evidence."""

    model_id = "test-fake"
    settings = {"temperature": 0, "seed": 1}

    def __init__(self, vary: bool = False, fail_on: int | None = None) -> None:
        self.calls = 0
        self.vary, self.fail_on = vary, fail_on

    def generate(self, request: str) -> str:
        self.calls += 1
        if self.fail_on is not None and self.calls == self.fail_on:
            raise TimeoutError("runtime timeout")
        doc = json.loads(request.split("\nINPUT:\n", 1)[1])
        ref = "/" + sorted(doc)[0]
        text = f"input has key {sorted(doc)[0]}" + (f" run {self.calls % 2}" if self.vary else "")
        return json.dumps({"claims": [{"claim": text, "evidence_refs": [ref], "claim_type": "OBSERVATION",
                                       "uncertainty": "LOW"}]})


# ------------------------------------------------------------------------------------------- fixtures
@pytest.fixture(scope="module")
def pilot(tmp_path_factory):
    """One full default run (no runner -> BLOCKED), with all network access blocked."""
    out = tmp_path_factory.mktemp("aup")
    with _NoNetwork():
        res = aup.run_pilot("t-run", out_root=out)
    run_dir = Path(res["run_dir"])
    inputs = [json.loads(l) for l in (run_dir / "inputs.jsonl").read_text(encoding="utf-8").splitlines()]
    return res, run_dir, inputs


@pytest.fixture(scope="module")
def segments():
    return pl.load_segments()


def _sample_signals(run_dir: Path) -> list[dict]:
    return json.loads((run_dir / "sample_manifest.json").read_text(encoding="utf-8"))["signals"]


def _signal(segments, uid: str) -> pl.PilotSignal:
    period, sym, session = uid.split("|")
    frame = segments[period].frames[sym]
    ts = frame.index[[d.date().isoformat() == session for d in frame.index.tz_convert("America/New_York")]][0]
    k = int(frame.index.get_loc(ts))
    s = pl.setup_at_cutoff(frame, k)
    return pl.PilotSignal(uid, period, sym, session, ts, True, s.target_source,
                          pl.spy_regime_at(segments[period].spy, ts), k)


# ------------------------------------------------------------------------------------------- 1, 2 sampling
def _synthetic(n: int = 200) -> list[pl.PilotSignal]:
    ts = pd.Timestamp("2020-01-02", tz="UTC")
    return [pl.PilotSignal(f"P{1 + i % 2}|S{i}|2020-01-{1 + i % 28:02d}", f"P{1 + i % 2}", f"S{i}", "2020-01-02", ts,
                           i % 3 == 0, ("fallback", "resistance")[i % 5 == 0], ("BULLISH", "NEUTRAL")[i % 4 == 0], i)
            for i in range(n)]


def test_sample_is_deterministic_and_order_independent():
    sigs = _synthetic()
    a = pl.stratified_sample(sigs, 40)
    assert a == pl.stratified_sample(list(reversed(sigs)), 40) and len(a) == 40
    assert [s.uid for s in a] == sorted(s.uid for s in a)


def test_sample_allocation_is_proportional_and_total_exact():
    sigs = _synthetic()
    table = pl.allocation_table(sigs, pl.stratified_sample(sigs, 40))
    assert sum(r["sampled"] for r in table) == 40
    for r in table:
        assert abs(r["sampled"] - 40 * r["population"] / len(sigs)) < 1


def test_no_outcome_field_can_reach_the_sample(tmp_path):
    assert not {f for f in pl.PilotSignal.__dataclass_fields__} & pl.FORBIDDEN_COLUMNS
    d = tmp_path / "P1" / "NET"
    d.mkdir(parents=True)
    d.joinpath("trades.csv").write_text(
        "symbol,entry_ts,exit_ts,target_source,r,net_r,pnl,mae_r,mfe_r,shares,spy_regime\n"
        "AAPL,2020-01-02 05:00:00+00:00,2020-01-09 05:00:00+00:00,fallback,1,1,9,0.1,2,10,BULLISH\n", encoding="utf-8")
    d.joinpath("skipped.csv").write_text("symbol,entry_ts,reason\nAMD,2020-01-03 05:00:00+00:00,x\n", encoding="utf-8")
    tr, sk = pl.read_signal_identities(tmp_path, "P1")
    assert set(tr.columns) == set(pl.TRADES_COLUMNS) and set(sk.columns) == set(pl.SKIPPED_COLUMNS)


@needs_data
def test_pilot_sample_manifest(pilot):
    _, run_dir, _ = pilot
    sm = json.loads((run_dir / "sample_manifest.json").read_text(encoding="utf-8"))
    assert sm["sample_size"] == 120 == len(sm["signals"]) == len({s["uid"] for s in sm["signals"]})
    for s in sm["signals"]:
        assert set(s) == {"uid", "symbol", "session", "period", "executed", "target_source", "spy_regime",
                          "spy_regime_pit_verified", "stratum"}


# ------------------------------------------------------------------------------------------- 3, 4, 6 point in time
@needs_data
def test_cutoff_and_spy_pit_proven_for_every_signal(pilot):
    i = pilot[0]["manifest"]["integrity"]
    assert i["cutoff_checked"] == i["cutoff_passed"] == 692
    assert i["spy_pit_checked"] == i["spy_pit_passed"] == 692
    assert i["spy_csv_equal"] == i["spy_csv_compared"] == 356


@needs_data
def test_inputs_do_not_change_when_future_bars_change(pilot, segments):
    _, run_dir, inputs = pilot
    stored = {(r["uid"], r["arm"]): r["input_sha256"] for r in inputs}
    for row in _sample_signals(run_dir)[:6]:
        sig = _signal(segments, row["uid"])
        seg = segments[sig.period]
        frames = dict(seg.frames)
        f = frames[sig.symbol].copy()
        f.iloc[sig.k + 1:, :] = f.iloc[sig.k + 1:, :] * 7.0          # corrupt every bar after k
        frames[sig.symbol] = f
        spy = seg.spy.copy()
        spy.loc[spy.index > sig.entry_ts] = spy.loc[spy.index > sig.entry_ts] * 3.0
        t = pl.truncate(pl.SegmentData(sig.period, frames, spy, {}), sig)
        assert t.frame.index[-1] == sig.entry_ts == t.spy.index[-1]
        assert pl.sha256_hex(_canonical(pl.arm_b(t))) == stored[(sig.uid, "B")]
        assert pl.sha256_hex(_canonical(pl.arm_c(t))) == stored[(sig.uid, "C")]
        assert pl.sha256_hex(pl.arm_a(sig, t)[1]) == stored[(sig.uid, "A")]


@needs_data
def test_spy_regime_ignores_later_spy_bars(segments):
    spy = segments["P1"].spy
    ts = spy.index[700]
    base = pl.spy_regime_at(spy, ts)
    later = spy.copy()
    later.loc[later.index > ts] = later.loc[later.index > ts] * 0.01
    assert pl.spy_regime_at(later, ts) == base


# ------------------------------------------------------------------------------------------- 5, 7, 8 arm content
_OUTCOME_TOKENS = ("exit", "pnl", "net_r", "mae", "mfe", "hold_", "shares", "equity", "planned_risk", "risk_pct",
                   "skip", "executed")


@needs_data
def test_no_outcome_or_account_fields_in_any_model_input(pilot):
    for r in pilot[2]:
        keys = set()

        def walk(o):
            if isinstance(o, dict):
                keys.update(o)
                for v in o.values():
                    walk(v)
            elif isinstance(o, list):
                for v in o:
                    walk(v)
        walk(json.loads(r["input"]))
        assert not keys & pl.FORBIDDEN_COLUMNS
        assert not any(tok in r["input"].lower() for tok in _OUTCOME_TOKENS)


@needs_data
def test_arm_a_is_the_exact_frozen_r5_payload(pilot):
    from ai_agent.egress import APPROVED_FIELD_SET
    for r in (x for x in pilot[2] if x["arm"] == "A"):
        doc = json.loads(r["input"])
        assert set(doc) == APPROVED_FIELD_SET and doc["execution_state"] == "SIGNAL_DETECTED"
        assert _canonical(doc).decode("utf-8") == r["input"]


@needs_data
def test_arm_b_is_categorical_and_deterministic(pilot, segments):
    for r in (x for x in pilot[2] if x["arm"] == "B"):
        ctx = json.loads(r["input"])["context"]
        assert tuple(sorted(ctx)) == tuple(sorted(pl.B_FIELDS))
        assert all(isinstance(v, str) and not any(ch.isdigit() for ch in v) for v in ctx.values())
    row = _sample_signals(pilot[1])[0]
    sig = _signal(segments, row["uid"])
    t = pl.truncate(segments[sig.period], sig)
    assert pl.arm_b(t) == pl.arm_b(t)


@needs_data
def test_arm_c_window_is_fixed_and_anonymised(pilot):
    for r in (x for x in pilot[2] if x["arm"] in ("C", "P")):
        doc = json.loads(r["input"])
        assert set(doc) == {"instrument", "benchmark"}
        for series in doc.values():
            assert [b["t"] for b in series] == list(range(-(pl.C_WINDOW - 1), 1))
            assert series[0]["c"] == 100.0
            assert all(set(b) == {"t", "o", "h", "l", "c", "v"} for b in series)
        assert not any(sym in r["input"] for sym in pl.FROZEN_DAY_UNIVERSE + ("SPY",))   # no tickers
        assert not re.search(r"\d{4}-\d{2}-\d{2}", r["input"])                          # no dates


# ------------------------------------------------------------------------------------------- 9, 10, 11 pairing, hashing
@needs_data
def test_placebo_pairing(pilot):
    _, run_dir, inputs = pilot
    pp = json.loads((run_dir / "placebo_pairs.json").read_text(encoding="utf-8"))
    pairs = pp["pairs"]
    assert pp["p_input_equals_partner_c_input"] is True
    assert len(pairs) == 120 and all(a != b for a, b in pairs.items()) and sorted(pairs.values()) == sorted(pairs)
    h = {(r["uid"], r["arm"]): r["input_sha256"] for r in inputs}
    assert all(h[(u, "P")] == h[(p, "C")] != h[(u, "C")] for u, p in pairs.items())
    sigs = pl.stratified_sample(_synthetic(), 30)
    assert pl.placebo_pairs(sigs) == pl.placebo_pairs(list(reversed(sigs)))


@needs_data
def test_input_hashes_match_input_bytes(pilot):
    _, run_dir, inputs = pilot
    hashes = json.loads((run_dir / "input_hashes.json").read_text(encoding="utf-8"))
    assert len(inputs) == 480 == len(hashes)
    for r in inputs:
        assert hashlib.sha256(r["input"].encode("utf-8")).hexdigest() == r["input_sha256"] \
            == hashes[f"{r['uid']}#{r['arm']}"]


def test_instruction_is_pinned_and_arm_blind():
    assert ev.INSTRUCTION_SHA256 == "8ad9a8faea29078235a55a72b79398915463b386c495c6e2923794ccaf6798d4"
    assert ev.sha256_text(ev.INSTRUCTION) == ev.INSTRUCTION_SHA256
    low = ev.INSTRUCTION.lower()
    assert not any(w in low for w in ("placebo", " arm", "control", "period p", "real or"))
    assert ev.compose_request("{}").startswith(ev.INSTRUCTION)


# ------------------------------------------------------------------------------------------- 12, 13 output schema
_VALID = {"claims": [{"claim": "Close at t=0 is above close at t=-5.", "evidence_refs": ["/instrument/59/c"],
                      "claim_type": "OBSERVATION", "uncertainty": "LOW"}]}


def test_valid_output_passes():
    v = ev.validate_output(json.dumps(_VALID))
    assert v.ok and v.failure is None and v.claims[0]["claim_type"] == "OBSERVATION"
    assert ev.validate_output('{"claims": []}').ok


@pytest.mark.parametrize("raw,failure", [
    (None, "EMPTY"), ("  ", "EMPTY"),
    ("Sure! " + json.dumps(_VALID), "NOT_JSON"), (json.dumps(_VALID) + " extra", "NOT_JSON"),
    ('{"claims": [{"claim": "x", "evidence_refs": ["/a"], "claim_type": "OBSERVATION", "uncertainty": NaN}]}',
     "NOT_JSON"),
    ("[1, 2]", "NOT_OBJECT"),
    ('{"claims": [], "note": "x"}', "SCHEMA_KEYS"),
    ('{"claims": "none"}', "SCHEMA_TYPE"),
    (json.dumps({"claims": [{**_VALID["claims"][0], "extra": 1}]}), "SCHEMA_KEYS"),
    (json.dumps({"claims": [{**_VALID["claims"][0], "claim_type": "BUY"}]}), "SCHEMA_ENUM"),
    (json.dumps({"claims": [{**_VALID["claims"][0], "uncertainty": 0.3}]}), "SCHEMA_TYPE"),
    (json.dumps({"claims": [{**_VALID["claims"][0], "evidence_refs": []}]}), "SCHEMA_LENGTH"),
    (json.dumps({"claims": [{**_VALID["claims"][0], "claim": "x" * 301}]}), "SCHEMA_LENGTH"),
    (json.dumps({"claims": [_VALID["claims"][0]] * 13}), "SCHEMA_LENGTH"),
])
def test_invalid_output_is_classified_not_repaired(raw, failure):
    v = ev.validate_output(raw)
    assert not v.ok and v.failure == failure and v.claims == ()


def test_machine_checks_flag_but_do_not_grade():
    doc = {"instrument": [{"c": 100.0}]}
    ok = ev.machine_check({"claim": "Close is at the index base.", "evidence_refs": ["/instrument/0/c"]}, doc)
    assert ok["evidence_refs_resolve"] and ok["suggested_class"] is None
    bad = ev.machine_check({"claim": "Price will rise after earnings.", "evidence_refs": ["/instrument/9/c"]}, doc)
    assert not bad["evidence_refs_resolve"] and bad["forward_looking_language"] and bad["outside_knowledge_language"]
    assert bad["suggested_class"] == "UNSUPPORTED"
    assert "grade" not in bad


# ------------------------------------------------------------------------------------------- 14 repeats
def _inputs_small() -> list[pl.ArmInput]:
    objs = [("u1", "B", {"context": {"target_source": "fallback"}}), ("u1", "C", {"instrument": []}),
            ("u1", "P", {"benchmark": []}), ("u2", "C", {"instrument": []}), ("u2", "P", {"benchmark": []})]
    return [pl.ArmInput(u, a, o, _canonical(o).decode(), pl.sha256_hex(_canonical(o))) for u, a, o in objs]


def test_three_identical_repeats_and_no_retry():
    runner = FakeRunner()
    recs, raw, checks = aup.run_inference(_inputs_small(), runner)
    assert runner.calls == len(recs) == 15 and {r.repeat for r in recs} == {1, 2, 3}
    rep = ev.reproducibility(recs)
    assert rep["C"]["mean_pairwise_jaccard"] == 1.0 and rep["C"]["exact_duplicate_units"]["rate"] == 1.0
    assert all(c["evidence_refs_resolve"] for c in checks)


def test_varying_runner_lowers_overlap_and_failures_are_recorded_once():
    recs, _, _ = aup.run_inference(_inputs_small(), FakeRunner(vary=True))
    assert ev.reproducibility(recs)["C"]["mean_pairwise_jaccard"] < 1.0
    runner = FakeRunner(fail_on=2)
    recs, raw, _ = aup.run_inference(_inputs_small(), runner)
    assert runner.calls == 15                                     # the failed call is not retried
    failed = [r for r in recs if r.failure == "RUNNER_ERROR"]
    assert len(failed) == 1 and failed[0].status == "INVALID" and raw[1]["raw"] is None


def test_placebo_dependence_metric():
    recs, _, _ = aup.run_inference(_inputs_small(), FakeRunner())
    pd_ = ev.placebo_dependence(recs)
    assert pd_["c_vs_p_mean_jaccard"] == 0.0 and pd_["c_within_repeat_mean_jaccard"] == 1.0
    assert ev.jaccard(frozenset(), frozenset()) is None


def test_hallucination_share_and_wilson():
    h = ev.hallucination_share(["INCORRECT", "NOVEL", "UNSUPPORTED", "REDUNDANT", ""])
    assert (h["numerator"], h["denominator"], h["ungraded"]) == (2, 4, 1)
    lo, hi = ev.wilson(2, 4)
    assert 0 < lo < 0.5 < hi < 1 and ev.wilson(0, 0) == (None, None)


# ------------------------------------------------------------------------------------------- default run, 15, 16
@needs_data
def test_default_run_is_blocked_without_a_local_model(pilot):
    res, run_dir, _ = pilot
    assert res["status"] == "BLOCKED_NO_LOCAL_MODEL" and res["metrics"]["model_runs_executed"] == 0
    assert res["metrics"]["model_runs_expected"] == 1440
    for name in ("experiment_manifest.json", "sample_manifest.json", "holdout_manifest.json", "placebo_pairs.json",
                 "inputs.jsonl", "input_hashes.json", "controls_D.json", "instruction.txt", "outputs_raw.jsonl",
                 "outputs_normalized.jsonl", "machine_checks.jsonl", "grading_template.csv",
                 "grading_key_DO_NOT_OPEN_BEFORE_GRADING.jsonl", "novel_candidates.json", "metrics.json",
                 "report.md"):
        assert (run_dir / name).exists(), name
    assert res["manifest"]["provider_calls"] == 0 and res["manifest"]["model"]["status"] == "UNAVAILABLE"
    assert json.loads((run_dir / "holdout_manifest.json").read_text(encoding="utf-8"))["n"] == 572


def test_output_root_is_git_ignored():
    assert aup.OUT_ROOT.relative_to(ROOT).parts[:2] == ("data", "oos_cache")


def test_protected_files_unchanged():
    assert aup.protected_drift() == {}


_FORBIDDEN_IMPORTS = {"socket", "http", "urllib", "requests", "httpx", "aiohttp", "websocket", "websockets",
                      "anthropic", "openai", "google", "ollama", "alpaca", "acquisition"}


@pytest.mark.parametrize("path", ["backtest/ai_utility_pilot.py", "backtest/ai_utility_eval.py",
                                  "scripts/ai_utility_pilot.py"])
def test_no_network_or_provider_imports(path):
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods.add(node.module.split(".")[0])
    assert not mods & _FORBIDDEN_IMPORTS


def test_nothing_in_the_trading_path_imports_the_pilot():
    for pkg in ("strategy", "execution", "risk", "screening", "ai_agent", "signals"):
        for f in (ROOT / pkg).rglob("*.py"):
            src = f.read_text(encoding="utf-8", errors="ignore")
            assert "ai_utility_pilot" not in src and "ai_utility_eval" not in src, f
