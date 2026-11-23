"""tests/test_date_cluster_analysis.py: date-clustered sample-size analysis (synthetic; no network)."""

from __future__ import annotations

import math

import pytest

from thesis.canonical import canonical_bytes
from thesis.date_cluster_analysis import (Z95, analyze_date_clusters, bootstrap, chi2_sf, ci_summary, date_clusters,
                                          dates_for_half_width, icc_anova, linearized_date_sd, pooled, quantile)

TICKERS = [f"T{i}" for i in range(4)]


def grid(per_date):
    """per_date: list of classification lists (one list per date, one entry per ticker)."""
    return [{"ticker": TICKERS[j], "date": f"2020-01-{i + 1:02d}", "classification": c}
            for i, cs in enumerate(per_date) for j, c in enumerate(cs)]


TH, INV, EXP = "TARGET_HIT", "INVALIDATED", "EXPIRED"
ROWS = grid([[TH, TH, TH, INV], [INV, INV, INV, EXP], [TH, INV, EXP, EXP], [TH, TH, INV, INV],
             [INV, INV, INV, INV], [TH, TH, TH, TH]])


def test_date_clustering_groups_all_tickers_of_a_date():
    cs = date_clusters(ROWS)
    assert [c["date"] for c in cs] == [f"2020-01-0{i}" for i in range(1, 7)]
    assert all(c["n"] == 4 and c["tickers"] == TICKERS for c in cs)
    assert cs[0]["counts"][TH] == 3 and cs[1]["counts"][EXP] == 1
    assert pooled(cs, "TARGET_HIT_SHARE") == 10 / 24
    assert pooled(cs, "TARGET_VS_INVALIDATED") == 10 / (10 + 11)          # EXPIRED excluded from denominator


def test_duplicate_and_invalid_input_rejected():
    with pytest.raises(ValueError, match="duplicate"):
        date_clusters(ROWS + [ROWS[0]])
    with pytest.raises(ValueError, match="no rows"):
        date_clusters([])
    with pytest.raises(ValueError, match="classification"):
        date_clusters([{"ticker": "A", "date": "2020-01-01", "classification": "WIN"}])
    with pytest.raises(ValueError, match="needs"):
        date_clusters([{"ticker": "A"}])
    with pytest.raises(ValueError, match="non-empty"):
        date_clusters([{"ticker": "", "date": "2020-01-01", "classification": TH}])
    with pytest.raises(ValueError, match="seed"):
        bootstrap(date_clusters(ROWS), seed="1", reps=10)
    with pytest.raises(ValueError, match="reps"):
        bootstrap(date_clusters(ROWS), seed=1, reps=0)


def test_bootstrap_resamples_whole_dates_only():
    cs = date_clusters(ROWS)
    est = bootstrap(cs, seed=7, reps=500)["TARGET_HIT_SHARE"]
    # each replicate is a sum over 6 whole dates of 4 tickers: numerator counts are multiples of date counts, so
    # every estimate is k/24 with k reachable from date TH counts {3,0,1,2,0,4}; ticker-level resampling would not
    # be constrained this way. Check against all reachable sums of 6 date counts.
    reachable = {0}
    for _ in range(6):
        reachable = {r + c for r in reachable for c in (3, 0, 1, 2, 0, 4)}
    assert all(round(e * 24) in reachable and abs(e * 24 - round(e * 24)) < 1e-9 for e in est)
    # a single-date dataset has zero bootstrap variance even though tickers differ within the date
    one = date_clusters(grid([[TH, INV, TH, INV]]))
    assert set(bootstrap(one, seed=1, reps=50)["TARGET_HIT_SHARE"]) == {0.5}


def test_deterministic_seed_and_reproducibility():
    cs = date_clusters(ROWS)
    a, b = bootstrap(cs, seed=11, reps=300), bootstrap(cs, seed=11, reps=300)
    assert a == b and bootstrap(cs, seed=12, reps=300) != a
    r1 = analyze_date_clusters(ROWS, seed=5, reps=300, sizes=(3, 6, 10))
    r2 = analyze_date_clusters(list(reversed(ROWS)), seed=5, reps=300, sizes=(10, 6, 3))
    assert canonical_bytes(r1) == canonical_bytes(r2) and r1["bootstrap"]["seed"] == 5
    assert analyze_date_clusters(ROWS, seed=6, reps=300, sizes=(3, 6, 10))["sha256"] != r1["sha256"]


def test_quantile_and_confidence_interval():
    xs = [0.1, 0.2, 0.3, 0.4, 0.5]
    assert quantile(xs, 0) == 0.1 and quantile(xs, 1) == 0.5 and quantile(xs, .5) == 0.3
    assert quantile(xs, .25) == pytest.approx(0.2) and quantile([1.0, 2.0], .025) == pytest.approx(1.025)
    reps = [i / 1000 for i in range(1001)]                                 # 0 .. 1 uniform grid
    s = ci_summary(0.5, reps)
    assert s["ci95_percentile"] == [pytest.approx(0.025), pytest.approx(0.975)]
    assert s["half_width_pp"] == pytest.approx(47.5) and s["replicates_used"] == 1001
    with pytest.raises(ValueError):
        quantile([], .5)


def test_dates_needed_and_linearized_sd():
    assert dates_for_half_width(0.177, 0.05) == math.ceil((Z95 * 0.177 / 0.05) ** 2)
    assert dates_for_half_width(0.0, 0.05) == 1
    cs = date_clusters(ROWS)
    shares = [c["counts"][TH] / 4 for c in cs]
    m = sum(shares) / 6
    sd = math.sqrt(sum((x - m) ** 2 for x in shares) / 5)
    assert linearized_date_sd(cs, "TARGET_HIT_SHARE") == pytest.approx(sd)   # equal cluster sizes


def test_sample_size_simulation_separates_observed_and_extrapolated():
    r = analyze_date_clusters(ROWS, seed=3, reps=2000, sizes=(3, 6, 12, 24))
    kinds = {s["dates"]: (s["kind"], s["dates_exist_in_dataset"]) for s in r["sample_size"]["scenarios"]}
    assert kinds == {3: ("SUBSAMPLE_RESAMPLED_FROM_OBSERVED", True), 6: ("OBSERVED_DATES_RESAMPLED", True),
                     12: ("EXTRAPOLATED_SIMULATION", False), 24: ("EXTRAPOLATED_SIMULATION", False)}
    hw = [s["metrics"]["TARGET_HIT_SHARE"]["normal_half_width_pp"] for s in r["sample_size"]["scenarios"]]
    assert hw == sorted(hw, reverse=True)                                  # precision improves with dates
    assert hw[0] / hw[3] == pytest.approx(math.sqrt(24 / 3))              # 1/sqrt(D) scaling
    boot = [s["metrics"]["TARGET_HIT_SHARE"]["boot_se"] for s in r["sample_size"]["scenarios"]]
    assert boot[3] < boot[0]
    assert r["sampling_unit"]["dates"] == 6 and r["sampling_unit"]["observations"] == 24


def test_icc_and_overdispersion():
    # perfectly date-clustered: every ticker on a date has the same outcome -> ICC = 1
    same = date_clusters(grid([[TH] * 4, [INV] * 4, [TH] * 4, [INV] * 4]))
    v = icc_anova(same, TH)
    assert v["icc"] == pytest.approx(1.0) and v["design_effect"] == pytest.approx(4.0)
    assert v["effective_n"] == pytest.approx(4.0)
    # identical date mix -> no between-date variance -> ICC negative (= -1/(k-1)) and chi2 = 0
    flat = date_clusters(grid([[TH, TH, INV, INV]] * 4))
    f = icc_anova(flat, TH)
    assert f["icc"] == pytest.approx(-1 / 3) and f["overdispersion_chi2"] == 0 and f["overdispersion_p_value"] == 1
    assert chi2_sf(40.113, 27) == pytest.approx(0.05, abs=2e-4)           # tabulated 95% critical value, df 27
    assert chi2_sf(3.841, 1) == pytest.approx(0.05, abs=2e-4)
