"""tests/test_breakout_retest_spec_v1.py: drift check for docs/specs/breakout-retest-strategy-v1.json.

The spec is a frozen contract. These tests compare it with the canonical code/config and with the frozen OOS
protocol; they never rewrite the spec. Any drift fails and requires an explicit, separately dated spec update.
Offline: sockets are blocked; no market data is read and the strategy is never run.
"""

from __future__ import annotations

import hashlib
import importlib
import inspect
import json
from pathlib import Path
import socket
import subprocess

import pytest

import backtest.oos_protocol as op
import backtest.regime_forward_protocol as rfp
from backtest.portfolio import PortfolioConfig
from backtest.v2.forward import lf_sha256
import config.settings as S
from config.day_universe import FROZEN_DAY_UNIVERSE
from thesis.canonical import canonical_bytes

ROOT = Path(__file__).resolve().parent.parent
SPEC_PATH = ROOT / "docs" / "specs" / "breakout-retest-strategy-v1.json"
MD_PATH = ROOT / "docs" / "specs" / "breakout-retest-strategy-v1.md"
OOS_PATH = ROOT / "artifacts" / "designs" / "breakout-retest-oos-v1.json"
OOS_HASH = "96a89af28d271f253d0c0e52fe9fe1b9e168b701177493fc0a7a1ec7a389ba7d"
RF_PATH = ROOT / "artifacts" / "designs" / "breakout-retest-regime-forward-v1.json"
RF_HASH = "dbd755e4e10dfec34e328682aef5daaf3882979082e2c0d9b51fbd89eb65fce0"
STATUS = "CONDITIONALLY_ACCEPTED_FOR_CONTINUED_VALIDATION"

REQUIRED_SECTIONS = (
    "spec_identity", "status", "strategy_identity", "implementation_provenance", "parameters",
    "signal_lifecycle", "confirmation", "entry", "stop", "target", "exit", "position_sizing",
    "portfolio_constraints", "risk_limits", "execution_assumptions", "costs", "data_contract",
    "no_lookahead_contract", "universe", "validation_evidence", "known_limitations",
    "open_implementation_items", "future_validation_gates", "frozen_provenance",
)

# keyword argument of generate_breakout_retest_signals -> config constant it defaults to
SIGNATURE_DEFAULTS = {
    "lookback": "SWING_LOOKBACK", "atr_period": "ATR_PERIOD", "volume_ma_period": "VOLUME_MA_PERIOD",
    "volume_ratio_min": "VOLUME_BREAKOUT_RATIO", "retest_tolerance_atr_mult": "RETEST_TOLERANCE_ATR_MULT",
    "retest_max_bars": "RETEST_MAX_BARS", "confirmation_max_bars": "CONFIRMATION_MAX_BARS",
    "sl_atr_mult": "BREAKOUT_SL_ATR_MULT", "stop_mode": "BREAKOUT_STOP_MODE",
    "tp_r_multiple": "BREAKOUT_TP_R_MULTIPLE", "min_rr": "MIN_BREAKOUT_RR",
}

FROZEN_ARTIFACT_PATHS = (
    "artifacts/designs", "artifacts/breakout_retest_baseline", "artifacts/next_open_experiment",
    "artifacts/concentration_robustness", "artifacts/portfolio_constraint_diagnostic",
    "artifacts/loss_clustering_overlap", "artifacts/loss_clustering_diagnostic", "artifacts/regime_dependence",
    "docs/breakout-retest-baseline-spec-2026-11-19.md", "docs/breakout-retest-baseline-report-2026-11-19.md",
)


def _blocked(*_a, **_k):
    raise RuntimeError("network blocked in test")


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    for name in ("connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, name, _blocked)
    monkeypatch.setattr(socket, "create_connection", _blocked)


def _canon(obj):
    return json.loads(canonical_bytes(obj))


@pytest.fixture(scope="module")
def spec() -> dict:
    return json.loads(SPEC_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def oos() -> dict:
    return json.loads(OOS_PATH.read_text(encoding="utf-8"))


# 1-2
def test_spec_parses_and_has_required_sections(spec):
    assert spec["schema_version"] == "breakout-retest-strategy-spec/1"
    assert spec["spec_identity"]["spec_id"] == "breakout-retest-strategy-v1"
    assert [s for s in REQUIRED_SECTIONS if s not in spec] == []


# 3
def test_canonical_function_exists_and_defaults_match(spec):
    ident = spec["strategy_identity"]
    assert (ident["module"], ident["function"]) == ("strategy.breakout_retest", "generate_breakout_retest_signals")
    fn = getattr(importlib.import_module(ident["module"]), ident["function"])
    assert callable(fn)
    params = inspect.signature(fn).parameters
    assert params["require_trend"].default is True
    hashed = spec["parameters"]["hashed"]
    for arg, const in SIGNATURE_DEFAULTS.items():
        assert _canon(params[arg].default) == hashed[const], arg


# 4-5
def test_canonical_entry_and_next_open(spec, oos):
    entry = spec["entry"]
    assert oos["execution"]["fill"] == "signal_bar_close"
    assert entry["canonical_entry"]["model"] == "SIGNAL_BAR_CLOSE"
    assert entry["canonical_entry"]["status"] == "CANONICAL"
    assert entry["canonical_entry"]["evidence_basis"] == "BASELINE_V1"
    assert entry["next_open"]["status"] == "NON_CANONICAL"
    assert entry["next_open"]["classification"] == "SEPARATELY_TESTED_EXECUTION_EXPERIMENT"
    assert entry["next_open"]["is_v1_variant"] is False
    assert entry["live_execution_gap"]["status"] == "OPEN"
    assert spec["confirmation"]["retest_bar_may_be_confirmation_bar"] is True


# 6-7
def test_status_and_oos_not_completed(spec):
    st = spec["status"]
    assert st["strategy_status"] == STATUS
    assert st["oos_status"] == "PAUSED"
    for flag in ("live_ready", "real_capital_ready", "blind_oos_completed", "forward_test_completed"):
        assert st[flag] is False, flag
    segments = spec["validation_evidence"]["baseline"]["segments"]
    assert set(segments) == {"P1", "P2"}
    assert all(seg["blind_oos"] is False for seg in segments.values())
    assert spec["future_validation_gates"]["status"] == "PAUSED"
    assert "blind out-of-sample performance" in spec["validation_evidence"]["not_validated"]


# 8
def test_parameters_match_config(spec, oos):
    hashed = spec["parameters"]["hashed"]
    assert hashed == _canon({p: getattr(S, p) for p in op.PARAMETERS})
    assert hashed == oos["strategy"]["parameters"]
    extra = spec["parameters"]["not_in_parameter_hash"]["values"]
    assert extra == {k: getattr(S, k) for k in extra}
    assert set(extra) == {"SR_CLUSTER_ATR_MULT", "SR_CLUSTER_PCT", "SR_MIN_TOUCHES", "SR_TOUCH_SATURATION"}
    cfg = PortfolioConfig()
    pc = spec["parameters"]["portfolio_config_defaults"]
    assert (cfg.initial_capital, cfg.risk_model, cfg.exit_mode, cfg.exit_model, cfg.one_position_per_symbol,
            cfg.interval) == (pc["initial_capital"], pc["risk_model"], pc["exit_mode"], pc["exit_model"],
                              pc["one_position_per_symbol"], pc["interval"])
    assert (cfg.risk_pct, cfg.max_concurrent_positions, cfg.max_portfolio_risk_pct) == (
        spec["risk_limits"]["risk_per_trade_pct_of_realized_equity"],
        spec["risk_limits"]["max_concurrent_positions"],
        spec["risk_limits"]["max_open_risk_pct_of_realized_equity"])
    net = spec["costs"]["cases"]["NET"]
    assert (net["commission_pct"], net["slippage_pct"]) == (S.BREAKOUT_COMMISSION_PCT, S.BREAKOUT_SLIPPAGE_PCT)


# 9
def test_parameter_hash_matches_frozen_protocol(spec, oos):
    recomputed = hashlib.sha256(canonical_bytes(spec["parameters"]["hashed"])).hexdigest()
    frozen = oos["strategy"]["parameter_hash"]
    assert recomputed == frozen == spec["strategy_identity"]["parameter_hash"] == spec["frozen_provenance"]["parameter_hash"]


# 10
def test_frozen_file_hashes_match_protocol_and_current_files(spec, oos):
    files = spec["frozen_provenance"]["frozen_files_sha256_lf"]
    assert len(files) == 14
    assert files == oos["strategy"]["frozen_files_sha256_lf"]
    assert set(files) == set(op.FROZEN_FILES)
    assert {p: lf_sha256(ROOT / p) for p in files} == files
    assert spec["strategy_identity"]["strategy_file_sha256_lf"] == files["strategy/breakout_retest.py"]
    assert spec["implementation_provenance"]["baseline_spec"] == oos["strategy"]["baseline_spec"]
    assert lf_sha256(ROOT / oos["strategy"]["baseline_spec"]["path"]) == spec["frozen_provenance"]["baseline_spec_sha256_lf"]


# 11
def test_universe_hash_matches_frozen_protocol(spec, oos):
    uni = spec["universe"]
    assert uni["tickers"] == list(FROZEN_DAY_UNIVERSE) == oos["universe"]["tickers"]
    assert uni["n"] == 25
    recomputed = hashlib.sha256(canonical_bytes(list(FROZEN_DAY_UNIVERSE))).hexdigest()
    assert recomputed == oos["universe"]["hash"] == uni["hash"] == spec["frozen_provenance"]["universe_hash"]


# 12
def test_network_is_blocked():
    with pytest.raises(RuntimeError, match="network blocked"):
        socket.create_connection(("example.com", 443), timeout=1)


# 13
def test_frozen_research_artifacts_unmodified(spec):
    assert op.verify_frozen(OOS_PATH, OOS_HASH)
    assert rfp.verify_frozen(RF_PATH, RF_HASH)
    assert spec["frozen_provenance"]["oos_protocol_hash"] == OOS_HASH
    status = subprocess.run(["git", "status", "--porcelain", "--", *FROZEN_ARTIFACT_PATHS], cwd=ROOT,
                            capture_output=True, text=True, check=True).stdout
    assert status.strip() == "", status


def test_markdown_companion_agrees_on_key_values(spec):
    md = MD_PATH.read_text(encoding="utf-8")
    for token in (STATUS, "SIGNAL_BAR_CLOSE", "NON_CANONICAL", "PAUSED", spec["strategy_identity"]["parameter_hash"],
                  spec["universe"]["hash"], spec["strategy_identity"]["strategy_file_sha256_lf"]):
        assert token in md, token
