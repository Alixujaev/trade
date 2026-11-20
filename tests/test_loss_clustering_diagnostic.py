"""tests/test_loss_clustering_diagnostic.py: Loss Clustering Diagnostic v1 (spec docs/loss-clustering-diagnostic-v1-spec-2026-11-21.md)."""

from __future__ import annotations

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
