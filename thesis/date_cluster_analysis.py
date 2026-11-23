"""thesis/date_cluster_analysis.py: date-clustered uncertainty of replay outcome shares (pure, deterministic).

NOT STRATEGY PERFORMANCE. Research-design analysis: how many independent trading DATES are needed to estimate an
outcome share of a replay experiment to a target precision when the ticker observations of one date are not
independent (they share the same market move).

Sampling unit: the DATE. All ticker observations of a date form one cluster; uncertainty is estimated only by
resampling whole dates (date-level bootstrap), never individual (ticker, date) observations.

Metrics (denominators explicit):
    TARGET_HIT_SHARE      = TARGET_HIT / all replays
    INVALIDATED_SHARE     = INVALIDATED / all replays
    TARGET_VS_INVALIDATED = TARGET_HIT / (TARGET_HIT + INVALIDATED)   (EXPIRED, AMBIGUOUS and non-final excluded)
Pooled estimates are ratios of sums over the dates in a sample (equal to the mean of date shares when every date
has the same number of tickers).

Randomness: random.Random(seed).random() only. Python guarantees that random() reproduces the same sequence for the
same integer seed across versions; indices are floor(random() * n). Outputs are rounded to fixed decimals.
"""

from __future__ import annotations

from collections import Counter
import hashlib
import math
import random
from typing import Any, Iterable

from thesis.canonical import canonical_bytes

TITLE = "DATE-CLUSTERED SAMPLE-SIZE ANALYSIS — NOT STRATEGY PERFORMANCE"
DISCLAIMER = ("Research-design statistics of fixture replay outcome shares. Not a win rate, return, edge, or any "
              "measure of strategy performance or profitability.")
SCHEMA = "date-cluster-analysis/1.0"
CLASSES = ("ERROR", "INSUFFICIENT_DATA", "MISSING_DATA", "AMBIGUOUS", "EXPIRED", "INVALIDATED", "TARGET_HIT")
METRICS = {
    "TARGET_HIT_SHARE": ("TARGET_HIT", None, "TARGET_HIT / all replays in the sampled dates"),
    "INVALIDATED_SHARE": ("INVALIDATED", None, "INVALIDATED / all replays in the sampled dates"),
    "TARGET_VS_INVALIDATED": ("TARGET_HIT", ("TARGET_HIT", "INVALIDATED"),
                              "TARGET_HIT / (TARGET_HIT + INVALIDATED) in the sampled dates; EXPIRED, AMBIGUOUS "
                              "and non-final replays excluded"),
}
DEFAULT_SIZES = (10, 15, 20, 25, 28, 35, 50, 75, 100)
Z95 = 1.959963984540054
_DP = 8


def _r(x: float | None) -> float | None:
    return None if x is None else round(x, _DP)


# ------------------------------------------------------------------------------------------------------ clustering

def date_clusters(rows: Iterable[dict]) -> list[dict]:
    """rows: {"ticker", "date", "classification"}. Returns one cluster per date (sorted): {date, n, tickers, counts}.
    Rejects empty input, unknown classifications, duplicate (ticker, date) and malformed rows."""
    seen, by_date = set(), {}
    for i, r in enumerate(rows):
        if not isinstance(r, dict) or not {"ticker", "date", "classification"} <= set(r):
            raise ValueError(f"row {i}: needs ticker, date, classification")
        if not isinstance(r["ticker"], str) or not r["ticker"] or not isinstance(r["date"], str) or not r["date"]:
            raise ValueError(f"row {i}: ticker and date must be non-empty strings")
        if r["classification"] not in CLASSES:
            raise ValueError(f"row {i}: unknown classification {r['classification']!r}")
        k = (r["ticker"], r["date"])
        if k in seen:
            raise ValueError(f"row {i}: duplicate (ticker, date) {k}")
        seen.add(k)
        by_date.setdefault(r["date"], []).append(r)
    if not by_date:
        raise ValueError("no rows")
    out = []
    for d in sorted(by_date):
        rs = by_date[d]
        c = Counter(x["classification"] for x in rs)
        out.append({"date": d, "n": len(rs), "tickers": sorted(x["ticker"] for x in rs),
                    "counts": {k: c[k] for k in CLASSES}})
    return out


def _num_den(cluster: dict, metric: str) -> tuple[int, int]:
    num_k, den_ks, _ = METRICS[metric]
    num = cluster["counts"][num_k]
    den = cluster["n"] if den_ks is None else sum(cluster["counts"][k] for k in den_ks)
    return num, den


def pooled(clusters: list[dict], metric: str) -> float | None:
    num = den = 0
    for c in clusters:
        a, b = _num_den(c, metric)
        num, den = num + a, den + b
    return num / den if den else None


# ------------------------------------------------------------------------------------------------- descriptive stats

def quantile(xs: list[float], q: float) -> float:
    """Linear interpolation between order statistics (Hyndman-Fan type 7, the numpy/R default)."""
    if not xs:
        raise ValueError("quantile of empty sequence")
    if not 0.0 <= q <= 1.0:
        raise ValueError("q must be in [0, 1]")
    s = sorted(xs)
    h = (len(s) - 1) * q
    lo = math.floor(h)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (h - lo) * (s[hi] - s[lo])


def _sd(xs: list[float]) -> float | None:
    if len(xs) < 2:
        return None
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def describe(xs: list[float]) -> dict[str, Any]:
    return {"k": len(xs), "mean": _r(sum(xs) / len(xs)), "sd_sample": _r(_sd(xs)), "min": _r(min(xs)),
            "q10": _r(quantile(xs, .10)), "q25": _r(quantile(xs, .25)), "median": _r(quantile(xs, .5)),
            "q75": _r(quantile(xs, .75)), "q90": _r(quantile(xs, .90)), "max": _r(max(xs))}


def date_level_stats(clusters: list[dict]) -> dict[str, Any]:
    out = {}
    for m, (_, _, den_txt) in METRICS.items():
        vals = []
        for c in clusters:
            a, b = _num_den(c, m)
            if b:
                vals.append(a / b)
        out[m] = {"denominator": den_txt, "pooled": _r(pooled(clusters, m)),
                  "dates_with_nonzero_denominator": len(vals), "date_shares": describe(vals)}
    return out


# ------------------------------------------------------------------------------------------------------- bootstrap

def _draw(rng: random.Random, n: int, size: int) -> list[int]:
    return [int(rng.random() * n) for _ in range(size)]


def bootstrap(clusters: list[dict], *, seed: int, reps: int, size: int | None = None) -> dict[str, list[float]]:
    """Date-level bootstrap: each replicate draws `size` dates (default: all) WITH replacement and includes every
    ticker observation of each drawn date. Returns metric -> replicate estimates (replicates with a zero denominator
    are dropped and counted by the caller via len)."""
    if not isinstance(seed, int) or isinstance(seed, bool):
        raise ValueError("seed must be an int")
    if reps < 1:
        raise ValueError("reps must be >= 1")
    k = len(clusters)
    size = k if size is None else size
    if size < 1:
        raise ValueError("size must be >= 1")
    nd = [{m: _num_den(c, m) for m in METRICS} for c in clusters]
    rng = random.Random(seed)
    out: dict[str, list[float]] = {m: [] for m in METRICS}
    for _ in range(reps):
        idx = _draw(rng, k, size)
        for m in METRICS:
            num = sum(nd[i][m][0] for i in idx)
            den = sum(nd[i][m][1] for i in idx)
            if den:
                out[m].append(num / den)
    return out


def ci_summary(est: float | None, reps: list[float]) -> dict[str, Any]:
    lo, hi = quantile(reps, .025), quantile(reps, .975)
    return {"estimate": _r(est), "replicates_used": len(reps), "boot_se": _r(_sd(reps)),
            "ci95_percentile": [_r(lo), _r(hi)], "half_width_pp": _r(100 * (hi - lo) / 2)}


def _sub_seed(seed: int, label: str) -> int:
    return int.from_bytes(hashlib.sha256(f"{seed}|{label}".encode()).digest()[:8], "big")


# ------------------------------------------------------------------------------------------ cluster-level variance

def linearized_date_sd(clusters: list[dict], metric: str) -> float | None:
    """Per-date SD of the ratio estimator's linearized contribution, expressed per date: sd(num_d - R*den_d)/mean(den_d).
    For share metrics with equal cluster sizes this equals the SD of the date shares. SE(D dates) ~= this / sqrt(D)."""
    R = pooled(clusters, metric)
    if R is None:
        return None
    z, dens = [], []
    for c in clusters:
        a, b = _num_den(c, metric)
        z.append(a - R * b)
        dens.append(b)
    md = sum(dens) / len(dens)
    s = _sd(z)
    return None if s is None or md == 0 else s / md


def dates_for_half_width(sd_date: float, half_width: float) -> int:
    """Smallest D with Z95 * sd_date / sqrt(D) <= half_width (normal approximation)."""
    if sd_date < 0 or half_width <= 0:
        raise ValueError("sd_date must be >= 0 and half_width > 0")
    return max(1, math.ceil((Z95 * sd_date / half_width) ** 2 - 1e-12))


# ------------------------------------------------------------------------------------------------ date dependence

def _gammainc_upper_reg(a: float, x: float) -> float:
    """Regularized upper incomplete gamma Q(a, x) (series / Lentz continued fraction, Numerical Recipes 6.2)."""
    if x < 0 or a <= 0:
        raise ValueError("invalid arguments")
    if x == 0:
        return 1.0
    gln = math.lgamma(a)
    if x < a + 1:
        ap, s, d = a, 1.0 / a, 1.0 / a
        for _ in range(10000):
            ap += 1
            d *= x / ap
            s += d
            if abs(d) < abs(s) * 1e-15:
                break
        return max(0.0, 1.0 - s * math.exp(-x + a * math.log(x) - gln))
    b = x + 1 - a
    c, d = 1e300, 1.0 / b
    h = d
    for i in range(1, 10000):
        an = -i * (i - a)
        b += 2
        d = an * d + b
        d = 1e-300 if abs(d) < 1e-300 else d
        c = b + an / c
        c = 1e-300 if abs(c) < 1e-300 else c
        d = 1.0 / d
        h *= d * c
        if abs(d * c - 1) < 1e-15:
            break
    return math.exp(-x + a * math.log(x) - gln) * h


def chi2_sf(x: float, df: int) -> float:
    return _gammainc_upper_reg(df / 2.0, x / 2.0)


def icc_anova(clusters: list[dict], outcome: str) -> dict[str, Any]:
    """One-way ANOVA intraclass correlation of the binary indicator [classification == outcome] within date
    clusters (ICC(1)); design effect 1 + (k0 - 1) * ICC; and a binomial over-dispersion chi-square test of the date
    counts (H0: every date has the same probability; df = dates - 1)."""
    g = len(clusters)
    ns = [c["n"] for c in clusters]
    N = sum(ns)
    if g < 2 or N <= g:
        raise ValueError("need at least 2 clusters and more observations than clusters")
    ys = [c["counts"][outcome] for c in clusters]
    p = sum(ys) / N
    ssb = sum(n * (y / n - p) ** 2 for n, y in zip(ns, ys))
    ssw = sum(y * (1 - y / n) for n, y in zip(ns, ys))            # sum of within-date squared deviations (binary)
    msb, msw = ssb / (g - 1), ssw / (N - g)
    k0 = (N - sum(n * n for n in ns) / N) / (g - 1)
    icc = (msb - msw) / (msb + (k0 - 1) * msw) if (msb + (k0 - 1) * msw) > 0 else None
    chi = sum((y - n * p) ** 2 / (n * p * (1 - p)) for n, y in zip(ns, ys)) if 0 < p < 1 else None
    deff = 1 + (k0 - 1) * icc if icc is not None else None
    return {"outcome": outcome, "clusters": g, "observations": N, "k0": _r(k0), "pooled_p": _r(p),
            "msb": _r(msb), "msw": _r(msw), "icc": _r(icc), "design_effect": _r(deff),
            "effective_n": _r(N / deff) if deff and deff > 0 else None,
            "overdispersion_chi2": _r(chi), "chi2_df": g - 1,
            "overdispersion_p_value": _r(chi2_sf(chi, g - 1)) if chi is not None else None,
            "variance_ratio_observed_over_binomial": _r(chi / (g - 1)) if chi is not None else None}


def _relabel(rows: list[dict], by: str) -> list[dict]:
    """Clusters keyed by `by` ("date" or "ticker") for comparison."""
    return date_clusters([{"ticker": r["date"] if by == "ticker" else r["ticker"],
                           "date": r[by], "classification": r["classification"]} for r in rows])


# ---------------------------------------------------------------------------------------------------------- driver

def analyze_date_clusters(rows: Iterable[dict], *, seed: int, reps: int = 10000,
                          sizes: Iterable[int] = DEFAULT_SIZES, half_width_pp: float = 5.0) -> dict[str, Any]:
    rows = list(rows)
    clusters = date_clusters(rows)
    k = len(clusters)
    sizes = sorted(set(int(s) for s in sizes))
    if not sizes or sizes[0] < 2:
        raise ValueError("sizes must be integers >= 2")
    ticker_sets = {tuple(c["tickers"]) for c in clusters}

    observed = {m: ci_summary(pooled(clusters, m), v)
                for m, v in bootstrap(clusters, seed=_sub_seed(seed, "observed"), reps=reps).items()}

    scenarios = []
    for D in sizes:
        b = bootstrap(clusters, seed=_sub_seed(seed, f"size={D}"), reps=reps, size=D)
        kind = ("OBSERVED_DATES_RESAMPLED" if D == k else
                "SUBSAMPLE_RESAMPLED_FROM_OBSERVED" if D < k else "EXTRAPOLATED_SIMULATION")
        row = {"dates": D, "kind": kind, "dates_exist_in_dataset": D <= k, "replays_equivalent": D * clusters[0]["n"]
               if len(ticker_sets) == 1 else None, "metrics": {}}
        for m, v in b.items():
            lsd = linearized_date_sd(clusters, m)
            row["metrics"][m] = {"boot_se": _r(_sd(v)), "ci95_percentile_width_half_pp":
                                 _r(100 * (quantile(v, .975) - quantile(v, .025)) / 2),
                                 "normal_half_width_pp": _r(100 * Z95 * lsd / math.sqrt(D)) if lsd is not None else None}
        scenarios.append(row)

    # +/- half-width requirement: point estimate from the observed between-date SD, range from a date-bootstrap of
    # that SD (uncertainty of the 28-date variance estimate itself).
    hw = half_width_pp / 100.0
    rng_seed = _sub_seed(seed, "sd-uncertainty")
    rng = random.Random(rng_seed)
    sd_reps: dict[str, list[float]] = {m: [] for m in METRICS}
    for _ in range(reps):
        idx = _draw(rng, k, k)
        sample = [clusters[i] for i in idx]
        for m in METRICS:
            s = linearized_date_sd(sample, m)
            if s is not None:
                sd_reps[m].append(s)
    requirement = {}
    for m in METRICS:
        s = linearized_date_sd(clusters, m)
        lo_s, hi_s = quantile(sd_reps[m], .10), quantile(sd_reps[m], .90)
        lo95, hi95 = quantile(sd_reps[m], .025), quantile(sd_reps[m], .975)
        requirement[m] = {
            "between_date_sd": _r(s), "between_date_sd_boot_q10_q90": [_r(lo_s), _r(hi_s)],
            "between_date_sd_boot_q025_q975": [_r(lo95), _r(hi95)],
            "dates_needed_point": dates_for_half_width(s, hw),
            "dates_needed_range_sd_q10_q90": [dates_for_half_width(lo_s, hw), dates_for_half_width(hi_s, hw)],
            "dates_needed_range_sd_q025_q975": [dates_for_half_width(lo95, hw), dates_for_half_width(hi95, hw)],
            "naive_iid_n_needed": dates_for_half_width(
                math.sqrt(pooled(clusters, m) * (1 - pooled(clusters, m))), hw)}

    dependence = {
        "by_date": {o: icc_anova(clusters, o) for o in ("TARGET_HIT", "INVALIDATED", "EXPIRED")},
        "by_ticker_for_comparison": {o: icc_anova(_relabel(rows, "ticker"), o)
                                     for o in ("TARGET_HIT", "INVALIDATED", "EXPIRED")},
    }
    icc_boot_rng = random.Random(_sub_seed(seed, "icc"))
    icc_reps: dict[str, list[float]] = {o: [] for o in dependence["by_date"]}
    for _ in range(min(reps, 2000)):
        sample = [clusters[i] for i in _draw(icc_boot_rng, k, k)]
        for o in icc_reps:
            v = icc_anova(sample, o)["icc"]
            if v is not None:
                icc_reps[o].append(v)
    for o, v in icc_reps.items():
        dependence["by_date"][o]["icc_boot_ci95_percentile"] = [_r(quantile(v, .025)), _r(quantile(v, .975))]
        dependence["by_date"][o]["icc_boot_reps"] = len(v)

    result = {
        "schema_version": SCHEMA, "title": TITLE, "disclaimer": DISCLAIMER,
        "sampling_unit": {"cluster": "date", "dates": k, "observations": len(rows),
                          "tickers_per_date": sorted({c["n"] for c in clusters}),
                          "same_ticker_set_every_date": len(ticker_sets) == 1,
                          "rule": "uncertainty from resampling whole dates only; tickers within a date never "
                                  "resampled independently"},
        "bootstrap": {"method": "date-level nonparametric bootstrap (dates with replacement, all tickers of a drawn "
                                "date included); percentile 95% CI (type-7 quantiles)",
                      "seed": seed, "sub_seed_rule": "int(sha256(f'{seed}|{label}')[:8], 'big')",
                      "rng": "random.Random(sub_seed).random(); index = floor(random() * dates)", "reps": reps},
        "clusters": [{"date": c["date"], "n": c["n"], "counts": c["counts"]} for c in clusters],
        "date_level": date_level_stats(clusters),
        "observed_ci": observed,
        "sample_size": {"half_width_target_pp": half_width_pp, "scenarios": scenarios,
                        "kinds": {"OBSERVED_DATES_RESAMPLED": "D equals the observed dates",
                                  "SUBSAMPLE_RESAMPLED_FROM_OBSERVED": "D < observed: D dates drawn with replacement "
                                                                       "from the observed dates",
                                  "EXTRAPOLATED_SIMULATION": "D > observed: SIMULATION, D dates drawn with "
                                                             "replacement from the observed dates; assumes the "
                                                             "observed dates represent the date population; these "
                                                             "dates do NOT exist in the dataset"}},
        "half_width_requirement": requirement,
        "date_dependence": dependence,
    }
    result["sha256"] = hashlib.sha256(canonical_bytes(result)).hexdigest()
    return result
