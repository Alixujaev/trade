# Loss Clustering Diagnostic v1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Test whether losses in the frozen V1 breakout-retest baseline trade sequences (P1, P2) cluster in time beyond
an iid Bernoulli null. The test runs entirely from existing baseline artifacts and ends in exactly one frozen decision
label.

**Architecture:**
- `backtest/loss_clustering.py`: pure, deterministic statistics (streaks, rolling-20, iid simulation, tails, monthly
  concentration, decision).
- `scripts/loss_clustering_diagnostic.py`: thin runner. It verifies the sources, runs the analysis twice under a
  socket block, writes the artifacts and records integrity I1–I8.
- Reuses the existing baseline utilities by import. Strategy, engine, portfolio and baseline files are not touched.

**Tech Stack:** Python 3.13, numpy 2.5.2, pandas 3.0.5, pytest. No network. No market data.

**Spec:** `docs/loss-clustering-diagnostic-v1-spec-2026-11-21.md`
- frozen at commit `dd6cc31` (`SPEC_COMMIT`);
- LF SHA-256 `7cebfd10cf20c02556aabf7b0b697ea21b139179b689fe787cdb9fa07e6e6eee`.
- The spec is the binding authority. Where this plan and the spec differ, the spec wins.

## Global Constraints

- Source data: only `artifacts/breakout_retest_baseline/baseline-v1_20261119T203338Z/P{1,2}/NET/trades.csv`, the
  NET `metrics.json` files and the run's `config.json`.
  - These files are read-only.
  - The strategy is not re-run.
  - No market data and no snapshots are read.
  - No network.
- Loss: `net_r < 0`; win: `net_r > 0`. `net_r == 0` is neither and breaks a losing streak.
- Sequence: one per period in source row order, which is exit order `(exit_ts, entry_ts, symbol)`. P1 and P2 are
  never mixed in a primary statistic. The combined P1→P2 view is descriptive only.
- Primary statistics (frozen):
  - S1 = longest losing streak;
  - S2 = number of maximal loss runs with length ≥ 5;
  - S3 = maximum losses in any rolling 20-trade window (`None` if n < 20).
- IID null:
  - n and p̂ = losses / n per period;
  - `N_SIM = 20_000` Bernoulli(p̂) sequences;
  - net-R resampling (with replacement) is descriptive only.
- `seed_int(s) = int.from_bytes(hashlib.sha256(s.encode()).digest()[:8], "big")` → `numpy.random.default_rng(seed_int)`.
  - Seeds: `"loss-clustering-v1:<P>:bernoulli"` and `"loss-clustering-v1:<P>:netr"`.
  - One draw call per stream per period.
- p = `#{sim ≥ obs} / N_SIM` (empirical upper tail). Threshold `p ≤ 0.05`. **p = 0 is displayed exactly as
  `<1/20,000`**; non-zero p is displayed as `f"{p:.5f}"`.
- Decision labels and evaluation order (frozen):
  - `INVALID_METHODOLOGY_OR_DATA`
  - `CLUSTERING_EVIDENCE_SUPPORTED` — ≥ 2 of S1–S3 with p ≤ 0.05 in P1 AND in P2
  - `WEAK_CLUSTERING_EVIDENCE` — ≥ 1 in P1 or P2
  - `NO_MEANINGFUL_CLUSTERING_EVIDENCE`
- No multiple-comparison correction. The report must not claim one.
- Monthly concentration:
  - month = year-month of `exit_ts` in `America/New_York`;
  - `loss_amount = Σ|net_r|` over the losing trades of the month;
  - worst-1 and worst-3 shares = largest and 3 largest `loss_amount` / total `loss_amount`;
  - count shares use the same ranked months;
  - tie-break: month ascending.
- Reconciliation tolerances: mean 1e-8, total 1e-6, bootstrap CI 1e-8. Counts and streaks are compared exactly.
- Serialization:
  - JSON: `json.dumps(sanitize(obj), indent=1, sort_keys=True, allow_nan=False) + "\n"`;
  - CSV: `to_csv(index=False, float_format="%.10g", lineterminator="\n")`;
  - files are written with `write_bytes`, LF only.
- Do NOT modify:
  - `strategy/`, `backtest/engine.py`, `portfolio.py`, `exits.py`, `metrics.py`;
  - `backtest/baseline_data.py`, `baseline_report.py`;
  - `scripts/breakout_retest_baseline.py`;
  - the next-open files;
  - `thesis/`;
  - `config/`;
  - any existing artifact, spec or report;
  - the user's pre-existing uncommitted files: `scripts/analyze_replay_experiment.py`,
    `thesis/experiment_analysis.py`, and untracked `artifacts/pilot_replay/`, `artifacts/replay_analysis/`,
    `scripts/analyze_date_clusters.py`, `scripts/sample_design_feasibility.py`,
    `tests/test_date_cluster_analysis.py`, `tests/test_experiment_breakdowns.py`, `thesis/date_cluster_analysis.py`.
- Testing:
  - Never run the whole pytest suite: legacy tests fetch live data (forward-data incident 2026-10-10).
  - Run only `tests/test_loss_clustering_diagnostic.py` plus `tests/test_baseline_report.py` and
    `tests/test_breakout_retest_baseline.py` as regression.
- Git: stage only named files. Commit trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Contamination (from spec §10, carried into config and report)

- Already public before this diagnostic:
  - P1 longest losing streak 26 (baseline report §3);
  - P2 longest losing streak 9 (next-open report table);
  - loss rates ≈ 0.53 (P1) and ≈ 0.49 (P2);
  - the SPY-regime breakdown (baseline report §2–§3);
  - the February–March 2020 episode.
- A rough iid longest-streak expectation is about 8 (P1) and 7 (P2). P1 S1 is therefore very likely to have
  p ≤ 0.05, and P2 is uncertain.

## File Change Matrix

| Path | Status | Responsibility |
|---|---|---|
| `backtest/loss_clustering.py` | NEW | pure primitives: load, runs, S1–S3, sim stats, RNG, tails, rolling, monthly, decision |
| `scripts/loss_clustering_diagnostic.py` | NEW | runner: I1–I8, analysis twice, serialization, artifacts, machine report |
| `tests/test_loss_clustering_diagnostic.py` | NEW | unit, integration and integrity tests |
| `artifacts/loss_clustering_diagnostic/loss-clustering-v1_<UTC>/` | NEW (T4) | run outputs |
| `docs/loss-clustering-diagnostic-v1-report-<date>.md` | NEW (T5) | 13-section interpreted report |
| `backtest/baseline_report.py` | REUSE | `streaks`, `bootstrap_mean_ci`, `sanitize` |
| `backtest/v2/forward.py` | REUSE | `lf_sha256` |
| `backtest/baseline_data.py` | REUSE | `PINS[seg].entry_start/entry_end` |
| `config/day_universe.py` | REUSE | `FROZEN_DAY_UNIVERSE` |
| `tests/conftest.py` | REUSE (unchanged) | session-wide network guard; the runner adds its own stronger block |
| everything listed in Global Constraints "Do NOT modify" | UNTOUCHED | — |

---

### Task 1: Statistical primitives (sequence, runs, S1–S3, rolling-20)

**Objective:** pure functions for loading a period sequence and computing observed streak and window statistics.

**Files:**
- Create: `backtest/loss_clustering.py`
- Test: `tests/test_loss_clustering_diagnostic.py`

**Interfaces — Produces:**
- `load_sequence(path: Path, period: str) -> pd.DataFrame` with columns `SEQUENCE_COLUMNS`.
- `loss_runs(loss) -> list[int]`
- `s1(runs) -> int`, `s2(runs) -> int`, `count_ge(runs, k) -> int`, `s3(loss, window=20) -> int | None`
- `streak_summary(loss) -> dict`, `outcome_counts(seq) -> dict`
- `rolling20(seq) -> pd.DataFrame`, `rolling_summary(roll) -> dict`
- constants `WINDOW = 20`, `NY = "America/New_York"`, `SEQUENCE_COLUMNS`

- [ ] **Step 1: Write the failing tests**

```python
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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/test_loss_clustering_diagnostic.py -q -p no:cacheprovider`
Expected: FAIL / collection error with `ModuleNotFoundError: No module named 'backtest.loss_clustering'`.

- [ ] **Step 3: Write the minimal implementation**

```python
"""backtest/loss_clustering.py: Loss Clustering Diagnostic v1 primitives.

Spec: docs/loss-clustering-diagnostic-v1-spec-2026-11-21.md (frozen at dd6cc31). Pure and deterministic: no network,
no market data, no file writes. Loss = net_r < 0; win = net_r > 0; net_r == 0 is neither and breaks a losing streak.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

WINDOW = 20
NY = "America/New_York"
SEQUENCE_COLUMNS = ("source_row", "period", "symbol", "entry_ts", "exit_ts", "r", "net_r", "win", "loss",
                    "spy_regime")


def load_sequence(path: Path, period: str) -> pd.DataFrame:
    """One period's trade sequence in SOURCE ROW ORDER (exit order); spy_regime read verbatim."""
    raw = pd.read_csv(path)
    seq = pd.DataFrame({
        "source_row": np.arange(len(raw), dtype=int),
        "period": period,
        "symbol": raw["symbol"].astype(str),
        "entry_ts": pd.to_datetime(raw["entry_ts"], utc=True),
        "exit_ts": pd.to_datetime(raw["exit_ts"], utc=True),
        "r": raw["r"].astype(float),
        "net_r": raw["net_r"].astype(float),
        "spy_regime": raw["spy_regime"].astype(str),
    })
    seq["win"] = seq["net_r"] > 0
    seq["loss"] = seq["net_r"] < 0
    return seq[list(SEQUENCE_COLUMNS)]


def outcome_counts(seq: pd.DataFrame) -> dict:
    return {"n_trades": int(len(seq)), "n_wins": int(seq["win"].sum()), "n_losses": int(seq["loss"].sum()),
            "n_zero": int((seq["net_r"] == 0).sum())}


def loss_runs(loss) -> list[int]:
    """Lengths of the maximal runs of consecutive True values, in order."""
    runs: list[int] = []
    cur = 0
    for x in np.asarray(loss, dtype=bool):
        if x:
            cur += 1
        elif cur:
            runs.append(cur)
            cur = 0
    if cur:
        runs.append(cur)
    return runs


def s1(runs: list[int]) -> int:
    return max(runs, default=0)


def count_ge(runs: list[int], k: int) -> int:
    return sum(1 for x in runs if x >= k)


def s2(runs: list[int]) -> int:
    return count_ge(runs, 5)


def s3(loss, window: int = WINDOW) -> int | None:
    a = np.asarray(loss, dtype=int)
    if len(a) < window:
        return None
    c = np.concatenate([[0], np.cumsum(a)])
    return int((c[window:] - c[:-window]).max())


def streak_summary(loss) -> dict:
    a = np.asarray(loss, dtype=bool)
    runs = loss_runs(a)
    n = len(a)
    return {
        "n_trades": n,
        "n_losses": int(a.sum()),
        "loss_rate": float(a.sum() / n) if n else None,
        "n_runs": len(runs),
        "run_length_distribution": {str(k): v for k, v in sorted(Counter(runs).items())},
        "longest": s1(runs),
        "mean_length": float(np.mean(runs)) if runs else None,
        "median_length": float(np.median(runs)) if runs else None,
        "n_runs_ge3": count_ge(runs, 3),
        "n_runs_ge5": count_ge(runs, 5),
        "n_runs_ge10": count_ge(runs, 10),
        "S1": s1(runs),
        "S2": s2(runs),
        "S3": s3(a),
    }


def rolling20(seq: pd.DataFrame, window: int = WINDOW) -> pd.DataFrame:
    """Every block of `window` consecutive trades: positions i..i+window-1 (n - window + 1 rows; empty if n < window)."""
    cols = ["window_start", "window_end", "first_exit_ts", "last_exit_ts", "losses", "win_rate", "mean_net_r"]
    n = len(seq)
    if n < window:
        return pd.DataFrame(columns=cols)
    loss = np.asarray(seq["loss"], dtype=int)
    win = np.asarray(seq["win"], dtype=int)
    net = np.asarray(seq["net_r"], dtype=float)
    cl, cw, cn = (np.concatenate([[0], np.cumsum(x)]) for x in (loss, win, net))
    starts = np.arange(n - window + 1)
    return pd.DataFrame({
        "window_start": starts,
        "window_end": starts + window - 1,
        "first_exit_ts": seq["exit_ts"].to_numpy()[starts],
        "last_exit_ts": seq["exit_ts"].to_numpy()[starts + window - 1],
        "losses": cl[window:] - cl[:-window],
        "win_rate": (cw[window:] - cw[:-window]) / window,
        "mean_net_r": (cn[window:] - cn[:-window]) / window,
    })


def rolling_summary(roll: pd.DataFrame) -> dict:
    if len(roll) == 0:
        return {"n_windows": 0, "n_windows_negative": 0, "longest_negative_window_run": 0,
                "worst_mean_net_r": None, "worst_window_losses": None}
    neg = (roll["mean_net_r"] < 0).to_numpy()
    return {
        "n_windows": int(len(roll)),
        "n_windows_negative": int(neg.sum()),
        "longest_negative_window_run": s1(loss_runs(neg)),
        "worst_mean_net_r": float(roll["mean_net_r"].min()),
        "worst_window_losses": int(roll["losses"].max()),
    }
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest tests/test_loss_clustering_diagnostic.py -q -p no:cacheprovider`
Expected: all Task 1 tests PASS.

- [ ] **Step 5: Commit**

```bash
git add backtest/loss_clustering.py tests/test_loss_clustering_diagnostic.py
git commit -m "loss-clustering-v1: sequence, streak and rolling-20 primitives" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

**Acceptance (T1):**
- `[True]*6` → one run, S2 = 1.
- `[5, 4, 5]` → S2 = 2.
- `net_r == 0` breaks runs.
- S3 returns `None` for n < 20 and is exact on the edge cases.
- The module imports nothing from `strategy/`, the engine or the portfolio.

---

### Task 2: RNG, iid simulation stats, tails, p formatting, monthly concentration, decision

**Objective:** a deterministic iid benchmark and every remaining pure function the runner needs.

**Files:**
- Modify: `backtest/loss_clustering.py` (append)
- Test: `tests/test_loss_clustering_diagnostic.py` (append)

**Interfaces — Consumes:** Task 1 functions. **Produces:**
- constants: `N_SIM = 20_000`, `ALPHA = 0.05`, `P_ZERO_TEXT = "<1/20,000"`, `PRIMARY = ("S1", "S2", "S3")`, `LABELS`
- `seed_int(s: str) -> int`
- `bernoulli_matrix(n: int, p: float, seed: str, n_sim: int = N_SIM) -> np.ndarray[bool]`
- `netr_matrix(values: np.ndarray, seed: str, n_sim: int = N_SIM) -> np.ndarray[float]`
- `sim_streak_stats(m) -> dict[str, np.ndarray | None]` with keys `S1, S2, S3, n_runs_ge3, n_runs_ge10`
- `worst_rolling_mean(v, window=20) -> np.ndarray | None` (one value per row)
- `upper_tail(sims, obs) -> float`, `lower_tail(sims, obs) -> float`, `summarize(sims) -> dict`, `format_p(p) -> str`
- `monthly(seq) -> pd.DataFrame`, `concentration(mon) -> dict`
- `decide(pvals: dict[str, dict[str, float | None]], *, integrity_ok) -> str`, `all_true(obj) -> bool`

- [ ] **Step 1: Write the failing tests (append)**

```python
import hashlib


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
```

- [ ] **Step 2: Run to verify they fail**

Run: `python -m pytest tests/test_loss_clustering_diagnostic.py -q -p no:cacheprovider`
Expected: the new tests FAIL with `AttributeError: module 'backtest.loss_clustering' has no attribute ...`; Task 1 tests still pass.

- [ ] **Step 3: Implement (append to `backtest/loss_clustering.py`)**

```python
import hashlib  # (move to the module's import block)

N_SIM = 20_000
ALPHA = 0.05
P_ZERO_TEXT = "<1/20,000"
PRIMARY = ("S1", "S2", "S3")
LABELS = ("INVALID_METHODOLOGY_OR_DATA", "CLUSTERING_EVIDENCE_SUPPORTED", "WEAK_CLUSTERING_EVIDENCE",
          "NO_MEANINGFUL_CLUSTERING_EVIDENCE")


def seed_int(s: str) -> int:
    return int.from_bytes(hashlib.sha256(s.encode()).digest()[:8], "big")


def bernoulli_matrix(n: int, p: float, seed: str, n_sim: int = N_SIM) -> np.ndarray:
    """(n_sim, n) bool; one rng.random call; True = loss."""
    return np.random.default_rng(seed_int(seed)).random((n_sim, n)) < p


def netr_matrix(values: np.ndarray, seed: str, n_sim: int = N_SIM) -> np.ndarray:
    v = np.asarray(values, dtype=float)
    return v[np.random.default_rng(seed_int(seed)).integers(0, len(v), size=(n_sim, len(v)))]


def sim_streak_stats(m: np.ndarray, window: int = WINDOW) -> dict:
    """Vectorised S1, S2, S3, n_runs_ge3, n_runs_ge10 per row (equal to the scalar functions, see tests)."""
    m = np.asarray(m, dtype=bool)
    n_sim, n = m.shape
    cur = np.zeros(n_sim, dtype=np.int64)
    longest = np.zeros(n_sim, dtype=np.int64)
    ge = {k: np.zeros(n_sim, dtype=np.int64) for k in (3, 5, 10)}
    for j in range(n):
        col = m[:, j]
        ended = (~col) & (cur > 0)
        for k in ge:
            ge[k] += ended & (cur >= k)
        cur = np.where(col, cur + 1, 0)
        longest = np.maximum(longest, cur)
    for k in ge:
        ge[k] += cur >= k                                   # runs that end at the last trade
    s3v = None
    if n >= window:
        c = np.concatenate([np.zeros((n_sim, 1), dtype=np.int64), np.cumsum(m, axis=1, dtype=np.int64)], axis=1)
        s3v = (c[:, window:] - c[:, :-window]).max(axis=1)
    return {"S1": longest, "S2": ge[5], "S3": s3v, "n_runs_ge3": ge[3], "n_runs_ge10": ge[10]}


def worst_rolling_mean(v: np.ndarray, window: int = WINDOW) -> np.ndarray | None:
    v = np.atleast_2d(np.asarray(v, dtype=float))
    if v.shape[1] < window:
        return None
    c = np.concatenate([np.zeros((v.shape[0], 1)), np.cumsum(v, axis=1)], axis=1)
    return (c[:, window:] - c[:, :-window]).min(axis=1) / window


def upper_tail(sims: np.ndarray, obs) -> float:
    return float(np.mean(np.asarray(sims) >= obs))


def lower_tail(sims: np.ndarray, obs) -> float:
    return float(np.mean(np.asarray(sims) <= obs))


def summarize(sims: np.ndarray) -> dict:
    s = np.asarray(sims, dtype=float)
    return {"median": float(np.quantile(s, 0.5)), "q025": float(np.quantile(s, 0.025)),
            "q975": float(np.quantile(s, 0.975))}


def format_p(p: float | None) -> str:
    if p is None:
        return "n/a"
    return P_ZERO_TEXT if p == 0 else f"{p:.5f}"


def monthly(seq: pd.DataFrame) -> pd.DataFrame:
    """Per calendar month of exit_ts in America/New_York; loss_amount = sum |net_r| over losing trades."""
    month = seq["exit_ts"].dt.tz_convert(NY).dt.strftime("%Y-%m")
    df = pd.DataFrame({"month": month, "loss": seq["loss"].to_numpy(), "win": seq["win"].to_numpy(),
                       "net_r": seq["net_r"].to_numpy()})
    df["loss_amount"] = np.where(df["loss"], df["net_r"].abs(), 0.0)
    g = df.groupby("month", sort=True)
    out = pd.DataFrame({"trades": g.size(), "wins": g["win"].sum(), "losses": g["loss"].sum(),
                        "net_r": g["net_r"].sum(), "loss_amount": g["loss_amount"].sum()}).reset_index()
    out["loss_rate"] = out["losses"] / out["trades"]
    return out[["month", "trades", "wins", "losses", "loss_rate", "net_r", "loss_amount"]].astype(
        {"trades": int, "wins": int, "losses": int})


def concentration(mon: pd.DataFrame) -> dict:
    total = float(mon["loss_amount"].sum()) if len(mon) else 0.0
    total_n = int(mon["losses"].sum()) if len(mon) else 0
    ranked = mon.sort_values(["loss_amount", "month"], ascending=[False, True], kind="mergesort")
    top5 = [{"month": r.month, "loss_amount": float(r.loss_amount), "losses": int(r.losses), "trades": int(r.trades),
             "net_r": float(r.net_r)} for r in ranked.head(5).itertuples()]
    share = (lambda a, b: float(a / b) if b else None)
    return {
        "total_loss_amount": total,
        "total_losses": total_n,
        "top5_by_loss_amount": top5,
        "worst1_share_amount": share(ranked["loss_amount"].head(1).sum(), total),
        "worst3_share_amount": share(ranked["loss_amount"].head(3).sum(), total),
        "worst1_share_count": share(ranked["losses"].head(1).sum(), total_n),
        "worst3_share_count": share(ranked["losses"].head(3).sum(), total_n),
    }


def decide(pvals: dict, *, integrity_ok) -> str:
    """Frozen rule, spec §2, evaluated in order."""
    if integrity_ok is not True:
        return LABELS[0]
    hits = {per: sum(1 for s in PRIMARY if pvals[per][s] is not None and pvals[per][s] <= ALPHA)
            for per in ("P1", "P2")}
    if hits["P1"] >= 2 and hits["P2"] >= 2:
        return LABELS[1]
    if hits["P1"] >= 1 or hits["P2"] >= 1:
        return LABELS[2]
    return LABELS[3]


def all_true(obj) -> bool:
    """True only if every leaf is literally True (non-empty containers)."""
    if isinstance(obj, dict):
        return bool(obj) and all(all_true(v) for v in obj.values())
    if isinstance(obj, (list, tuple)):
        return bool(obj) and all(all_true(v) for v in obj)
    return obj is True
```

- [ ] **Step 4: Run to verify they pass**

Run: `python -m pytest tests/test_loss_clustering_diagnostic.py -q -p no:cacheprovider`
Expected: all Task 1 and Task 2 tests PASS.

- [ ] **Step 5: Commit**

```bash
git add backtest/loss_clustering.py tests/test_loss_clustering_diagnostic.py
git commit -m "loss-clustering-v1: deterministic iid benchmark, tails, monthly concentration and frozen decision rule" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

**Acceptance (T2):**
- Seeds follow the frozen formula, and the draws equal a direct `default_rng` call.
- The vectorised stats equal the scalar functions on every row.
- `format_p(0) == "<1/20,000"`.
- `decide` handles all four labels, including the "4 of 6 but 1/3 in one period → WEAK" case and the
  p == 0.05 boundary.

---

### Task 3: Runner with integrity I1–I8 and integration tests

**Objective:** `scripts/loss_clustering_diagnostic.py`. It reads the pinned artifacts, runs all integrity checks,
runs the analysis twice under a socket block, writes the artifacts and makes the decision.

**Files:**
- Create: `scripts/loss_clustering_diagnostic.py`
- Test: `tests/test_loss_clustering_diagnostic.py` (append)

**Interfaces — Consumes:**
- Tasks 1–2;
- `backtest.baseline_report.{streaks, bootstrap_mean_ci, sanitize}`;
- `backtest.v2.forward.lf_sha256`;
- `backtest.baseline_data.PINS`;
- `config.day_universe.FROZEN_DAY_UNIVERSE`.

**Produces:**
- `verify_sources(root) -> dict`, `frozen_unchanged() -> dict`, `load_inputs(root) -> (seqs, metrics, src_cfg)`
- `reconcile(seq, metrics) -> dict`, `order_ok(seq) -> bool`, `periods_ok(seqs) -> dict`, `universe_ok(src_cfg) -> bool`
- `regime_verbatim(seq, path) -> bool`
- `NetworkBlocked`, `no_network()` (context manager)
- `analyze(seqs) -> (files: dict[str, bytes], pvals: dict, summary: dict)`
- `run(out_dir, *, run_id, root=ROOT) -> dict`

**Integrity mapping (spec §7, implemented exactly):**

| ID | Implementation | Test |
|---|---|---|
| I1 | `lf_sha256` of the 5 files == `PINNED_SHA256`; source `config.json` `run_id == "baseline-v1_20261119T203338Z"` and `spec.path == "docs/breakout-retest-baseline-spec-2026-11-19.md"` | real → all True; a copied tree with one byte changed → False |
| I2 | `git diff --quiet dd6cc31 -- <FROZEN_PATHS>` (includes the spec file) and `git ls-files --others --exclude-standard -- artifacts/breakout_retest_baseline` empty | real repo → True; baseline artifact bytes equal before and after `run()` |
| I3 | per period: `n == trades.n_trades`; `#(net_r>0) == trades.n_net_wins`; \|mean − `net_r.mean_r`\| ≤ 1e-8; \|sum − `net_r.total_r`\| ≤ 1e-6; `streaks(seq.r) == metrics.streaks`; both CI ends within 1e-8 of `bootstrap_mean_ci(net_r)` | real P1/P2 → all True; a perturbed `net_r` → False |
| I4 | stable sort by `(exit_ts, entry_ts, symbol)` returns `source_row == arange(n)` | real → True; shuffled → False |
| I5 | each `entry_ts` NY date in `[PINS[p].entry_start, PINS[p].entry_end]`; `exit_ts >= entry_ts`; `(symbol, entry_ts)` sets of P1 and P2 disjoint | real → True; a P2 row relabelled P1 → False |
| I6 | source `config.json["universe"] == list(FROZEN_DAY_UNIVERSE)` and length 25 | real → True |
| I7 | `regime_verbatim` (sequence `spy_regime` == raw CSV column as str) AND `analyze` run inside `no_network()`, which replaces `socket.socket.__init__`, `socket.socket.connect`, `socket.socket.connect_ex`, `socket.create_connection` and `socket.getaddrinfo` with a raiser and restores them on exit; the runner records `socket_creation_blocked` by attempting `socket.socket()` inside the block and requiring `NetworkBlocked` | inside: `socket.socket()` and `create_connection` raise; after: restored; full run succeeds |
| I8 | `analyze` executed twice → each output set (analysis files + `config_core.json` bytes = config without `created_utc` and without I8 + `report_core.md`) written to `run_dir` and to `TemporaryDirectory()/run_id`; identical sorted file lists and `filecmp.cmp(shallow=False)` for every file; decisions equal | full run twice in `tmp_path` → identical outputs except `config.json:created_utc` |

`integrity_ok = all_true({"I1": ..., ..., "I8": ...})`. Every leaf must be a literal bool.

- [ ] **Step 1: Write the failing tests (append)**

```python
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
    before = (socket.socket.__init__, socket.socket.connect, socket.create_connection, socket.getaddrinfo)
    with lcd.no_network():
        with pytest.raises(lcd.NetworkBlocked):
            socket.socket()
        with pytest.raises(lcd.NetworkBlocked):
            socket.create_connection(("example.com", 80))
        with pytest.raises(lcd.NetworkBlocked):
            socket.getaddrinfo("example.com", 80)
    assert (socket.socket.__init__, socket.socket.connect, socket.create_connection, socket.getaddrinfo) == before
    s = socket.socket()
    s.close()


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
```

- [ ] **Step 2: Run to verify they fail**

Run: `python -m pytest tests/test_loss_clustering_diagnostic.py -q -p no:cacheprovider`
Expected: collection error `FileNotFoundError` / `No such file ... scripts/loss_clustering_diagnostic.py`.

- [ ] **Step 3: Implement `scripts/loss_clustering_diagnostic.py`**

```python
"""scripts/loss_clustering_diagnostic.py: Loss Clustering Diagnostic v1 runner.

Spec docs/loss-clustering-diagnostic-v1-spec-2026-11-21.md (frozen at dd6cc31). Reads ONLY the pinned V1
breakout-retest baseline artifacts; no strategy re-run, no market data, no network (socket creation blocked during the
analysis). Runs the analysis twice and requires byte-identical outputs (I8).

Usage:
    python scripts/loss_clustering_diagnostic.py [--out artifacts/loss_clustering_diagnostic] [--run-id ID]
"""

from __future__ import annotations

import argparse
import contextlib
from datetime import datetime, timezone
import filecmp
import json
from pathlib import Path
import platform
import socket
import subprocess
import sys
import tempfile

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import backtest.loss_clustering as lc  # noqa: E402
from backtest.baseline_data import PINS  # noqa: E402
from backtest.baseline_report import bootstrap_mean_ci, sanitize, streaks  # noqa: E402
from backtest.v2.forward import lf_sha256  # noqa: E402
from config.day_universe import FROZEN_DAY_UNIVERSE  # noqa: E402

EXPERIMENT_ID = "loss-clustering-v1"
SPEC_PATH = "docs/loss-clustering-diagnostic-v1-spec-2026-11-21.md"
SPEC_COMMIT = "dd6cc31"
SOURCE_RUN = "artifacts/breakout_retest_baseline/baseline-v1_20261119T203338Z"
SOURCE_RUN_ID = "baseline-v1_20261119T203338Z"
BASELINE_SPEC_PATH = "docs/breakout-retest-baseline-spec-2026-11-19.md"
PERIODS = ("P1", "P2")
N_SIM = lc.N_SIM
PINNED_SHA256 = {
    "P1/NET/trades.csv": "c9b9001313ec759f6887f76ef8be78e92ef543f0762b1ed1560d613ebec950c2",
    "P1/NET/metrics.json": "c2f837255aff4990d3cae41ed8f03ab63a203e3e2d6e36549d948fd60f6abe61",
    "P2/NET/trades.csv": "3f53b87397b89b603e20abb4e0c08b1b99278708f27af9f269219f5fa1fd8b04",
    "P2/NET/metrics.json": "dcd74aeabf6075d1d7332f681c9062f2587a2b0b94432727a5c55cb74b35223e",
    "config.json": "5919e81987182c7f540f6561341e1645d88550100d2842335780fd5555a65bc9",
}
FROZEN_PATHS = (
    "artifacts/breakout_retest_baseline", "strategy", "backtest/engine.py", "backtest/portfolio.py",
    "backtest/exits.py", "backtest/metrics.py", "backtest/baseline_data.py", "backtest/baseline_report.py",
    "scripts/breakout_retest_baseline.py", "config", SPEC_PATH,
)
SEEDS = {p: {"bernoulli": f"{EXPERIMENT_ID}:{p}:bernoulli", "netr": f"{EXPERIMENT_ID}:{p}:netr"} for p in PERIODS}
CONTAMINATION = (
    "P1 longest losing streak 26 was public before this diagnostic (baseline report section 3).",
    "P2 longest losing streak 9 was public before this diagnostic (next-open report table).",
    "Loss rates of about 0.53 (P1) and 0.49 (P2) follow from the published win rates.",
    "The SPY-regime breakdown and the February-March 2020 episode are prior baseline evidence (baseline report sections 2-3).",
    "A rough iid longest-streak expectation was about 8 (P1) and 7 (P2): P1 S1 was very likely to have p <= 0.05; P2 was uncertain.",
)
DESCRIPTIVE_UPPER = ("n_runs_ge3", "n_runs_ge10")


class NetworkBlocked(RuntimeError):
    pass


def _raise(*_a, **_k):
    raise NetworkBlocked("network disabled during the loss-clustering analysis (spec I7)")


@contextlib.contextmanager
def no_network():
    saved = (socket.socket.__init__, socket.socket.connect, socket.socket.connect_ex, socket.create_connection,
             socket.getaddrinfo)
    socket.socket.__init__ = _raise
    socket.socket.connect = _raise
    socket.socket.connect_ex = _raise
    socket.create_connection = _raise
    socket.getaddrinfo = _raise
    try:
        yield
    finally:
        (socket.socket.__init__, socket.socket.connect, socket.socket.connect_ex, socket.create_connection,
         socket.getaddrinfo) = saved


def _json(obj) -> bytes:
    return (json.dumps(sanitize(obj), indent=1, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def _csv(df: pd.DataFrame) -> bytes:
    return df.to_csv(index=False, float_format="%.10g", lineterminator="\n").encode("utf-8")


def _git_ok(*args: str) -> bool:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True).returncode == 0


def _git_out(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


def verify_sources(root: Path = ROOT) -> dict:
    base = Path(root) / SOURCE_RUN
    out = {"sha256": {rel: lf_sha256(base / rel) == h for rel, h in PINNED_SHA256.items()}}
    cfg = json.loads((base / "config.json").read_text(encoding="utf-8"))
    out["config_run_id"] = cfg.get("run_id") == SOURCE_RUN_ID
    out["config_spec_path"] = cfg.get("spec", {}).get("path") == BASELINE_SPEC_PATH
    return out


def frozen_unchanged() -> dict:
    return {
        "git_diff_clean_since_spec": _git_ok("diff", "--quiet", SPEC_COMMIT, "--", *FROZEN_PATHS),
        "no_untracked_baseline_artifacts":
            _git_out("ls-files", "--others", "--exclude-standard", "--", "artifacts/breakout_retest_baseline") == "",
    }


def load_inputs(root: Path = ROOT):
    base = Path(root) / SOURCE_RUN
    seqs = {p: lc.load_sequence(base / p / "NET" / "trades.csv", p) for p in PERIODS}
    metrics = {p: json.loads((base / p / "NET" / "metrics.json").read_text(encoding="utf-8")) for p in PERIODS}
    src_cfg = json.loads((base / "config.json").read_text(encoding="utf-8"))
    return seqs, metrics, src_cfg


def reconcile(seq: pd.DataFrame, m: dict) -> dict:
    net = seq["net_r"].to_numpy(dtype=float)
    lo, hi = bootstrap_mean_ci(net)
    ci = m["net_r"]["mean_r_ci95"]
    return {
        "n_trades": len(seq) == m["trades"]["n_trades"],
        "n_net_wins": int((net > 0).sum()) == m["trades"]["n_net_wins"],
        "mean_net_r": abs(float(net.mean()) - m["net_r"]["mean_r"]) <= 1e-8,
        "total_net_r": abs(float(net.sum()) - m["net_r"]["total_r"]) <= 1e-6,
        "gross_streaks": streaks(seq["r"]) == m["streaks"],
        "mean_net_r_ci95": abs(lo - ci[0]) <= 1e-8 and abs(hi - ci[1]) <= 1e-8,
    }


def order_ok(seq: pd.DataFrame) -> bool:
    s = seq.sort_values(["exit_ts", "entry_ts", "symbol"], kind="mergesort")
    return bool((s["source_row"].to_numpy() == np.arange(len(seq))).all())


def periods_ok(seqs: dict) -> dict:
    out = {}
    for p in PERIODS:
        d = seqs[p]["entry_ts"].dt.tz_convert(lc.NY).dt.date
        out[f"{p}_entries_inside_window"] = bool(((d >= PINS[p].entry_start) & (d <= PINS[p].entry_end)).all())
        out[f"{p}_exit_not_before_entry"] = bool((seqs[p]["exit_ts"] >= seqs[p]["entry_ts"]).all())
    keys = {p: set(zip(seqs[p]["symbol"], seqs[p]["entry_ts"])) for p in PERIODS}
    out["no_trade_in_both_periods"] = not (keys["P1"] & keys["P2"])
    return out


def universe_ok(src_cfg: dict) -> bool:
    return src_cfg.get("universe") == list(FROZEN_DAY_UNIVERSE) and len(FROZEN_DAY_UNIVERSE) == 25


def regime_verbatim(seq: pd.DataFrame, path: Path) -> bool:
    return seq["spy_regime"].tolist() == pd.read_csv(path)["spy_regime"].astype(str).tolist()


def _row(stat: str, obs, sims, *, primary: bool, tail: str) -> dict:
    if sims is None or obs is None:
        return {"statistic": stat, "primary": primary, "observed": obs, "iid_median": None, "iid_q025": None,
                "iid_q975": None, "tail": tail, "tail_share": None, "tail_share_text": lc.format_p(None),
                "p_le_0_05": False if primary else None}
    share = lc.upper_tail(sims, obs) if tail == "upper" else lc.lower_tail(sims, obs)
    q = lc.summarize(sims)
    return {"statistic": stat, "primary": primary, "observed": obs, "iid_median": q["median"], "iid_q025": q["q025"],
            "iid_q975": q["q975"], "tail": tail, "tail_share": share, "tail_share_text": lc.format_p(share),
            "p_le_0_05": (share <= lc.ALPHA) if primary else None}


def analyze(seqs: dict) -> tuple[dict, dict, dict]:
    files: dict[str, bytes] = {}
    streak_out, iid_out, comp, pvals = {}, {}, {}, {}
    for p in PERIODS:
        seq = seqs[p]
        obs = lc.streak_summary(seq["loss"])
        counts = lc.outcome_counts(seq)
        roll = lc.rolling20(seq)
        mon = lc.monthly(seq)
        n, p_hat = counts["n_trades"], counts["n_losses"] / counts["n_trades"]
        sims = lc.sim_streak_stats(lc.bernoulli_matrix(n, p_hat, SEEDS[p]["bernoulli"], N_SIM))
        net_sims = lc.worst_rolling_mean(lc.netr_matrix(seq["net_r"].to_numpy(), SEEDS[p]["netr"], N_SIM))
        obs_worst = lc.rolling_summary(roll)["worst_mean_net_r"]
        rows = [_row(s, obs[s], sims[s], primary=True, tail="upper") for s in lc.PRIMARY]
        rows += [_row(s, obs[s], sims[s], primary=False, tail="upper") for s in DESCRIPTIVE_UPPER]
        rows.append(_row("worst_rolling20_mean_net_r", obs_worst, net_sims, primary=False, tail="lower"))
        comp[p] = rows
        pvals[p] = {r["statistic"]: r["tail_share"] for r in rows if r["primary"]}
        lo, hi = bootstrap_mean_ci(seq["net_r"].to_numpy(dtype=float))
        streak_out[p] = {**counts, **obs, "mean_net_r": float(seq["net_r"].mean()), "mean_net_r_ci95": [lo, hi],
                         "n_tickers_with_trades": int(seq["symbol"].nunique()),
                         "rolling20": lc.rolling_summary(roll), "monthly_concentration": lc.concentration(mon),
                         "losses_by_spy_regime_PREVIOUSLY_DISCLOSED":
                             {str(k): int(v) for k, v in sorted(seq.loc[seq["loss"], "spy_regime"].value_counts().items())}}
        iid_out[p] = {"n": n, "p_hat": p_hat, "n_sim": N_SIM, "seeds": SEEDS[p],
                      "stats": {s: (lc.summarize(sims[s]) if sims[s] is not None else None)
                                for s in (*lc.PRIMARY, *DESCRIPTIVE_UPPER)},
                      "worst_rolling20_mean_net_r": lc.summarize(net_sims) if net_sims is not None else None}
        files[f"sequence_{p}.csv"] = _csv(seq)
        files[f"rolling_{p}.csv"] = _csv(roll)
        files[f"monthly_{p}.csv"] = _csv(mon)
    combined = pd.concat([seqs["P1"], seqs["P2"]], ignore_index=True)
    streak_out["combined_descriptive"] = {**lc.outcome_counts(combined), **lc.streak_summary(combined["loss"]),
                                          "rolling20": lc.rolling_summary(lc.rolling20(combined)),
                                          "note": "P1 followed by P2; descriptive only, no p-value, not used in the decision"}
    files["streaks.json"] = _json(streak_out)
    files["iid_benchmark.json"] = _json(iid_out)
    files["comparison.json"] = _json(comp)
    return files, pvals, {"streaks": streak_out, "comparison": comp}


def _config(run_id: str, integrity: dict, pvals: dict, decision: str, *, created_utc: str | None) -> dict:
    cfg = {
        "run_id": run_id,
        "experiment": EXPERIMENT_ID,
        "spec": {"path": SPEC_PATH, "commit": SPEC_COMMIT, "sha256_lf": lf_sha256(ROOT / SPEC_PATH)},
        "source": {"run": SOURCE_RUN, "pinned_sha256_lf": PINNED_SHA256},
        "git_commit": _git_out("rev-parse", "HEAD"),
        "n_sim": N_SIM, "seeds": SEEDS, "alpha": lc.ALPHA, "window": lc.WINDOW, "p_zero_text": lc.P_ZERO_TEXT,
        "loss_definition": "net_r < 0 (net_r == 0 is neither and breaks a streak)",
        "order": "source row order = exit order (exit_ts, entry_ts, symbol)",
        "environment": {"python": platform.python_version(), "numpy": np.__version__, "pandas": pd.__version__},
        "contamination": list(CONTAMINATION),
        "integrity": integrity,
        "integrity_ok": lc.all_true(integrity),
        "p_values": pvals,
        "decision": decision,
    }
    if created_utc is not None:
        cfg["created_utc"] = created_utc
    return cfg


def _report_md(run_id: str, summary: dict, pvals: dict, decision: str) -> bytes:
    L = [f"# Loss Clustering Diagnostic v1 run `{run_id}`", "",
         f"Spec `{SPEC_PATH}` (commit `{SPEC_COMMIT}`). Machine summary; the interpreted report is "
         "`docs/loss-clustering-diagnostic-v1-report-<date>.md`.", "",
         f"**Frozen decision: `{decision}`**", "",
         "| Period | Statistic | Observed | IID median | IID 95% | Tail share | p <= 0.05 |", "|---|---|---|---|---|---|---|"]
    for p in PERIODS:
        for r in summary["comparison"][p]:
            ci = "—" if r["iid_q025"] is None else f"[{r['iid_q025']:.4g}, {r['iid_q975']:.4g}]"
            med = "—" if r["iid_median"] is None else f"{r['iid_median']:.4g}"
            flag = "—" if r["p_le_0_05"] is None else ("yes" if r["p_le_0_05"] else "no")
            L.append(f"| {p} | {r['statistic']}{' (primary)' if r['primary'] else ''} | {r['observed']} | {med} | {ci} "
                     f"| {r['tail_share_text']} | {flag} |")
    return ("\n".join(L) + "\n").encode("utf-8")


def _write(d: Path, files: dict[str, bytes]) -> None:
    d.mkdir(parents=True, exist_ok=False)
    for name, data in sorted(files.items()):
        (d / name).write_bytes(data)


def _guarded_analyze(seqs: dict):
    """analyze() inside the socket block; records that socket creation really raised (I7)."""
    with no_network():
        try:
            socket.socket()
            blocked = False
        except NetworkBlocked:
            blocked = True
        files, pvals, summary = analyze(seqs)
    summary["socket_creation_blocked"] = blocked
    return files, pvals, summary


def _one_pass(root: Path, run_id: str, pre_integrity: dict) -> tuple[dict, dict, dict, str]:
    """One independent pass: fresh read of the sources, guarded analysis, core config and core report bytes."""
    seqs, _, _ = load_inputs(root)
    files, pvals, summary = _guarded_analyze(seqs)
    decision = lc.decide(pvals, integrity_ok=lc.all_true(pre_integrity))
    files["config_core.json"] = _json(_config(run_id, pre_integrity, pvals, decision, created_utc=None))
    files["report_core.md"] = _report_md(run_id, summary, pvals, decision)
    return files, pvals, summary, decision


def run(out_dir: Path, *, run_id: str, root: Path = ROOT) -> dict:
    root = Path(root)
    seqs, metrics, src_cfg = load_inputs(root)
    base = root / SOURCE_RUN
    pre = {                                                    # identical input to passes A and B
        "I1": verify_sources(root),
        "I2": frozen_unchanged(),
        "I3": {p: reconcile(seqs[p], metrics[p]) for p in PERIODS},
        "I4": {p: order_ok(seqs[p]) for p in PERIODS},
        "I5": periods_ok(seqs),
        "I6": {"universe_equals_frozen": universe_ok(src_cfg)},
        "I7": {"regime_verbatim": all(regime_verbatim(seqs[p], base / p / "NET" / "trades.csv") for p in PERIODS)},
    }
    files_a, pvals, summary, dec_a = _one_pass(root, run_id, pre)     # pass A
    files_b, _, summary_b, dec_b = _one_pass(root, run_id, pre)       # pass B (independent)
    run_dir = Path(out_dir) / run_id
    with tempfile.TemporaryDirectory() as tmp:
        replay_dir = Path(tmp) / run_id
        _write(run_dir, files_a)
        _write(replay_dir, files_b)
        names_a = sorted(f.name for f in run_dir.iterdir())
        names_b = sorted(f.name for f in replay_dir.iterdir())
        identical = names_a == names_b and all(filecmp.cmp(run_dir / n, replay_dir / n, shallow=False) for n in names_a)
    integrity = {
        **pre,
        "I7": {**pre["I7"], "socket_creation_blocked": summary["socket_creation_blocked"] is True},
        "I8": {"byte_identical": identical, "decision_equal": dec_a == dec_b,
               "socket_blocked_in_replay": summary_b["socket_creation_blocked"] is True},
    }
    integrity_ok = lc.all_true(integrity)
    decision = lc.decide(pvals, integrity_ok=integrity_ok)
    (run_dir / "config_core.json").unlink()
    (run_dir / "report_core.md").unlink()
    created = datetime.now(timezone.utc).isoformat()
    (run_dir / "config.json").write_bytes(_json(_config(run_id, integrity, pvals, decision, created_utc=created)))
    (run_dir / "report.md").write_bytes(_report_md(run_id, summary, pvals, decision))
    return {"run_dir": str(run_dir), "decision": decision, "integrity_ok": integrity_ok}


def main() -> None:
    ap = argparse.ArgumentParser(description="Loss Clustering Diagnostic v1 (frozen spec)")
    ap.add_argument("--out", default=str(ROOT / "artifacts" / "loss_clustering_diagnostic"))
    ap.add_argument("--run-id", default=f"{EXPERIMENT_ID}_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    args = ap.parse_args()
    out = run(Path(args.out), run_id=args.run_id)
    print(f"run_dir={out['run_dir']}")
    print(f"integrity_ok={out['integrity_ok']}")
    print(f"decision={out['decision']}")
    print(Path(out["run_dir"], "report.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
```

Implementation notes for the implementer (binding):
- Exactly two analysis passes, A and B, each re-reading the sources and each run inside `no_network()`.
- `config_core.json` and `report_core.md` exist only so that I8 compares the config and report contents (without
  `created_utc` and without I8 itself). They are deleted before the final `config.json` / `report.md` are written.
  The final file set is the 11 files in `test_full_run_integrity_and_no_baseline_mutation`.
- The `pre` integrity dict (I1–I6 plus `I7.regime_verbatim`) is identical for A and B, so their bytes can match.
  `socket_creation_blocked` (I7) and I8 are added only to the final integrity dict.
- `git_commit` in `config.json` is HEAD at run time. During tests it equals the current HEAD.

- [ ] **Step 4: Run focused tests**

Run: `python -m pytest tests/test_loss_clustering_diagnostic.py tests/test_baseline_report.py tests/test_breakout_retest_baseline.py -q -p no:cacheprovider`
Expected: all PASS. The only allowed warning is the existing third-party websockets DeprecationWarning.

- [ ] **Step 5: Commit**

```bash
git add scripts/loss_clustering_diagnostic.py tests/test_loss_clustering_diagnostic.py
git commit -m "loss-clustering-v1: runner with source pins, reconciliation, socket block and byte-identical replay (I1-I8)" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

**Acceptance (T3):**
- Every I1–I8 check is implemented as tabled above. Each has a passing real-data test and, where a negative case
  is meaningful, a failing-input test.
- Baseline artifact bytes are equal before and after a run.
- Two full runs are byte-identical except `config.json:created_utc`.
- The decision is reproducible from `comparison.json` plus `config.json`.

---

### Task 4: Real diagnostic run

**Objective:** produce the one canonical run and commit its artifacts unchanged.

**Files:** Create `artifacts/loss_clustering_diagnostic/loss-clustering-v1_<UTC>/` (11 files).

- [ ] **Step 1: Confirm the clean preconditions**

Run:
- `git status --short`
- `git diff --quiet dd6cc31 -- artifacts/breakout_retest_baseline strategy backtest/engine.py backtest/portfolio.py backtest/exits.py backtest/metrics.py backtest/baseline_data.py backtest/baseline_report.py scripts/breakout_retest_baseline.py config docs/loss-clustering-diagnostic-v1-spec-2026-11-21.md && echo CLEAN`

Expected: `CLEAN`. The status shows only the user's pre-existing files plus nothing new.

- [ ] **Step 2: Run**

Run: `python scripts/loss_clustering_diagnostic.py`
Expected: it prints `run_dir=...`, `integrity_ok=True`, `decision=<one of the 4 labels>` and the machine table.
If `integrity_ok` is not True, the decision is `INVALID_METHODOLOGY_OR_DATA`. In that case STOP and report; do not
fix and re-run without a dated spec amendment.

- [ ] **Step 3: Verify**
- `config.json` `integrity` leaves are all `true`.
- `spec.commit == "dd6cc31"`.
- `p_values` match `comparison.json`.
- Any p = 0 is shown as `<1/20,000`.

- [ ] **Step 4: Commit the artifacts only**

```bash
git add artifacts/loss_clustering_diagnostic/<run_id>
git commit -m "Record loss-clustering-v1 run <run_id> (decision: <LABEL>)" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

**Acceptance (T4):**
- Exactly one run directory, committed unchanged.
- The decision is printed and recorded.
- There is no second "better" run: re-running is allowed only for an integrity failure, and only after an
  amendment.

---

### Task 5: Interpreted report

**Objective:** `docs/loss-clustering-diagnostic-v1-report-<run date>.md` with exactly the 13 sections of spec §11,
written only from the committed artifacts.

**Files:** Create `docs/loss-clustering-diagnostic-v1-report-<date>.md`.

- [ ] **Step 1: Write the report.** Required content:
  1. Research question (verbatim from spec §1).
  2. Frozen decision rule (verbatim from spec §2, including the methodological note and `<1/20,000`).
  3. Data and methodology:
     - source files and hashes, spec commit `dd6cc31`;
     - loss definition and order;
     - N_SIM and seeds;
     - tolerances;
     - contamination (spec §10, verbatim intent).
  4. Observed loss-streak results, per period plus the combined descriptive view:
     - trades, wins, losses, zero count, loss rate;
     - the full run-length distribution;
     - longest, mean and median length;
     - counts of runs ≥ 3, ≥ 5 and ≥ 10.
  5. IID benchmark results: median and 95 % interval per statistic and period.
  6. Observed vs IID:
     - observed value, iid median, iid 95 % interval, tail share (`<1/20,000` when 0) and the p ≤ 0.05 flag;
     - effect magnitude, shown separately: observed − iid median, and the observed position relative to the
       interval.
  7. Rolling 20-trade:
     - worst rolling mean net R;
     - negative-window count;
     - longest negative-window run;
     - the net-R iid comparison, labelled descriptive.
  8. Calendar loss concentration:
     - the top 5 months;
     - worst-1 and worst-3 shares by `Σ|net_r|` and by count.
     - Descriptive; no filter.
  9. Previously disclosed regime evidence:
     - labelled **PREVIOUSLY DISCLOSED BASELINE EVIDENCE**;
     - cites `docs/breakout-retest-baseline-report-2026-11-19.md` §2 ("By SPY regime") and §3 (FACT, 26-loss
       streak);
     - loss counts by stored `spy_regime` only.
  10. Evidence classification, in separate lists: FACT / OBSERVATION / INFERENCE / HYPOTHESIS / RECOMMENDATION.
      No inference may appear as a fact.
  11. Final decision: exactly the label in `config.json`, with the per-period count of primary hits.
  12. Limitations:
      - finite sample;
      - P2 is not blind OOS;
      - universe selection and survivorship;
      - dependence of overlapping trades (up to 10 concurrent positions) mechanically violates the iid null;
      - iid is a simplifying null;
      - 3 × 2 tests with no multiple-comparison control claimed;
      - the limits of streak and window statistics;
      - no CI for S1–S3, and why.
  13. Single next step: exactly one.
  - No claim of profitability, production readiness or Sharia compliance.

- [ ] **Step 2: Cross-check.** Every number in the report must equal the committed artifacts. Grep the numbers
  against `comparison.json` and `streaks.json`.

- [ ] **Step 3: Commit**

```bash
git add docs/loss-clustering-diagnostic-v1-report-<date>.md
git commit -m "docs: loss-clustering-v1 diagnostic report (<LABEL>)" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

**Acceptance (T5):**
- The report has 13 sections and one decision label.
- The contamination disclosure is preserved.
- Regime evidence is marked as pre-existing.
- There is exactly one next step.

---

## Acceptance criteria (whole implementation)

- Spec committed (`dd6cc31`); `SPEC_COMMIT` and the spec LF hash are recorded in `config.json`.
- All 5 source hashes match (I1).
- Frozen paths are unchanged since `dd6cc31`, with no untracked baseline artifacts (I2).
- P1/P2 canonical reconciliation passes (I3).
- S1–S3:
  - the scalar and vectorised implementations agree on every simulated row;
  - observed S1/S2/S3 are recomputed by the scalar functions in tests;
  - baseline gross streaks reconcile (I3);
  - S2/S3 have no canonical baseline value: they are verified internally, not against the baseline.
- The iid simulation and the bootstrap are deterministic (seed-formula tests, direct-draw equality, I8).
- Two runs are byte-identical except `config.json:created_utc` (I8).
- Socket creation is blocked during the analysis, and the run still succeeds (I7).
- No look-ahead: only realized trade outcomes are used, no market data is read, and `spy_regime` is verbatim.
- The decision is reproducible from `comparison.json` + `config.json`.
- Baseline artifacts are byte-identical before and after.
- `strategy/`, the engine, portfolio, exits, metrics, baseline runner, next-open files, `thesis/` and `config/` are
  unchanged.
- The user's pre-existing uncommitted files are unchanged (SHA-256 before = after).
- Focused tests pass; the full suite is not run.

## Final implementation report (to the user, after T5)

It must cover:
- changed files;
- tests run with exact counts;
- P1 and P2 observed metrics;
- iid median and 95 % interval;
- empirical p-values (`<1/20,000` where 0);
- effect sizes (observed − iid median, position vs interval);
- monthly concentration;
- reconciliation results;
- I1–I8 results;
- the contamination disclosure;
- the frozen decision;
- limitations;
- exactly one next step;
- rulings made during execution, each with "cost if wrong".
