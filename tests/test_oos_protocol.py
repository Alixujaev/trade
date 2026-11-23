"""tests/test_oos_protocol.py: frozen historical OOS protocol `breakout-retest-oos-v1` (protocol freeze only).

No test downloads, opens or parses market data, and none runs the strategy. Generation is exercised with sockets
blocked and with every pandas file reader patched to fail, so any market-data read would raise.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import socket
import subprocess

import pandas as pd
import pytest

import backtest.oos_protocol as op
from thesis.canonical import canonical_bytes

ROOT = Path(__file__).resolve().parent.parent
ARTIFACT = ROOT / "artifacts" / "designs" / "breakout-retest-oos-v1.json"


class _Blocked(RuntimeError):
    pass


def _raise(*_a, **_k):
    raise _Blocked("blocked in test")


@pytest.fixture
def offline(monkeypatch):
    """Sockets blocked and every pandas market-data reader disabled."""
    for name in ("connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, name, _raise)
    monkeypatch.setattr(socket, "create_connection", _raise)
    monkeypatch.setattr(socket, "getaddrinfo", _raise)
    for reader in ("read_parquet", "read_csv", "read_feather", "read_pickle", "read_hdf"):
        monkeypatch.setattr(pd, reader, _raise)


@pytest.fixture(scope="module")
def spec():
    return op.generate()


# ---------------------------------------------------------------- 1 / 2 determinism and hash

def test_generate_is_deterministic(offline) -> None:
    a, b = op.generate(), op.generate()
    assert op.frozen_bytes(a) == op.frozen_bytes(b)
    assert a["protocol_hash"] == b["protocol_hash"]


def test_protocol_hash_is_sha256_of_canonical_spec_without_hash(spec) -> None:
    body = {k: v for k, v in spec.items() if k != "protocol_hash"}
    assert spec["protocol_hash"] == hashlib.sha256(canonical_bytes(body)).hexdigest()
    assert re.fullmatch(r"[0-9a-f]{64}", spec["protocol_hash"])


def test_frozen_artifact_matches_regeneration_and_pinned_hash(spec) -> None:
    raw = ARTIFACT.read_bytes()
    assert raw == op.frozen_bytes(spec)
    loaded = op.verify_frozen(ARTIFACT, op.FROZEN_PROTOCOL_HASH)
    assert loaded["protocol_hash"] == op.FROZEN_PROTOCOL_HASH == spec["protocol_hash"]


def test_write_frozen_is_write_once(tmp_path) -> None:
    p = tmp_path / "p.json"
    op.write_frozen(p)
    with pytest.raises(FileExistsError):
        op.write_frozen(p)


# ---------------------------------------------------------------- 3 candidate OOS dates

def test_candidate_window_exact(spec) -> None:
    w = spec["temporal"]["candidate_oos_window"]
    assert w["calendar_start"] == "2026-10-08" and w["calendar_end"] == "2026-11-22"
    assert w["first_session"] == "2026-10-08" and w["last_session"] == "2026-11-20"
    assert w["n_sessions"] == 32.0 and len(w["sessions"]) == 32
    assert w["sessions"][0] == "2026-10-08" and w["sessions"][-1] == "2026-11-20"
    assert "2026-11-26" not in w["sessions"]          # Thanksgiving is after the window anyway
    t = spec["temporal"]
    assert t["training_boundary"] == "2026-06-02"
    assert t["formation_history"]["first_session"] == "2025-01-02"
    assert t["formation_history"]["last_session"] == "2026-10-07"
    seg = {s["id"]: s for s in t["provenance_segments"]}
    assert seg["contaminated"]["start"] == "2026-06-03" and seg["contaminated"]["end"] == "2026-09-04"
    assert seg["unknown_provenance"]["start"] == "2026-09-08" and seg["unknown_provenance"]["end"] == "2026-10-07"


# ---------------------------------------------------------------- 4 no OOS market data acquired

def test_generation_reads_no_market_data_and_uses_no_network(offline) -> None:
    s = op.generate()                       # would raise if any socket or pandas reader were used
    assert s["experiment_id"] == "breakout-retest-oos-v1"


def test_module_does_not_import_market_data_providers() -> None:
    src = (ROOT / "backtest" / "oos_protocol.py").read_text(encoding="utf-8")
    for banned in ("yfinance", "alpaca", "acquisition.v2.acquire", "data.factory", "get_provider", "read_parquet",
                   "load_segment", "simulate_portfolio", "generate_breakout_retest_signals("):
        assert banned not in src, banned


def test_spec_contains_no_results(spec) -> None:
    text = json.dumps(spec).lower()
    for word in ('"mean_r":', '"trades":', '"pnl"', '"cagr_pct"', '"win_rate":', "oos_result"):
        assert word not in text, word


# ---------------------------------------------------------------- 5 / 6 / 7 identity hashes

def test_strategy_sha_captured(spec) -> None:
    s = spec["strategy"]
    want = subprocess.run(["git", "log", "-1", "--format=%H", "--", *op.FROZEN_FILES], cwd=ROOT,
                          capture_output=True, text=True, check=True).stdout.strip()
    assert s["git_sha_last_change"] == want and re.fullmatch(r"[0-9a-f]{40}", want)
    assert s["baseline_run_git_commit"] == "43ab655565b6dbae4fa94995f96470430e8a9995"
    assert s["module"] == "strategy.breakout_retest" and s["function"] == "generate_breakout_retest_signals"
    base = json.loads((op.BASELINE_RUN_DIR / "config.json").read_text(encoding="utf-8"))
    assert s["frozen_files_sha256_lf"] == base["frozen_files_sha256_lf"]


def test_universe_hash_captured(spec) -> None:
    from config.day_universe import FROZEN_DAY_UNIVERSE
    u = spec["universe"]
    assert u["tickers"] == list(FROZEN_DAY_UNIVERSE) and u["n"] == 25.0
    assert u["hash"] == hashlib.sha256(canonical_bytes(list(FROZEN_DAY_UNIVERSE))).hexdigest()
    base = json.loads((op.BASELINE_RUN_DIR / "config.json").read_text(encoding="utf-8"))
    assert u["tickers"] == base["universe"]


def test_parameter_hash_captured(spec) -> None:
    import config.settings as S
    p = spec["strategy"]["parameters"]
    assert set(p) == set(op.PARAMETERS)
    for k in op.PARAMETERS:
        assert p[k] == (float(getattr(S, k)) if isinstance(getattr(S, k), (int, float)) and not isinstance(
            getattr(S, k), bool) else getattr(S, k))
    assert spec["strategy"]["parameter_hash"] == hashlib.sha256(canonical_bytes(p)).hexdigest()
    base = json.loads((op.BASELINE_RUN_DIR / "config.json").read_text(encoding="utf-8"))
    assert json.loads(canonical_bytes(base["parameters"])) == p


def test_execution_costs_and_rules_match_baseline(spec) -> None:
    e = spec["execution"]
    assert e["fill"] == "signal_bar_close"
    assert e["same_bar_stop_and_target"] == "stop_wins"
    assert e["costs"]["NET"] == {"commission_pct": 0.0005, "slippage_pct": 0.0005}
    assert e["portfolio_config"] == "backtest.portfolio.PortfolioConfig defaults (exit_mode=fixed)"
    assert "next-open" in spec["excluded_arms"][0]


# ---------------------------------------------------------------- 8 governance status cannot change silently

def test_governance_pending_and_flags(spec) -> None:
    g = spec["governance"]
    assert g["status"] == "PENDING_GOVERNANCE_APPROVAL"
    assert spec["execution_status"] == "OOS_EXECUTION_BLOCKED_PENDING_GOVERNANCE_APPROVAL"
    ids = {c["id"] for c in g["conflicts"]}
    assert ids == {"forward_window_v2", "fwd_gate2_seal", "exposed_sessions_day26c", "day22_lockdown"}
    exp = next(c for c in g["conflicts"] if c["id"] == "exposed_sessions_day26c")
    assert exp["sessions"] == ["2026-10-08", "2026-10-09"]
    assert g["earliest_acquisition"] == "2026-12-09T16:15:00 America/New_York"


def test_changing_governance_status_breaks_verification(tmp_path, spec) -> None:
    bad = dict(spec)
    bad["governance"] = {**spec["governance"], "status": "APPROVED"}
    p = tmp_path / "x.json"
    p.write_bytes(canonical_bytes(bad))
    with pytest.raises(op.OOSProtocolError):
        op.verify_frozen(p, spec["protocol_hash"])
    rehashed = dict(bad)
    rehashed["protocol_hash"] = op.protocol_hash(bad)
    p2 = tmp_path / "y.json"
    p2.write_bytes(canonical_bytes(rehashed))
    with pytest.raises(op.OOSProtocolError):          # a consistent new hash still differs from the pinned one
        op.verify_frozen(p2, spec["protocol_hash"])


# ---------------------------------------------------------------- 9 execution blocked without approval

def _after_seal():
    return datetime(2026, 12, 10, 0, 0, tzinfo=timezone.utc)


def _approval(spec, **kw):
    rec = {"experiment_id": spec["experiment_id"], "protocol_hash": spec["protocol_hash"], "decision": "APPROVED",
           "approved_by": "protocol owner", "approved_utc": "2026-12-10T00:00:00Z",
           "resolves": sorted(c["id"] for c in spec["governance"]["conflicts"])}
    rec.update(kw)
    return rec


def test_execution_blocked_without_approval(tmp_path, spec) -> None:
    with pytest.raises(op.OOSExecutionBlocked, match="approval record missing"):
        op.assert_executable(spec, tmp_path / "missing.json", now=_after_seal())


@pytest.mark.parametrize("change,msg", [
    ({"decision": "REJECTED"}, "not APPROVED"),
    ({"protocol_hash": "0" * 64}, "protocol_hash"),
    ({"experiment_id": "other"}, "experiment_id"),
    ({"resolves": ["forward_window_v2"]}, "unresolved"),
])
def test_execution_blocked_by_bad_approval(tmp_path, spec, change, msg) -> None:
    p = tmp_path / "a.json"
    p.write_bytes(canonical_bytes(_approval(spec, **change)))
    with pytest.raises(op.OOSExecutionBlocked, match=msg):
        op.assert_executable(spec, p, now=_after_seal())


def test_execution_blocked_before_seal_time_even_with_approval(tmp_path, spec) -> None:
    p = tmp_path / "a.json"
    p.write_bytes(canonical_bytes(_approval(spec)))
    with pytest.raises(op.OOSExecutionBlocked, match="earliest acquisition"):
        op.assert_executable(spec, p, now=datetime(2026, 12, 9, 21, 14, tzinfo=timezone.utc))  # 16:14 ET


def test_execution_allowed_only_with_valid_approval_after_seal(tmp_path, spec) -> None:
    p = tmp_path / "a.json"
    p.write_bytes(canonical_bytes(_approval(spec)))
    assert op.assert_executable(spec, p, now=_after_seal()) is True


def test_execution_blocked_if_strategy_code_changed(tmp_path, spec) -> None:
    drift = json.loads(json.dumps(spec))
    first = next(iter(drift["strategy"]["frozen_files_sha256_lf"]))
    drift["strategy"]["frozen_files_sha256_lf"][first] = "0" * 64
    drift["protocol_hash"] = op.protocol_hash(drift)
    p = tmp_path / "a.json"
    p.write_bytes(canonical_bytes(_approval(drift)))
    with pytest.raises(op.OOSExecutionBlocked, match="frozen file"):
        op.assert_executable(drift, p, now=_after_seal(), pinned_hash=drift["protocol_hash"])


# ---------------------------------------------------------------- 10 no modification after freeze

@pytest.mark.parametrize("path", [
    ("acceptance", "threshold_mean_net_r"), ("acceptance", "min_closed_trades"),
    ("temporal", "candidate_oos_window", "calendar_end"), ("execution", "fill"), ("protocol_version",),
])
def test_any_edit_changes_hash_and_fails_verification(tmp_path, spec, path) -> None:
    bad = json.loads(json.dumps(spec))
    node = bad
    for k in path[:-1]:
        node = node[k]
    node[path[-1]] = "EDITED"
    bad["protocol_hash"] = op.protocol_hash(bad)
    assert bad["protocol_hash"] != spec["protocol_hash"]
    p = tmp_path / "e.json"
    p.write_bytes(canonical_bytes(bad))
    with pytest.raises(op.OOSProtocolError):
        op.verify_frozen(p, op.FROZEN_PROTOCOL_HASH)


def test_non_canonical_file_rejected(tmp_path, spec) -> None:
    p = tmp_path / "n.json"
    p.write_text(json.dumps(spec, indent=1), encoding="utf-8")
    with pytest.raises(op.OOSProtocolError, match="canonical"):
        op.verify_frozen(p, spec["protocol_hash"])


# ---------------------------------------------------------------- metric and acceptance (frozen, existing thresholds)

def test_acceptance_reuses_existing_thresholds(spec) -> None:
    a = spec["acceptance"]
    assert a["threshold_mean_net_r"] == 0.05 and a["min_closed_trades"] == 30.0
    assert [r["label"] for r in a["rules"]] == ["INVALID", "INCONCLUSIVE", "PASS", "FAIL"]
    assert a["ci_role"] == "descriptive_only"
    srcs = " ".join(a["threshold_sources"])
    assert "next-open-entry-experiment-spec-2026-11-20.md" in srcs and "breakout-retest-baseline-spec-2026-11-19.md" in srcs
    m = spec["metrics"]["primary"]
    assert m["name"] == "mean_net_r" and m["cost_case"] == "NET"
    assert spec["metrics"]["ci"]["n_boot"] == 10000.0 and spec["metrics"]["ci"]["seed"] == "breakout-retest-oos-v1"


@pytest.mark.parametrize("n,mean,ok,label", [
    (30, 0.051, True, "PASS"), (30, 0.05, True, "FAIL"), (29, 0.9, True, "INCONCLUSIVE"),
    (0, None, True, "INCONCLUSIVE"), (40, 0.5, False, "INVALID"), (45, -0.2, True, "FAIL"),
])
def test_decide_follows_frozen_order(n, mean, ok, label) -> None:
    assert op.decide(n_closed_trades=n, mean_net_r=mean, integrity_ok=ok) == label


def test_power_note_is_precomputed_from_pre_boundary_rates_only(spec) -> None:
    p = spec["pre_registered_power_note"]
    assert p["source_segments"] == ["P1", "P2"]
    assert p["expected_closed_trades_P2_rate"] == pytest.approx(142 / 856 * 32)
    assert p["expected_closed_trades_P1_rate"] == pytest.approx(214 / 1762 * 32)
    assert p["most_likely_label"] == "INCONCLUSIVE"


def test_limitations_include_survivorship(spec) -> None:
    assert any("survivorship" in x.lower() for x in spec["limitations"])
    assert len(spec["anti_p_hacking"]) >= 10
