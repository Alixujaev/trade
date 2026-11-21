"""backtest/loss_clustering_overlap.py: N2 local-dependence calendar-block null (experiment loss-clustering-overlap-v1).

Spec: docs/loss-clustering-overlap-v1-spec-2026-11-21.md (frozen at 7387af8). Pure and deterministic: no network,
no market data, no file writes, no global RNG state. The S1-S3 statistics, the seed derivation and the p-value are
reused from backtest/loss_clustering.py (v1) without modification.

The null preserves the net-R multiset and local outcome dependence inside an h-session exit-calendar horizon. It does
NOT recreate the actual trade timestamps or the position-overlap graph in its simulated output (spec §3, §5.1).
"""

from __future__ import annotations

import math
from numbers import Integral

import numpy as np

import backtest.loss_clustering as lc

EXPERIMENT_ID = "loss-clustering-overlap-v1"
N_SIM = lc.N_SIM
ALPHA = lc.ALPHA
H_GRID = (1, 5, 10, 21, 42, 63)
H_STAR_FROZEN = {"P1": 17, "P2": 19}
LABELS = ("INVALID_OVERLAP_NULL", "CLUSTERING_EXCEEDS_LOCAL_DEPENDENCE_NULL", "WEAK_EVIDENCE_BEYOND_LOCAL_DEPENDENCE",
          "CLUSTERING_CONSISTENT_WITH_LOCAL_DEPENDENCE_NULL", "NO_CLUSTERING_UNDER_EITHER_NULL")
QUALIFIERS = ("H_ROBUST", "H_SENSITIVE")


# ---------------------------------------------------------------- seeds and RNG (spec §7.2)

def phase_seed(period: str, h: int) -> str:
    return f"{EXPERIMENT_ID}:{period}:block:h{h}:phase"


def perm_seed(period: str, h: int) -> str:
    return f"{EXPERIMENT_ID}:{period}:block:h{h}:perm"


def slotperm_seed(period: str) -> str:
    return f"{EXPERIMENT_ID}:{period}:slotperm"


def make_rng(seed: str) -> np.random.Generator:
    """PCG64 generator seeded with the v1 SHA256 scheme."""
    return np.random.Generator(np.random.PCG64(lc.seed_int(seed)))


# ---------------------------------------------------------------- blocks (spec §5.1)

def _is_int(x) -> bool:
    return isinstance(x, Integral) and not isinstance(x, bool)


def block_ids(exit_k, h, phase) -> np.ndarray:
    """block_i = floor((exit_k_i + phase) / h); h >= 1 integer, 0 <= phase < h integer, exit_k integers."""
    if not _is_int(h) or h < 1:
        raise ValueError(f"h must be an integer >= 1, got {h!r}")
    if not _is_int(phase) or not 0 <= phase < h:
        raise ValueError(f"phase must be an integer with 0 <= phase < h={h}, got {phase!r}")
    k = np.asarray(exit_k)
    if not np.issubdtype(k.dtype, np.integer):
        raise ValueError(f"exit_k must be integers, got dtype {k.dtype}")
    return (k.astype(np.int64) + int(phase)) // int(h)


def blocks(exit_k, h, phase) -> list[np.ndarray]:
    """Non-empty blocks ordered by block id; each holds sequence indices in their original (v1) order."""
    ids = block_ids(exit_k, h, phase)
    order = np.argsort(ids, kind="stable")
    uniq, starts = np.unique(ids[order], return_index=True)
    return np.split(order, starts[1:]) if len(order) else []


def permute_blocks(blks: list[np.ndarray], perm) -> np.ndarray:
    """Concatenate the blocks in the order given by perm (a permutation of range(len(blks)))."""
    p = np.asarray(perm)
    if sorted(p.tolist()) != list(range(len(blks))):
        raise ValueError("perm must be a permutation of the block positions")
    return np.concatenate([blks[j] for j in p]) if len(blks) else np.array([], dtype=np.int64)


# ---------------------------------------------------------------- simulation (spec §5.1, §5.2, §7.2)

def n2_simulate(net_r, exit_k, h: int, period: str, n_sim: int = N_SIM) -> np.ndarray:
    """(n_sim, n) simulated net_r sequences under N2. Per simulation: phase draw, then permutation draw."""
    net = np.asarray(net_r, dtype=float)
    phase_rng = make_rng(phase_seed(period, h))
    perm_rng = make_rng(perm_seed(period, h))
    cache: dict[int, list[np.ndarray]] = {}
    out = np.empty((n_sim, len(net)), dtype=float)
    for s in range(n_sim):
        u = int(phase_rng.integers(0, h))
        if u not in cache:
            cache[u] = blocks(exit_k, h, u)
        blk = cache[u]
        out[s] = net[permute_blocks(blk, perm_rng.permutation(len(blk)))]
    return out


def n0_simulate(net_r, period: str, n_sim: int = N_SIM) -> np.ndarray:
    """(n_sim, n) reference slot permutations: one rng.permutation(n) per simulation."""
    net = np.asarray(net_r, dtype=float)
    rng = make_rng(slotperm_seed(period))
    out = np.empty((n_sim, len(net)), dtype=float)
    for s in range(n_sim):
        out[s] = net[rng.permutation(len(net))]
    return out


def multiset_preserved(sims: np.ndarray, net_r) -> bool:
    """Exact (bitwise float) multiset equality of every simulated row with the observed net_r (I11)."""
    obs = np.sort(np.asarray(net_r, dtype=float))
    s = np.asarray(sims, dtype=float)
    if s.ndim != 2 or s.shape[1] != len(obs):
        return False
    return bool(np.array_equal(np.sort(s, axis=1), np.broadcast_to(obs, s.shape)))


# ---------------------------------------------------------------- statistics (v1 reuse, spec §6)

def sim_stats(sims: np.ndarray) -> dict:
    return lc.sim_streak_stats(np.asarray(sims) < 0)


def primary_pvalues(net_r, sims: np.ndarray) -> dict:
    """Upper-tail p = #{sim >= observed} / N for S1-S3; None where the statistic is undefined (n < 20 for S3)."""
    obs = lc.streak_summary(np.asarray(net_r, dtype=float) < 0)
    st = sim_stats(sims)
    return {s: (None if st[s] is None or obs[s] is None else lc.upper_tail(st[s], obs[s])) for s in lc.PRIMARY}


def h_star(hold_sessions) -> int:
    return int(math.ceil(float(np.median(np.asarray(hold_sessions, dtype=float)))))


# ---------------------------------------------------------------- decision (spec §8)

def hits(pv: dict) -> int:
    return sum(1 for s in lc.PRIMARY if pv.get(s) is not None and pv[s] <= ALPHA)


def decide(n2_pvals: dict, v1_pvals: dict, *, integrity_ok) -> str:
    """Frozen rule, evaluated in order. n2_pvals are at h*; v1_pvals are the v1 iid p-values."""
    if integrity_ok is not True:
        return LABELS[0]
    k = {p: hits(n2_pvals[p]) for p in ("P1", "P2")}
    v = {p: hits(v1_pvals[p]) for p in ("P1", "P2")}
    if k["P1"] >= 2 and k["P2"] >= 2:
        return LABELS[1]
    if k["P1"] >= 1 or k["P2"] >= 1:
        return LABELS[2]
    if v["P1"] >= 1 or v["P2"] >= 1:
        return LABELS[3]
    return LABELS[4]


def qualifier(primary_label: str, grid_labels: dict) -> str:
    """Descriptive only: H_ROBUST if every grid h gives the primary label. Never changes the label."""
    if set(grid_labels) != set(H_GRID):
        raise ValueError(f"grid labels must cover exactly {H_GRID}")
    return QUALIFIERS[0] if all(grid_labels[h] == primary_label for h in H_GRID) else QUALIFIERS[1]


# ---------------------------------------------------------------- structure (spec §2, I10)

def overlap_structure(entry_ts, exit_ts, hold_sessions) -> dict:
    """Trade i and j overlap iff entry_i < exit_j and entry_j < exit_i (touching intervals do not overlap)."""
    ent = np.asarray(entry_ts)
    ex = np.asarray(exit_ts)
    n = len(ent)
    ov = (ent[:, None] < ex[None, :]) & (ent[None, :] < ex[:, None])
    np.fill_diagonal(ov, False)
    open_at_entry = [int(((ent <= e) & (ex > e)).sum()) for e in ent]
    comps, cur = 0, None
    for i in np.argsort(ent, kind="stable"):
        if cur is None or ent[i] >= cur:
            comps += 1
            cur = ex[i]
        else:
            cur = max(cur, ex[i])
    return {"n": int(n), "overlapping_pairs": int(ov.sum() // 2), "max_open_at_entry": max(open_at_entry, default=0),
            "components": comps, "median_hold_sessions": float(np.median(np.asarray(hold_sessions, dtype=float))),
            "h_star": h_star(hold_sessions)}
