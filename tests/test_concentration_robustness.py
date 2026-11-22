"""tests/test_concentration_robustness.py: concentration / outlier / parameter-sensitivity diagnostics (exploratory).

Synthetic trade frames and synthetic OHLCV only, plus read-only checks of pinned constants and baseline artifact
hashes. No test loads a snapshot or runs the real baseline.
"""

from __future__ import annotations

from datetime import date
import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import backtest.concentration_robustness as cr
from backtest.baseline_report import bootstrap_mean_ci
from backtest.v2.forward import lf_sha256
from strategy.breakout_retest import generate_breakout_retest_signals

ROOT = Path(__file__).resolve().parent.parent


def tr_frame(rows):
    """rows: (symbol, entry 'YYYY-MM-DD', net_r)."""
    df = pd.DataFrame(rows, columns=["symbol", "entry_ts", "net_r"])
    df["entry_ts"] = pd.to_datetime(df["entry_ts"], utc=True)
    df["exit_ts"] = df["entry_ts"] + pd.Timedelta(days=5)
    return df


T = tr_frame([("AAA", "2017-01-03", 2.0), ("AAA", "2017-02-03", -1.0), ("BBB", "2017-03-03", 2.0),
              ("BBB", "2018-01-03", -1.0), ("CCC", "2018-02-03", -1.0), ("CCC", "2018-03-03", 1.5),
              ("DDD", "2018-04-03", 0.5), ("DDD", "2019-01-03", -1.0)])


# ---------------------------------------------------------------- frozen grid (6)

def test_perturb_rule() -> None:
    assert cr.perturb(5) == (4, 6)          # 4.5 -> 5 (= baseline) -> 4; 5.5 -> 6
    assert cr.perturb(14) == (13, 15)
    assert cr.perturb(20) == (18, 22)
    assert cr.perturb(15) == (14, 17)       # 13.5 -> 14; 16.5 -> 17 (half up)
    assert cr.perturb(1.5) == (1.35, 1.65)
    assert cr.perturb(0.25) == (0.225, 0.275)
    assert cr.perturb(1.0) == (0.9, 1.1)


def test_grid_uses_exactly_frozen_values() -> None:
    import config.settings as S
    grid = cr.variant_grid()
    assert grid[0] == {"id": "baseline", "kwargs": {}}
    assert len(grid) == 1 + 2 * len(cr.PERTURBED_ARGS) == 21
    assert cr.PERTURBED_ARGS == {
        "lookback": "SWING_LOOKBACK", "atr_period": "ATR_PERIOD", "volume_ma_period": "VOLUME_MA_PERIOD",
        "volume_ratio_min": "VOLUME_BREAKOUT_RATIO", "retest_tolerance_atr_mult": "RETEST_TOLERANCE_ATR_MULT",
        "retest_max_bars": "RETEST_MAX_BARS", "confirmation_max_bars": "CONFIRMATION_MAX_BARS",
        "sl_atr_mult": "BREAKOUT_SL_ATR_MULT", "tp_r_multiple": "BREAKOUT_TP_R_MULTIPLE", "min_rr": "MIN_BREAKOUT_RR"}
    for v in grid[1:]:
        (arg, val), = v["kwargs"].items()
        base = getattr(S, cr.PERTURBED_ARGS[arg])
        lo, hi = cr.perturb(base)
        assert val == (lo if v["id"].endswith(":lower") else hi)
        assert v["baseline_value"] == base
    ids = [v["id"] for v in grid[1:]]
    assert ids == [f"{a}:{d}" for a in cr.PERTURBED_ARGS for d in ("lower", "upper")]


def test_perturbed_args_are_real_keyword_arguments_of_the_strategy() -> None:
    import inspect
    params = inspect.signature(generate_breakout_retest_signals).parameters
    for arg, setting in cr.PERTURBED_ARGS.items():
        import config.settings as S
        assert params[arg].default == getattr(S, setting)


# ---------------------------------------------------------------- stats helper

def test_stats_uses_baseline_bootstrap() -> None:
    x = T["net_r"].to_numpy()
    s = cr.stats(x)
    assert s["n"] == 8 and s["mean"] == pytest.approx(x.mean()) and s["total"] == pytest.approx(x.sum())
    assert (s["ci_lo"], s["ci_hi"]) == bootstrap_mean_ci(x)
    assert cr.stats(np.array([]))["mean"] is None


# ---------------------------------------------------------------- A ticker (1, 2)

def test_ticker_table_deterministic_and_correct() -> None:
    a = cr.ticker_table(T)
    assert a == cr.ticker_table(T.sample(frac=1.0, random_state=3))
    row = {r["symbol"]: r for r in a}
    assert row["AAA"]["n"] == 2 and row["AAA"]["total"] == 1.0 and row["AAA"]["net_win_rate"] == 0.5
    assert row["CCC"]["mean"] == pytest.approx(0.25)
    assert row["AAA"]["contribution_share"] == pytest.approx(1.0 / T.net_r.sum())
    assert [r["symbol"] for r in a] == ["AAA", "BBB", "CCC", "DDD"]


def test_remove_top_tickers_ranks_by_total() -> None:
    # totals: AAA 1.0, BBB 1.0, CCC 0.5, DDD -0.5 -> ranking AAA, BBB (tie by symbol), CCC
    r1 = cr.remove_top_tickers(T, 1)
    assert r1["removed"] == ["AAA"] and r1["n"] == 6
    r3 = cr.remove_top_tickers(T, 3)
    assert r3["removed"] == ["AAA", "BBB", "CCC"] and r3["mean"] == pytest.approx(-0.25)


def test_leave_one_out_ticker() -> None:
    loo = {r["left_out"]: r for r in cr.leave_one_out(T, "symbol")}
    rest = T[T.symbol != "DDD"].net_r.to_numpy()
    assert loo["DDD"]["mean"] == pytest.approx(rest.mean())
    assert (loo["DDD"]["ci_lo"], loo["DDD"]["ci_hi"]) == bootstrap_mean_ci(rest)
    assert loo["DDD"]["total"] == pytest.approx(rest.sum())


# ---------------------------------------------------------------- B time (3)

def test_period_tables() -> None:
    y = {r["period"]: r for r in cr.period_table(T, "year")}
    assert y["2017"]["n"] == 3 and y["2017"]["total"] == 3.0
    assert y["2018"]["total"] == pytest.approx(0.0) and y["2019"]["mean"] == -1.0
    m = {r["period"]: r for r in cr.period_table(T, "month")}
    assert m["2018-02"]["n"] == 1 and len(m) == 8
    loyo = {r["left_out"]: r for r in cr.leave_one_out(T, "year")}
    assert loyo["2017"]["mean"] == pytest.approx(T[T.entry_ts.dt.year != 2017].net_r.mean())
    conc = cr.concentration(cr.period_table(T, "year"), T.net_r.sum())
    assert conc["top_positive"]["period"] == "2017" and conc["top_positive"]["share_of_total"] == pytest.approx(1.5)
    assert conc["top_negative"]["period"] == "2019"


def test_rolling_and_episode() -> None:
    r = cr.rolling_summary(T, window=4)
    vals = [T.net_r.iloc[i:i + 4].mean() for i in range(5)]
    assert r["n_windows"] == 5 and r["min"] == pytest.approx(min(vals)) and r["max"] == pytest.approx(max(vals))
    assert r["share_windows_mean_gt_0"] == pytest.approx(sum(v > 0 for v in vals) / 5)
    assert cr.rolling_summary(T, window=100)["n_windows"] == 0
    ep = cr.episode(T, date(2017, 2, 1), date(2017, 3, 1))
    assert ep["inside"]["n"] == 1 and ep["outside"]["n"] == 7


# ---------------------------------------------------------------- C trades (4, 5)

def test_trade_contribution() -> None:
    c = cr.trade_contribution(T, ks=(1, 3))
    tot = T.net_r.sum()
    assert c["total"] == pytest.approx(tot)
    assert c["top_winners"]["1"]["sum"] == 2.0 and c["top_winners"]["3"]["sum"] == pytest.approx(5.5)
    assert c["top_winners"]["3"]["share_of_total"] == pytest.approx(5.5 / tot)
    assert c["bottom_losers"]["3"]["sum"] == -3.0
    rest = np.sort(T.net_r.to_numpy())[:-3]
    assert c["without_top_winners"]["3"]["mean"] == pytest.approx(rest.mean())
    assert (c["without_top_winners"]["3"]["ci_lo"], c["without_top_winners"]["3"]["ci_hi"]) == bootstrap_mean_ci(rest)
    assert c["median"] == pytest.approx(float(np.median(T.net_r)))


def test_trimmed_mean() -> None:
    x = pd.Series(np.arange(20, dtype=float))
    assert cr.trimmed_mean(x, 0.10) == pytest.approx(np.arange(2, 18).mean())


# ---------------------------------------------------------------- decision rule (pre-registered)

def _ok():
    return {"P1": {"mean_without_top3_tickers": 0.2, "min_leave_one_year_out_mean": 0.1, "mean_without_top5_winners": 0.2,
                   "min_variant_mean": 0.1, "n": 200},
            "P2": {"mean_without_top3_tickers": 0.2, "min_leave_one_year_out_mean": 0.1, "mean_without_top5_winners": 0.2,
                   "min_variant_mean": 0.1, "n": 140}}


def test_decide_support() -> None:
    assert cr.decide(_ok(), integrity_ok=True) == "ROBUSTNESS_SUPPORT"


@pytest.mark.parametrize("key,label", [("mean_without_top3_tickers", "CONCENTRATION_RISK"),
                                       ("min_leave_one_year_out_mean", "CONCENTRATION_RISK"),
                                       ("mean_without_top5_winners", "CONCENTRATION_RISK"),
                                       ("min_variant_mean", "PARAMETER_SENSITIVITY_RISK")])
def test_decide_single_family_flag(key, label) -> None:
    f = _ok()
    f["P2"][key] = 0.0                    # <= 0 flags; zero counts as gone
    assert cr.decide(f, integrity_ok=True) == label


def test_decide_mixed_and_inconclusive() -> None:
    f = _ok()
    f["P1"]["mean_without_top5_winners"] = -0.1
    f["P1"]["min_variant_mean"] = -0.1
    assert cr.decide(f, integrity_ok=True) == "MIXED_ROBUSTNESS"
    assert cr.decide(_ok(), integrity_ok=False) == "INCONCLUSIVE"
    g = _ok()
    g["P2"]["n"] = 29
    assert cr.decide(g, integrity_ok=True) == "INCONCLUSIVE"


# ---------------------------------------------------------------- no lookahead with perturbed kwargs (7)

_KW = dict(lookback=1, atr_period=3, volume_ma_period=3, volume_ratio_min=1.5, retest_tolerance_atr_mult=0.25,
           retest_max_bars=5, confirmation_max_bars=3, sl_atr_mult=1.0, stop_mode="structure", tp_r_multiple=2.0,
           min_rr=1.5, require_trend=False)
_ROWS = [(95, 98, 94, 96, 1000), (96, 100, 95, 97, 1000), (97, 96, 93, 94, 1000), (94, 100, 93, 96, 1000),
         (96, 96, 92, 93, 1000), (93, 100, 92, 95, 1000), (95, 95, 90, 92, 1000), (92, 99, 91, 98, 1000),
         (98, 105, 97, 104, 3000), (104, 106, 100, 101, 1000), (101, 108, 100.5, 107, 1000),
         (107, 109, 105, 108, 1000)]


@pytest.mark.parametrize("override", [{}, {"sl_atr_mult": 0.9}, {"tp_r_multiple": 2.2}, {"retest_max_bars": 4}])
def test_signals_with_perturbed_kwargs_are_truncation_invariant(override) -> None:
    df = pd.DataFrame(_ROWS, columns=["open", "high", "low", "close", "volume"],
                      index=pd.date_range("2024-01-01", periods=len(_ROWS), freq="D", tz="UTC"))
    kw = {**_KW, **override}
    full = generate_breakout_retest_signals(df, **kw)
    for k in range(len(df)):
        part = generate_breakout_retest_signals(df.iloc[:k], **kw)
        want = [s for s in full if s.entry_index_pos <= k - 1]
        assert [(s.entry_index_pos, s.stop_price, s.target_price) for s in part] == \
               [(s.entry_index_pos, s.stop_price, s.target_price) for s in want]


# ---------------------------------------------------------------- boundaries / artifacts / determinism (8, 9, 10)

def test_p1_p2_boundaries_unchanged() -> None:
    from backtest.baseline_data import BOUNDARY, PINS
    assert (PINS["P1"].entry_start, PINS["P1"].entry_end) == (date(2016, 1, 4), date(2022, 12, 30))
    assert (PINS["P2"].entry_start, PINS["P2"].entry_end) == (date(2023, 1, 3), date(2026, 6, 2))
    assert BOUNDARY == date(2026, 6, 2)


def test_baseline_artifacts_unchanged() -> None:
    spec = importlib.util.spec_from_file_location("pcd_pins", ROOT / "scripts" / "portfolio_constraint_diagnostic.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    base = ROOT / "artifacts" / "breakout_retest_baseline" / "baseline-v1_20261119T203338Z"
    for rel, h in m.BASELINE_PINNED_SHA256.items():
        assert lf_sha256(base / rel) == h, rel


def test_analyze_is_deterministic() -> None:
    a = cr.json_bytes(cr.analyze_trades(T, ticker_ks=(1, 3), trade_ks=(1, 3), rolling_window=4))
    b = cr.json_bytes(cr.analyze_trades(T.sample(frac=1.0, random_state=7), ticker_ks=(1, 3), trade_ks=(1, 3),
                                        rolling_window=4))
    assert a == b
