"""tests/test_loss_clustering_diagnostic.py: Loss Clustering Diagnostic v1 (spec docs/loss-clustering-diagnostic-v1-spec-2026-11-21.md)."""

from __future__ import annotations

import hashlib

import numpy as np
import pandas as pd
import pytest

import backtest.loss_clustering as lc


def _seq(net_r, *, start="2020-01-06", period="P1") -> pd.DataFrame:
    n = len(net_r)
    ts = pd.date_range(start, periods=n, freq="D", tz="UTC") + pd.Timedelta(hours=5)
    df = pd.DataFrame({"source_row": np.arange(n), "period": period, "symbol": "AAA",
                       "entry_ts": ts - pd.Timedelta(days=1), "exit_ts": ts,
                       "r": np.asarray(net_r, float), "net_r": np.asarray(net_r, float), "spy_regime": "BULLISH"})
    df["win"], df["loss"] = df["net_r"] > 0, df["net_r"] < 0
    return df[list(lc.SEQUENCE_COLUMNS)]


def test_loss_classification_zero_is_neither() -> None:
    s = _seq([0.5, -0.1, 0.0, -2.0])
    assert s["loss"].tolist() == [False, True, False, True]
    assert s["win"].tolist() == [True, False, False, False]
    assert lc.outcome_counts(s) == {"n_trades": 4, "n_wins": 1, "n_losses": 2, "n_zero": 1}


def test_zero_r_breaks_streak() -> None:
    assert lc.loss_runs([True, True, False, True]) == [2, 1]
    assert lc.loss_runs(_seq([-1, -1, 0, -1])["loss"]) == [2, 1]


def test_all_losses_is_one_maximal_run_s2_is_one() -> None:
    runs = lc.loss_runs([True, True, True, True, True, True])
    assert runs == [6]
    assert lc.s1(runs) == 6 and lc.s2(runs) == 1


@pytest.mark.parametrize("loss, runs", [
    ([], []),
    ([False, False], []),
    ([True], [1]),
    ([True, False, True, True], [1, 2]),
])
def test_loss_runs_edges(loss, runs) -> None:
    assert lc.loss_runs(loss) == runs
    assert lc.s1(lc.loss_runs(loss)) == (max(runs) if runs else 0)


def test_runs_5_4_5_gives_s2_two() -> None:
    loss = [True] * 5 + [False] + [True] * 4 + [False] + [True] * 5
    runs = lc.loss_runs(loss)
    assert runs == [5, 4, 5]
    assert lc.s2(runs) == 2 and lc.count_ge(runs, 3) == 3 and lc.count_ge(runs, 10) == 0


def test_streak_summary_distribution_mean_median() -> None:
    loss = [True, True, False, True, False, True, True, True, False, True]
    out = lc.streak_summary(loss)
    assert out["run_length_distribution"] == {"1": 2, "2": 1, "3": 1}
    assert out["longest"] == out["S1"] == 3
    assert out["mean_length"] == pytest.approx(7 / 4)
    assert out["median_length"] == pytest.approx(1.5)
    assert out["n_runs_ge3"] == 1 and out["S2"] == 0 and out["S3"] is None


def test_streak_summary_empty() -> None:
    out = lc.streak_summary([])
    assert out["n_trades"] == 0 and out["S1"] == 0 and out["S2"] == 0 and out["S3"] is None
    assert out["loss_rate"] is None and out["mean_length"] is None


@pytest.mark.parametrize("loss, expected", [
    ([True] * 19, None),                                   # n < 20 -> undefined
    ([True] * 20, 20),                                     # exactly one window
    ([False] * 20, 0),
    ([True] * 3 + [False] * 20 + [True] * 7, 7),           # best window holds the trailing 7
    ([True, False] * 15, 10),                               # alternating: every window has 10
])
def test_s3_rolling20_edges(loss, expected) -> None:
    assert lc.s3(loss) == expected


def test_rolling20_table_and_summary() -> None:
    net = [-1.0] * 10 + [2.0] * 15                          # n = 25 -> 6 windows
    roll = lc.rolling20(_seq(net))
    assert len(roll) == 6
    assert roll["losses"].tolist() == [10, 9, 8, 7, 6, 5]
    assert roll["mean_net_r"].iloc[0] == pytest.approx((-10 + 20) / 20)
    assert roll["win_rate"].iloc[0] == pytest.approx(0.5)
    summ = lc.rolling_summary(roll)
    assert summ["n_windows"] == 6 and summ["n_windows_negative"] == 0
    assert summ["worst_mean_net_r"] == pytest.approx(0.5)


def test_rolling_negative_window_run() -> None:
    net = [-1.0] * 22 + [5.0] * 3                          # windows 0..2 negative, 3..5 positive? check by hand below
    roll = lc.rolling20(_seq(net))
    neg = (roll["mean_net_r"] < 0).tolist()
    summ = lc.rolling_summary(roll)
    assert summ["n_windows_negative"] == sum(neg)
    longest = cur = 0
    for x in neg:
        cur = cur + 1 if x else 0
        longest = max(longest, cur)
    assert summ["longest_negative_window_run"] == longest


def test_rolling20_short_sequence_is_empty() -> None:
    roll = lc.rolling20(_seq([-1.0] * 19))
    assert len(roll) == 0
    assert lc.rolling_summary(roll) == {"n_windows": 0, "n_windows_negative": 0, "longest_negative_window_run": 0,
                                        "worst_mean_net_r": None, "worst_window_losses": None}


def test_seed_int_matches_frozen_formula() -> None:
    s = "loss-clustering-v1:P1:bernoulli"
    assert lc.seed_int(s) == int.from_bytes(hashlib.sha256(s.encode()).digest()[:8], "big")


def test_bernoulli_matrix_deterministic_and_seed_sensitive() -> None:
    a = lc.bernoulli_matrix(50, 0.5, "x", n_sim=200)
    b = lc.bernoulli_matrix(50, 0.5, "x", n_sim=200)
    c = lc.bernoulli_matrix(50, 0.5, "y", n_sim=200)
    assert a.shape == (200, 50) and a.dtype == bool
    assert np.array_equal(a, b) and not np.array_equal(a, c)
    assert not lc.bernoulli_matrix(10, 0.0, "x", n_sim=5).any()
    assert lc.bernoulli_matrix(10, 1.0, "x", n_sim=5).all()


def test_bernoulli_matrix_equals_frozen_draw() -> None:
    rng = np.random.default_rng(lc.seed_int("x"))
    assert np.array_equal(lc.bernoulli_matrix(30, 0.4, "x", n_sim=100), rng.random((100, 30)) < 0.4)


def test_netr_matrix_resamples_with_replacement_deterministically() -> None:
    v = np.array([-1.0, 0.0, 2.5])
    a = lc.netr_matrix(v, "z", n_sim=300)
    rng = np.random.default_rng(lc.seed_int("z"))
    assert np.array_equal(a, v[rng.integers(0, 3, size=(300, 3))])
    assert set(np.unique(a)) <= set(v)


def test_sim_streak_stats_equals_scalar_functions_row_by_row() -> None:
    m = lc.bernoulli_matrix(45, 0.55, "rowcheck", n_sim=200)
    st = lc.sim_streak_stats(m)
    for i in range(m.shape[0]):
        runs = lc.loss_runs(m[i])
        assert st["S1"][i] == lc.s1(runs)
        assert st["S2"][i] == lc.s2(runs)
        assert st["S3"][i] == lc.s3(m[i])
        assert st["n_runs_ge3"][i] == lc.count_ge(runs, 3)
        assert st["n_runs_ge10"][i] == lc.count_ge(runs, 10)


def test_sim_streak_stats_short_sequence_s3_none() -> None:
    st = lc.sim_streak_stats(np.ones((4, 10), dtype=bool))
    assert st["S3"] is None and st["S1"].tolist() == [10] * 4 and st["S2"].tolist() == [1] * 4


def test_worst_rolling_mean() -> None:
    v = np.array([[-1.0] * 20 + [1.0] * 5])
    assert lc.worst_rolling_mean(v)[0] == pytest.approx(-1.0)
    assert lc.worst_rolling_mean(np.zeros((2, 5))) is None


def test_tails_and_p_format() -> None:
    sims = np.array([1, 2, 3, 4])
    assert lc.upper_tail(sims, 5) == 0.0
    assert lc.upper_tail(sims, 0) == 1.0
    assert lc.upper_tail(sims, 3) == 0.5                    # ties count as >=
    assert lc.lower_tail(sims, 2) == 0.5
    assert lc.format_p(0.0) == "<1/20,000"
    assert lc.P_ZERO_TEXT == "<1/20,000"
    assert lc.format_p(0.05) == "0.05000"
    assert lc.format_p(None) == "n/a"


def test_summarize_quantiles() -> None:
    s = np.arange(101)
    assert lc.summarize(s) == {"median": 50.0, "q025": 2.5, "q975": 97.5}


def test_monthly_new_york_month_and_concentration() -> None:
    s = _seq([-1.0, -3.0, 2.0, -0.5, -0.5], start="2020-01-30")
    s.loc[0, "exit_ts"] = pd.Timestamp("2020-02-01 04:30", tz="UTC")       # NY = 2020-01-31 23:30 -> January
    s.loc[1, "exit_ts"] = pd.Timestamp("2020-03-01 05:00", tz="UTC")       # NY = 2020-03-01 00:00 -> March
    s.loc[2, "exit_ts"] = pd.Timestamp("2020-03-02 05:00", tz="UTC")
    s.loc[3, "exit_ts"] = pd.Timestamp("2020-04-02 04:00", tz="UTC")
    s.loc[4, "exit_ts"] = pd.Timestamp("2020-04-03 04:00", tz="UTC")
    mon = lc.monthly(s)
    assert mon["month"].tolist() == ["2020-01", "2020-03", "2020-04"]
    assert mon["loss_amount"].tolist() == [1.0, 3.0, 1.0]
    assert mon["trades"].tolist() == [1, 2, 2] and mon["losses"].tolist() == [1, 1, 2]
    c = lc.concentration(mon)
    assert c["total_loss_amount"] == pytest.approx(5.0)
    assert [m["month"] for m in c["top5_by_loss_amount"]] == ["2020-03", "2020-01", "2020-04"]  # tie -> month asc
    assert c["worst1_share_amount"] == pytest.approx(3 / 5)
    assert c["worst3_share_amount"] == pytest.approx(1.0)
    assert c["worst1_share_count"] == pytest.approx(1 / 4)
    assert c["worst3_share_count"] == pytest.approx(1.0)


def test_concentration_no_losses() -> None:
    c = lc.concentration(lc.monthly(_seq([1.0, 2.0])))
    assert c["total_loss_amount"] == 0.0 and c["worst1_share_amount"] is None and c["worst3_share_count"] is None


def _p(p1, p2):
    return {"P1": dict(zip(lc.PRIMARY, p1)), "P2": dict(zip(lc.PRIMARY, p2))}


@pytest.mark.parametrize("p1, p2, ok, label", [
    ((0.01, 0.02, 0.5), (0.0, 0.04, 0.9), True, "CLUSTERING_EVIDENCE_SUPPORTED"),
    ((0.01, 0.02, 0.03), (0.01, 0.5, 0.9), True, "WEAK_CLUSTERING_EVIDENCE"),       # 4 of 6, but 1/3 in P2
    ((0.5, 0.6, 0.7), (0.05, 0.9, 0.9), True, "WEAK_CLUSTERING_EVIDENCE"),          # boundary p == 0.05 counts
    ((0.5, 0.6, 0.7), (0.06, 0.9, 0.9), True, "NO_MEANINGFUL_CLUSTERING_EVIDENCE"),
    ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0), False, "INVALID_METHODOLOGY_OR_DATA"),
    ((0.01, 0.02, None), (0.01, 0.02, 0.9), True, "CLUSTERING_EVIDENCE_SUPPORTED"),  # None never counts
])
def test_decide(p1, p2, ok, label) -> None:
    assert lc.decide(_p(p1, p2), integrity_ok=ok) == label


def test_decide_rejects_truthy_non_bool_integrity() -> None:
    assert lc.decide(_p((0, 0, 0), (0, 0, 0)), integrity_ok=1) == "INVALID_METHODOLOGY_OR_DATA"


def test_all_true_literal_only() -> None:
    assert lc.all_true({"a": True, "b": {"c": True}})
    assert not lc.all_true({"a": True, "b": {"c": 1}})
    assert not lc.all_true({"a": None})
    assert not lc.all_true({})


import importlib.util
import json
import shutil
import socket
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("lcd", ROOT / "scripts" / "loss_clustering_diagnostic.py")
lcd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lcd)


def _hash_tree(p: Path) -> dict[str, str]:
    return {str(f.relative_to(p)): hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(p.rglob("*")) if f.is_file()}


def test_constants_frozen() -> None:
    assert lcd.SPEC_COMMIT == "dd6cc31"
    assert lcd.SPEC_PATH == "docs/loss-clustering-diagnostic-v1-spec-2026-11-21.md"
    assert lcd.N_SIM == lc.N_SIM == 20_000
    assert lcd.SEEDS == {p: {"bernoulli": f"loss-clustering-v1:{p}:bernoulli", "netr": f"loss-clustering-v1:{p}:netr"}
                         for p in ("P1", "P2")}
    assert lcd.PINNED_SHA256["P1/NET/trades.csv"] == "c9b9001313ec759f6887f76ef8be78e92ef543f0762b1ed1560d613ebec950c2"


def test_i1_sources_verify_and_tamper_fails(tmp_path) -> None:
    assert lc.all_true(lcd.verify_sources(ROOT))
    fake = tmp_path / lcd.SOURCE_RUN
    shutil.copytree(ROOT / lcd.SOURCE_RUN, fake)
    f = fake / "P2" / "NET" / "trades.csv"
    f.write_bytes(f.read_bytes() + b"\n")
    assert not lc.all_true(lcd.verify_sources(tmp_path))


def test_i2_frozen_paths_clean() -> None:
    assert lc.all_true(lcd.frozen_unchanged())


def test_i3_reconciliation_real_and_perturbed() -> None:
    seqs, metrics, _ = lcd.load_inputs(ROOT)
    for p in ("P1", "P2"):
        assert lc.all_true(lcd.reconcile(seqs[p], metrics[p])), p
    bad = seqs["P1"].copy()
    bad.loc[0, "net_r"] += 0.01
    assert not lc.all_true(lcd.reconcile(bad, metrics["P1"]))


def test_i4_order_real_and_shuffled() -> None:
    seqs, _, _ = lcd.load_inputs(ROOT)
    assert lcd.order_ok(seqs["P1"]) and lcd.order_ok(seqs["P2"])
    shuffled = seqs["P1"].iloc[::-1].reset_index(drop=True)
    shuffled["source_row"] = np.arange(len(shuffled))
    assert not lcd.order_ok(shuffled)


def test_i5_periods_real_and_cross_period_fails() -> None:
    seqs, _, _ = lcd.load_inputs(ROOT)
    assert lc.all_true(lcd.periods_ok(seqs))
    mixed = {"P1": pd.concat([seqs["P1"], seqs["P2"].head(1)], ignore_index=True), "P2": seqs["P2"]}
    assert not lc.all_true(lcd.periods_ok(mixed))


def test_i6_universe() -> None:
    _, _, cfg = lcd.load_inputs(ROOT)
    assert lcd.universe_ok(cfg) is True


def test_win_loss_and_regime_match_baseline_artifacts() -> None:
    seqs, metrics, _ = lcd.load_inputs(ROOT)
    for p in ("P1", "P2"):
        raw = pd.read_csv(ROOT / lcd.SOURCE_RUN / p / "NET" / "trades.csv")
        assert seqs[p]["net_r"].tolist() == raw["net_r"].astype(float).tolist()
        assert int(seqs[p]["win"].sum()) == metrics[p]["trades"]["n_net_wins"]
        assert lcd.regime_verbatim(seqs[p], ROOT / lcd.SOURCE_RUN / p / "NET" / "trades.csv")


def test_i7_no_network_blocks_creation_and_restores() -> None:
    before = (socket.socket.__init__, socket.socket.connect, socket.socket.connect_ex, socket.create_connection,
              socket.getaddrinfo)
    with lcd.no_network():
        with pytest.raises(lcd.NetworkBlocked):
            socket.socket()
        with pytest.raises(lcd.NetworkBlocked):
            socket.create_connection(("example.com", 80))
        with pytest.raises(lcd.NetworkBlocked):
            socket.getaddrinfo("example.com", 80)
    assert (socket.socket.__init__, socket.socket.connect, socket.socket.connect_ex, socket.create_connection,
            socket.getaddrinfo) == before
    s = socket.socket()
    s.close()


def test_i7_reads_and_checks_succeed_inside_block() -> None:
    with lcd.no_network():
        assert lc.all_true(lcd.verify_sources(ROOT))
        assert lc.all_true(lcd.frozen_unchanged())
        seqs, _, _ = lcd.load_inputs(ROOT)
        assert len(seqs["P1"]) > 0
        with pytest.raises(lcd.NetworkBlocked):
            socket.socket()


def test_run_executes_inside_block(tmp_path, monkeypatch) -> None:
    seen = []
    orig = lcd._run

    def spy(*a, **k):
        try:
            socket.socket()
            seen.append(False)
        except lcd.NetworkBlocked:
            seen.append(True)
        return orig(*a, **k)

    monkeypatch.setattr(lcd, "_run", spy)
    lcd.run(tmp_path, run_id="spy-run")
    assert seen == [True]


@pytest.fixture(scope="module")
def full_run(tmp_path_factory):
    out = tmp_path_factory.mktemp("lc")
    before = _hash_tree(ROOT / lcd.SOURCE_RUN)
    res = lcd.run(out, run_id="test-run")
    after = _hash_tree(ROOT / lcd.SOURCE_RUN)
    return out, res, before, after


def test_full_run_integrity_and_no_baseline_mutation(full_run) -> None:
    out, res, before, after = full_run
    assert before == after
    cfg = json.loads((out / "test-run" / "config.json").read_text(encoding="utf-8"))
    assert cfg["integrity_ok"] is True
    assert set(cfg["integrity"]) == {f"I{i}" for i in range(1, 9)}
    assert cfg["integrity"]["I7"]["socket_creation_blocked"] is True
    assert cfg["integrity"]["I8"]["byte_identical"] is True
    assert cfg["spec"] == {"path": lcd.SPEC_PATH, "commit": "dd6cc31",
                           "sha256_lf": lcd.lf_sha256(ROOT / lcd.SPEC_PATH)}
    assert cfg["contamination"] == list(lcd.CONTAMINATION)
    assert cfg["decision"] in lc.LABELS
    expected = {"sequence_P1.csv", "sequence_P2.csv", "rolling_P1.csv", "rolling_P2.csv", "monthly_P1.csv",
                "monthly_P2.csv", "streaks.json", "iid_benchmark.json", "comparison.json", "config.json", "report.md"}
    assert {f.name for f in (out / "test-run").iterdir()} == expected


def test_decision_reproducible_from_artifacts(full_run) -> None:
    out, _, _, _ = full_run
    cfg = json.loads((out / "test-run" / "config.json").read_text(encoding="utf-8"))
    comp = json.loads((out / "test-run" / "comparison.json").read_text(encoding="utf-8"))
    pvals = {p: {s: next(r["tail_share"] for r in comp[p] if r["statistic"] == s) for s in lc.PRIMARY}
             for p in ("P1", "P2")}
    assert lc.decide(pvals, integrity_ok=cfg["integrity_ok"]) == cfg["decision"]


def test_p_zero_text_in_artifacts(full_run) -> None:
    out, _, _, _ = full_run
    comp = json.loads((out / "test-run" / "comparison.json").read_text(encoding="utf-8"))
    for p in ("P1", "P2"):
        for r in comp[p]:
            if r["tail_share"] == 0:
                assert r["tail_share_text"] == "<1/20,000"


def test_second_full_run_byte_identical(full_run, tmp_path) -> None:
    out, _, _, _ = full_run
    lcd.run(tmp_path, run_id="test-run")
    a, b = out / "test-run", tmp_path / "test-run"
    assert sorted(f.name for f in a.iterdir()) == sorted(f.name for f in b.iterdir())
    for f in sorted(a.iterdir()):
        if f.name == "config.json":
            ca, cb = (json.loads(x.read_text(encoding="utf-8")) for x in (f, b / f.name))
            ca.pop("created_utc"), cb.pop("created_utc")
            assert ca == cb
        else:
            assert f.read_bytes() == (b / f.name).read_bytes(), f.name


def test_sequence_trace_maps_to_source_rows(full_run) -> None:
    out, _, _, _ = full_run
    for p in ("P1", "P2"):
        trace = pd.read_csv(out / "test-run" / f"sequence_{p}.csv")
        raw = pd.read_csv(ROOT / lcd.SOURCE_RUN / p / "NET" / "trades.csv")
        assert trace["source_row"].tolist() == list(range(len(raw)))
        assert trace["symbol"].tolist() == raw["symbol"].tolist()
        assert (trace["period"] == p).all()
