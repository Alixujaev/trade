"""tests/test_regime_forward_protocol.py: frozen forward regime-stratification protocol `breakout-retest-regime-forward-v1`.

Protocol freeze only: no market data is read; evaluation functions are exercised on synthetic data.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import socket

import numpy as np
import pandas as pd
import pytest

import backtest.regime_dependence as rd
import backtest.regime_forward_protocol as rf
from thesis.canonical import canonical_bytes

ROOT = Path(__file__).resolve().parent.parent
ARTIFACT = ROOT / "artifacts" / "designs" / "breakout-retest-regime-forward-v1.json"
GOV = ROOT / "artifacts" / "designs" / "breakout-retest-regime-forward-v1.governance.json"


def _raise(*_a, **_k):
    raise RuntimeError("blocked in test")


@pytest.fixture
def offline(monkeypatch):
    for n in ("connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, n, _raise)
    monkeypatch.setattr(socket, "create_connection", _raise)
    for reader in ("read_parquet", "read_csv", "read_feather", "read_pickle"):
        monkeypatch.setattr(pd, reader, _raise)


@pytest.fixture(scope="module")
def spec():
    return rf.generate()


def spy(closes, start="2027-01-04"):
    idx = pd.DatetimeIndex(pd.bdate_range(start, periods=len(closes)), tz="UTC") + pd.Timedelta(hours=5)
    return pd.Series(np.asarray(closes, dtype=float), index=idx)


# ---------------------------------------------------------------- freeze / hash / determinism

def test_generate_offline_and_deterministic(offline) -> None:
    assert rf.frozen_bytes(rf.generate()) == rf.frozen_bytes(rf.generate())


def test_artifact_matches_regeneration_and_pinned_hash(spec) -> None:
    assert ARTIFACT.read_bytes() == rf.frozen_bytes(spec)
    assert rf.verify_frozen(ARTIFACT, rf.FROZEN_PROTOCOL_HASH)["protocol_hash"] == spec["protocol_hash"]
    body = {k: v for k, v in spec.items() if k != "protocol_hash"}
    assert spec["protocol_hash"] == hashlib.sha256(canonical_bytes(body)).hexdigest()


@pytest.mark.parametrize("path", [("decision", "min_n_per_regime"), ("regime", "sma_slow"),
                                  ("window", "last_session"), ("decision", "rules")])
def test_any_edit_breaks_verification(tmp_path, spec, path) -> None:
    bad = json.loads(json.dumps(spec))
    node = bad
    for k in path[:-1]:
        node = node[k]
    node[path[-1]] = "EDITED"
    bad["protocol_hash"] = rf.protocol_hash(bad)
    p = tmp_path / "x.json"
    p.write_bytes(canonical_bytes(bad))
    with pytest.raises(rf.ProtocolError):
        rf.verify_frozen(p, rf.FROZEN_PROTOCOL_HASH)


def test_write_once(tmp_path) -> None:
    rf.write_frozen(tmp_path / "p.json")
    with pytest.raises(FileExistsError):
        rf.write_frozen(tmp_path / "p.json")


def test_frozen_content(spec) -> None:
    assert spec["regime"]["sma_fast"] == 50.0 and spec["regime"]["sma_slow"] == 200.0
    assert spec["regime"]["groups"] == ["BULLISH", "NON_BULLISH"]
    assert spec["decision"]["min_n_per_regime"] == 30.0
    assert spec["metrics"]["primary"]["name"] == "delta_mean_net_r_bullish_minus_non_bullish"
    assert spec["metrics"]["delta_ci"]["n_boot"] == 10000.0 and spec["metrics"]["delta_ci"]["seed"] == rf.DELTA_SEED
    w = spec["window"]
    assert (w["first_session"], w["last_session"], w["n_sessions"]) == ("2026-11-23", "2030-11-26", 1008.0)
    assert w["lookback_first_session"] == "2024-11-18" and w["lookback_sessions"] == 504.0
    assert spec["strategy"]["regime_filter_applied"] is False
    assert spec["regime"]["implementation_sha256_lf"] and spec["strategy"]["parameter_hash"]
    assert spec["regime"]["definition_hash"] == hashlib.sha256(canonical_bytes(spec["regime"]["definition"])).hexdigest()


def test_window_length_rule_uses_only_pre_existing_regime_frequency(spec) -> None:
    j = spec["window"]["length_justification"]
    assert j["pooled_non_bullish_rate"] == pytest.approx((72 + 13) / (1762 + 856))
    assert j["sessions_for_min_n"] == pytest.approx(30 / ((72 + 13) / (1762 + 856)))
    assert spec["window"]["n_sessions"] == 252 * np.ceil(j["sessions_for_min_n"] / 252)


# ---------------------------------------------------------------- regime label (reuses regime-dependence-v1)

def test_label_reuses_frozen_implementation_and_is_pre_entry_only() -> None:
    s = spy(np.linspace(100, 300, 260))
    t = s.index[-1]
    assert rf.group(rd.trend_label(s, t)["trend_regime"]) == "BULLISH"
    s2 = s.copy()
    s2.iloc[-1] = 1e-6                                     # the entry bar crashes: label unchanged
    s3 = pd.concat([s2, spy([1e-6] * 10, start="2028-06-01")])
    assert rd.trend_label(s2, t) == rd.trend_label(s, t) == rd.trend_label(s3, t)
    prior = s.iloc[:-1]
    lab = rd.trend_label(s, t)
    assert lab["sma50"] == pytest.approx(prior.iloc[-50:].mean()) and lab["sma200"] == pytest.approx(prior.iloc[-200:].mean())


@pytest.mark.parametrize("regime,group", [("BULLISH", "BULLISH"), ("NEUTRAL", "NON_BULLISH"),
                                          ("BEARISH", "NON_BULLISH"), ("UNLABELED", "UNLABELED")])
def test_group_mapping(regime, group) -> None:
    assert rf.group(regime) == group


def test_boundary_equal_values_are_non_bullish() -> None:
    flat = spy([100.0] * 260)
    assert rf.group(rd.trend_label(flat, flat.index[-1])["trend_regime"]) == "NON_BULLISH"
    short = spy(np.arange(1, 200, dtype=float))
    assert rf.group(rd.trend_label(short, short.index[-1])["trend_regime"]) == "UNLABELED"


# ---------------------------------------------------------------- sample gate and decision

@pytest.mark.parametrize("nb,nn,label", [(30, 30, "REGIME_DEPENDENCE_SUPPORTED"),
                                         (29, 30, "INCONCLUSIVE_INSUFFICIENT_REGIME_SAMPLE"),
                                         (30, 29, "INCONCLUSIVE_INSUFFICIENT_REGIME_SAMPLE"),
                                         (40, 0, "INCONCLUSIVE_INSUFFICIENT_REGIME_SAMPLE")])
def test_sample_gate(nb, nn, label) -> None:
    assert rf.decide(n_bullish=nb, n_non_bullish=nn, delta=0.3, delta_ci_lo=0.05, integrity_ok=True) == label


def test_decision_outcomes() -> None:
    kw = dict(n_bullish=50, n_non_bullish=40)
    assert rf.decide(**kw, delta=0.3, delta_ci_lo=0.01, integrity_ok=True) == "REGIME_DEPENDENCE_SUPPORTED"
    assert rf.decide(**kw, delta=0.3, delta_ci_lo=0.0, integrity_ok=True) == "REGIME_DEPENDENCE_NOT_SUPPORTED"
    assert rf.decide(**kw, delta=-0.2, delta_ci_lo=-0.5, integrity_ok=True) == "REGIME_DEPENDENCE_NOT_SUPPORTED"
    assert rf.decide(**kw, delta=0.3, delta_ci_lo=0.2, integrity_ok=False) == "INTEGRITY_FAILURE"


def test_delta_ci_contract() -> None:
    a, b = np.array([2.0, -1.0, 2.0, -1.0, 2.0]), np.array([-1.0, -1.0, 2.0, -1.0])
    lo, hi = rf.delta_ci(a, b, n_boot=300)
    rng = np.random.default_rng(int.from_bytes(hashlib.sha256(rf.DELTA_SEED.encode()).digest()[:8], "big"))
    ia = rng.integers(0, len(a), size=(300, len(a)))
    ib = rng.integers(0, len(b), size=(300, len(b)))
    d = a[ia].mean(axis=1) - b[ib].mean(axis=1)
    assert (lo, hi) == (float(np.quantile(d, 0.025)), float(np.quantile(d, 0.975)))


def _forward_trades(n_b, n_nb):
    rows, s = [], spy(np.r_[np.linspace(100, 300, 300), np.linspace(300, 150, 300)])
    for i in range(n_b):
        rows.append(("B", s.index[210 + i], 2.0 if i % 2 else -1.0))
    for i in range(n_nb):
        rows.append(("N", s.index[520 + i], -1.0 if i % 3 else 2.0))
    tr = pd.DataFrame(rows, columns=["symbol", "entry_ts", "net_r"])
    tr["exit_ts"] = tr["entry_ts"] + pd.Timedelta(days=2)
    return tr, s


def test_evaluate_is_reproducible_and_reconciles() -> None:
    tr, s = _forward_trades(40, 35)
    r1, r2 = rf.evaluate(tr, s, n_boot=500), rf.evaluate(tr.sample(frac=1.0, random_state=2), s, n_boot=500)
    assert rf.json_bytes(r1) == rf.json_bytes(r2)
    g = r1["groups"]
    assert g["BULLISH"]["n"] + g["NON_BULLISH"]["n"] + r1["n_unlabeled"] == len(tr)
    assert r1["delta"] == pytest.approx(g["BULLISH"]["mean"] - g["NON_BULLISH"]["mean"])
    assert set(g["BULLISH"]) >= {"n", "mean", "median", "p25", "p75", "win_rate", "loss_rate", "total", "ci_lo", "ci_hi"}
    assert r1["regime_frequency"]["BULLISH"] == pytest.approx(g["BULLISH"]["n"] / len(tr))
    assert "year_x_regime" in r1 and "cumulative" in r1


def test_unlabeled_trade_is_integrity_failure() -> None:
    tr, s = _forward_trades(40, 35)
    early = pd.DataFrame([("E", s.index[5], 1.0)], columns=["symbol", "entry_ts", "net_r"])
    early["exit_ts"] = early["entry_ts"] + pd.Timedelta(days=1)
    r = rf.evaluate(pd.concat([tr, early], ignore_index=True), s, n_boot=200)
    assert r["n_unlabeled"] == 1 and r["integrity"]["no_unlabeled_trades"] is False


# ---------------------------------------------------------------- governance / execution guard

def test_governance_artifact(spec) -> None:
    g = json.loads(GOV.read_text(encoding="utf-8"))
    assert g["protocol_hash"] == spec["protocol_hash"]
    assert g["status"] == "FROZEN_PENDING_FORWARD_DATA"
    assert g["earliest_acquisition"] == "2030-11-26T16:15:00 America/New_York"
    assert all(s["ends"] < "2030-11-26" for s in g["seals_checked"])


def test_execution_blocked_before_window_end(spec) -> None:
    with pytest.raises(rf.ExecutionBlocked, match="before"):
        rf.assert_executable(spec, now=datetime(2030, 11, 26, 21, 14, tzinfo=timezone.utc))
    assert rf.assert_executable(spec, now=datetime(2030, 11, 26, 21, 16, tzinfo=timezone.utc)) is True


def test_execution_blocked_if_frozen_code_changed(spec) -> None:
    bad = json.loads(json.dumps(spec))
    k = next(iter(bad["strategy"]["frozen_files_sha256_lf"]))
    bad["strategy"]["frozen_files_sha256_lf"][k] = "0" * 64
    bad["protocol_hash"] = rf.protocol_hash(bad)
    with pytest.raises(rf.ExecutionBlocked):
        rf.assert_executable(bad, now=datetime(2031, 1, 1, tzinfo=timezone.utc), pinned_hash=bad["protocol_hash"])


def test_result_write_once(tmp_path) -> None:
    rf.write_result(tmp_path / "r.json", {"a": 1})
    with pytest.raises(FileExistsError):
        rf.write_result(tmp_path / "r.json", {"a": 2})
