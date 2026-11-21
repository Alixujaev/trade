"""tests/test_loss_clustering_overlap.py: N2 local-dependence calendar-block null.

Spec: docs/loss-clustering-overlap-v1-spec-2026-11-21.md (frozen at 7387af8). Pure mechanics, RNG contract,
decision rule and synthetic calibration use synthetic data only. Real-data tests read the pinned artifacts and
check integrity helpers; none of them runs the real-data Monte Carlo.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

import backtest.loss_clustering as lc
import backtest.loss_clustering_overlap as lco


# ---------------------------------------------------------------- frozen constants

def test_frozen_constants() -> None:
    assert lco.EXPERIMENT_ID == "loss-clustering-overlap-v1"
    assert lco.N_SIM == lc.N_SIM == 20_000
    assert lco.H_GRID == (1, 5, 10, 21, 42, 63)
    assert lco.H_STAR_FROZEN == {"P1": 17, "P2": 19}
    assert lco.ALPHA == lc.ALPHA == 0.05
    assert lco.LABELS == ("INVALID_OVERLAP_NULL", "CLUSTERING_EXCEEDS_LOCAL_DEPENDENCE_NULL",
                          "WEAK_EVIDENCE_BEYOND_LOCAL_DEPENDENCE",
                          "CLUSTERING_CONSISTENT_WITH_LOCAL_DEPENDENCE_NULL", "NO_CLUSTERING_UNDER_EITHER_NULL")
    assert lco.QUALIFIERS == ("H_ROBUST", "H_SENSITIVE")


def test_seed_strings_exact() -> None:
    assert lco.phase_seed("P1", 17) == "loss-clustering-overlap-v1:P1:block:h17:phase"
    assert lco.perm_seed("P2", 19) == "loss-clustering-overlap-v1:P2:block:h19:perm"
    assert lco.slotperm_seed("P1") == "loss-clustering-overlap-v1:P1:slotperm"


def test_seed_derivation_reuses_v1_sha256_formula() -> None:
    import hashlib
    s = lco.phase_seed("P1", 17)
    assert lc.seed_int(s) == int.from_bytes(hashlib.sha256(s.encode()).digest()[:8], "big")


# ---------------------------------------------------------------- 1-2. block construction and phase validation

def test_block_ids_exact_formula() -> None:
    k = np.array([0, 3, 4, 7, 8, 9, 20])
    assert lco.block_ids(k, 5, 0).tolist() == [0, 0, 0, 1, 1, 1, 4]
    assert lco.block_ids(k, 5, 2).tolist() == [0, 1, 1, 1, 2, 2, 4]
    assert lco.block_ids(k, 5, 4).tolist() == [0, 1, 1, 2, 2, 2, 4]
    assert lco.block_ids(k, 5, 2).tolist() == [(x + 2) // 5 for x in k.tolist()]


@pytest.mark.parametrize("phase", [-1, 5, 6, 100])
def test_phase_out_of_range_rejected(phase) -> None:
    with pytest.raises(ValueError, match="phase"):
        lco.block_ids(np.array([1, 2]), 5, phase)


@pytest.mark.parametrize("h", [0, -3, 1.5, True])
def test_invalid_h_rejected(h) -> None:
    with pytest.raises(ValueError, match="h"):
        lco.block_ids(np.array([1, 2]), h, 0)


def test_non_integer_phase_rejected() -> None:
    with pytest.raises(ValueError, match="phase"):
        lco.block_ids(np.array([1, 2]), 5, 1.0)


def test_non_integer_exit_k_rejected() -> None:
    with pytest.raises(ValueError, match="exit_k"):
        lco.block_ids(np.array([1.0, 2.5]), 5, 0)


# ---------------------------------------------------------------- 3. within-block order, 8. empty blocks

def test_blocks_keep_sequence_order_and_skip_empty_blocks() -> None:
    k = np.array([0, 1, 2, 10, 11, 30])          # A B C | D E | F with h=5, phase 0 (blocks 0, 2, 6; 1,3,4,5 empty)
    b = lco.blocks(k, 5, 0)
    assert [x.tolist() for x in b] == [[0, 1, 2], [3, 4], [5]]


def test_permute_blocks_moves_whole_blocks_only() -> None:
    b = [np.array([0, 1, 2]), np.array([3, 4]), np.array([5])]
    assert lco.permute_blocks(b, np.array([1, 2, 0])).tolist() == [3, 4, 5, 0, 1, 2]
    assert lco.permute_blocks(b, np.array([2, 0, 1])).tolist() == [5, 0, 1, 2, 3, 4]


def test_permute_blocks_rejects_non_permutation() -> None:
    b = [np.array([0]), np.array([1])]
    with pytest.raises(ValueError, match="permutation"):
        lco.permute_blocks(b, np.array([0, 0]))


def test_simulated_blocks_never_reordered_internally() -> None:
    # trades sharing an exit session are in the same block for every phase: A B C (k 0), D E (k 10)
    k = np.array([0, 0, 0, 10, 10, 30, 31, 32, 33, 50])
    net = np.array([-1.0, -2.0, -3.0, 4.0, 5.0, -6.0, 7.0, -8.0, 9.0, 10.0])
    sims = lco.n2_simulate(net, k, 5, "SYN", n_sim=300)
    for row in sims:
        pos = {v: i for i, v in enumerate(row.tolist())}
        assert pos[-2.0] == pos[-1.0] + 1 and pos[-3.0] == pos[-2.0] + 1   # A B C contiguous, original order
        assert pos[5.0] == pos[4.0] + 1                                     # D E contiguous, original order
        for blk in lco.blocks(k, 5, 0):                                     # block members keep relative order
            if len(blk) > 1 and all(pos[net[a]] + 1 == pos[net[b]] for a, b in zip(blk[:-1], blk[1:])):
                assert sorted(pos[net[i]] for i in blk) == [pos[net[i]] for i in blk]


# ---------------------------------------------------------------- 4. permutation and RNG contract, 9. determinism

def _manual_n2(net, k, h, period, n_sim):
    phase_rng = np.random.default_rng(lc.seed_int(lco.phase_seed(period, h)))
    perm_rng = np.random.default_rng(lc.seed_int(lco.perm_seed(period, h)))
    out = []
    for _ in range(n_sim):
        u = int(phase_rng.integers(0, h))
        b = lco.blocks(k, h, u)
        perm = perm_rng.permutation(len(b))
        out.append(net[np.concatenate([b[j] for j in perm])])
    return np.array(out)


def test_n2_follows_frozen_rng_contract_exactly() -> None:
    rng = np.random.default_rng(1)
    k = np.sort(rng.integers(0, 400, size=60))
    net = rng.normal(size=60)
    got = lco.n2_simulate(net, k, 17, "P1", n_sim=50)
    assert np.array_equal(got, _manual_n2(net, k, 17, "P1", 50))


def test_rng_is_pcg64() -> None:
    assert isinstance(lco.make_rng("x").bit_generator, np.random.PCG64)


def test_n2_deterministic_same_seed() -> None:
    k = np.arange(0, 300, 3)
    net = np.linspace(-1, 1, 100)
    a = lco.n2_simulate(net, k, 10, "P1", n_sim=40)
    b = lco.n2_simulate(net, k, 10, "P1", n_sim=40)
    assert a.tobytes() == b.tobytes()


def test_n2_streams_differ_by_period_and_h() -> None:
    k = np.arange(0, 300, 3)
    net = np.linspace(-1, 1, 100)
    base = lco.n2_simulate(net, k, 10, "P1", n_sim=20)
    assert not np.array_equal(base, lco.n2_simulate(net, k, 10, "P2", n_sim=20))
    assert not np.array_equal(base, lco.n2_simulate(net, k, 11, "P1", n_sim=20))


def test_n2_randomizes_across_simulations() -> None:
    k = np.arange(0, 300, 3)
    net = np.linspace(-1, 1, 100)
    sims = lco.n2_simulate(net, k, 10, "P1", n_sim=30)
    assert len({r.tobytes() for r in sims}) == 30


def test_n2_does_not_touch_global_numpy_state() -> None:
    np.random.seed(123)
    before = np.random.get_state()[1].copy()
    lco.n2_simulate(np.linspace(-1, 1, 30), np.arange(30), 5, "P1", n_sim=10)
    assert np.array_equal(before, np.random.get_state()[1])


def test_n0_slot_permutation_contract() -> None:
    net = np.linspace(-1, 1, 25)
    rng = np.random.default_rng(lc.seed_int(lco.slotperm_seed("P2")))
    exp = np.array([net[rng.permutation(25)] for _ in range(15)])
    assert np.array_equal(lco.n0_simulate(net, "P2", n_sim=15), exp)


# ---------------------------------------------------------------- 5. multiset preservation (exact, no tolerance)

def test_multiset_and_counts_preserved_exactly() -> None:
    rng = np.random.default_rng(7)
    net = np.concatenate([rng.normal(size=40), [0.0, 0.0]])
    k = np.sort(rng.integers(0, 200, size=42))
    sims = lco.n2_simulate(net, k, 17, "SYN", n_sim=200)
    assert lco.multiset_preserved(sims, net)
    for row in sims:
        assert (row < 0).sum() == (net < 0).sum()
        assert (row == 0).sum() == 2
        assert (row > 0).sum() == (net > 0).sum()


def test_multiset_check_detects_one_ulp_change() -> None:
    net = np.array([-1.0, 0.5, 2.0])
    bad = np.array([[0.5, -1.0, np.nextafter(2.0, 3.0)]])
    assert not lco.multiset_preserved(bad, net)
    assert not lco.multiset_preserved(np.array([[0.5, -1.0]]), net)


# ---------------------------------------------------------------- 6. h = 1, 7. one block

def test_h1_blocks_are_exit_session_cohorts() -> None:
    k = np.array([5, 5, 6, 9, 9, 9])
    assert [b.tolist() for b in lco.blocks(k, 1, 0)] == [[0, 1], [2], [3, 4, 5]]
    with pytest.raises(ValueError):
        lco.blocks(k, 1, 1)                      # only phase 0 is valid when h = 1


def test_h1_cohorts_stay_together_in_every_simulation() -> None:
    k = np.array([5, 5, 6, 9, 9, 9])
    net = np.array([-1.0, -2.0, 3.0, 4.0, -5.0, 6.0])
    for row in lco.n2_simulate(net, k, 1, "SYN", n_sim=100).tolist():
        i, j = row.index(-1.0), row.index(4.0)
        assert row[i + 1] == -2.0 and row[j + 1: j + 3] == [-5.0, 6.0]


def test_single_block_reproduces_observed_and_p_is_one() -> None:
    k = np.full(10, 7)                            # one exit session: a single block for every phase
    net = np.array([-1.0, -1.1, -1.2, 1, 2, -3, -4, -5, -6, 7], dtype=float)
    sims = lco.n2_simulate(net, k, 63, "SYN", n_sim=50)
    assert all(np.array_equal(r, net) for r in sims)
    assert lco.primary_pvalues(net, sims) == {"S1": 1.0, "S2": 1.0, "S3": None}


def test_large_h_one_block_unless_phase_splits() -> None:
    k = np.arange(10)
    assert len(lco.blocks(k, 1000, 990)) == 1
    assert [b.tolist() for b in lco.blocks(k, 1000, 995)] == [[0, 1, 2, 3, 4], [5, 6, 7, 8, 9]]


# ---------------------------------------------------------------- statistics and p-values (v1 reuse)

def test_primary_pvalues_reuse_v1_functions() -> None:
    obs = np.array([-1.0] * 6 + [1.0] * 4 + [-1.0, 1.0] * 10)
    sims = np.array([obs, obs[::-1], np.roll(obs, 3)])
    got = lco.primary_pvalues(obs, sims)
    st = lc.sim_streak_stats(sims < 0)
    o = lc.streak_summary(obs < 0)
    assert got == {s: lc.upper_tail(st[s], o[s]) for s in lc.PRIMARY}


def test_pvalue_ties_conservative() -> None:
    obs = np.array([-1.0, 1.0] * 10)
    assert lco.primary_pvalues(obs, np.array([obs, obs]))["S1"] == 1.0


def test_s3_undefined_short_sequence_is_none() -> None:
    obs = np.array([-1.0, 1.0, -1.0])
    assert lco.primary_pvalues(obs, np.array([obs]))["S3"] is None


def test_p_zero_text() -> None:
    assert lc.format_p(0.0) == "<1/20,000"


# ---------------------------------------------------------------- h*

def test_h_star_is_ceil_median() -> None:
    assert lco.h_star(np.array([1, 17, 40])) == 17
    assert lco.h_star(np.array([10, 17, 20, 40])) == 19        # median 18.5 -> 19
    assert lco.h_star(np.array([3, 4])) == 4


# ---------------------------------------------------------------- decision rule

P_HIT = {"S1": 0.01, "S2": 0.04, "S3": 0.05}
P_ONE = {"S1": 0.05, "S2": 0.2, "S3": None}
P_NONE = {"S1": 0.06, "S2": 0.5, "S3": None}


@pytest.mark.parametrize("n2, v1, ok, label", [
    ({"P1": P_HIT, "P2": P_HIT}, {"P1": P_NONE, "P2": P_NONE}, False, "INVALID_OVERLAP_NULL"),
    ({"P1": P_HIT, "P2": P_HIT}, {"P1": P_NONE, "P2": P_NONE}, True, "CLUSTERING_EXCEEDS_LOCAL_DEPENDENCE_NULL"),
    ({"P1": P_HIT, "P2": P_ONE}, {"P1": P_HIT, "P2": P_NONE}, True, "WEAK_EVIDENCE_BEYOND_LOCAL_DEPENDENCE"),
    ({"P1": P_NONE, "P2": P_ONE}, {"P1": P_NONE, "P2": P_NONE}, True, "WEAK_EVIDENCE_BEYOND_LOCAL_DEPENDENCE"),
    ({"P1": P_NONE, "P2": P_NONE}, {"P1": P_HIT, "P2": P_NONE}, True,
     "CLUSTERING_CONSISTENT_WITH_LOCAL_DEPENDENCE_NULL"),
    ({"P1": P_NONE, "P2": P_NONE}, {"P1": P_NONE, "P2": P_ONE}, True,
     "CLUSTERING_CONSISTENT_WITH_LOCAL_DEPENDENCE_NULL"),
    ({"P1": P_NONE, "P2": P_NONE}, {"P1": P_NONE, "P2": P_NONE}, True, "NO_CLUSTERING_UNDER_EITHER_NULL"),
])
def test_decide_precedence(n2, v1, ok, label) -> None:
    assert lco.decide(n2, v1, integrity_ok=ok) == label


def test_decide_requires_literal_true() -> None:
    both = {"P1": P_HIT, "P2": P_HIT}
    assert lco.decide(both, both, integrity_ok=1) == "INVALID_OVERLAP_NULL"
    assert lco.decide(both, both, integrity_ok="True") == "INVALID_OVERLAP_NULL"


def test_hits_counts_p_le_alpha_none_is_not_hit() -> None:
    assert lco.hits(P_HIT) == 3 and lco.hits(P_ONE) == 1 and lco.hits(P_NONE) == 0


def test_qualifier_never_changes_label() -> None:
    assert lco.qualifier("WEAK_EVIDENCE_BEYOND_LOCAL_DEPENDENCE",
                         {h: "WEAK_EVIDENCE_BEYOND_LOCAL_DEPENDENCE" for h in lco.H_GRID}) == "H_ROBUST"
    grid = {h: "WEAK_EVIDENCE_BEYOND_LOCAL_DEPENDENCE" for h in lco.H_GRID}
    grid[63] = "CLUSTERING_CONSISTENT_WITH_LOCAL_DEPENDENCE_NULL"
    assert lco.qualifier("WEAK_EVIDENCE_BEYOND_LOCAL_DEPENDENCE", grid) == "H_SENSITIVE"
    with pytest.raises(ValueError):
        lco.qualifier("WEAK_EVIDENCE_BEYOND_LOCAL_DEPENDENCE", {1: "WEAK_EVIDENCE_BEYOND_LOCAL_DEPENDENCE"})


# ---------------------------------------------------------------- overlap structure (I10 helper)

def test_overlap_structure_small_example() -> None:
    d = np.datetime64
    entry = np.array([d("2020-01-01"), d("2020-01-02"), d("2020-01-10"), d("2020-01-20")])
    exit_ = np.array([d("2020-01-05"), d("2020-01-12"), d("2020-01-11"), d("2020-01-21")])
    s = lco.overlap_structure(entry, exit_, np.array([4, 10, 1, 1]))
    # pairs: (0,1), (1,2); (0,2) no; trade 3 isolated -> components {0,1,2}, {3}
    assert s == {"n": 4, "overlapping_pairs": 2, "max_open_at_entry": 2, "components": 2,
                 "median_hold_sessions": 2.5, "h_star": 3}


def test_overlap_structure_touching_intervals_do_not_overlap() -> None:
    d = np.datetime64
    s = lco.overlap_structure(np.array([d("2020-01-01"), d("2020-01-05")]),
                              np.array([d("2020-01-05"), d("2020-01-09")]), np.array([4, 4]))
    assert s["overlapping_pairs"] == 0 and s["components"] == 2 and s["max_open_at_entry"] == 1


# ---------------------------------------------------------------- synthetic calibration (tests only)

CAL_NSIM = 200


def _rejects(net, k, h, period, *, null="n2") -> bool:
    sims = lco.n2_simulate(net, k, h, period, n_sim=CAL_NSIM) if null == "n2" else \
        lco.n0_simulate(net, period, n_sim=CAL_NSIM)
    return lco.primary_pvalues(net, sims)["S1"] <= lco.ALPHA


def _binom_upper(rate: float, reps: int) -> float:
    return rate + 3 * math.sqrt(rate * (1 - rate) / reps) + 1.0 / CAL_NSIM


def test_calibration_a_iid_false_rejection_near_alpha() -> None:
    reps = 150
    gen = np.random.default_rng(20261121)
    rej = 0
    for i in range(reps):
        n = 150
        k = np.cumsum(gen.integers(0, 8, size=n))
        net = np.where(gen.random(n) < 0.5, -1.0, 1.0) * (1 + gen.random(n))
        rej += _rejects(net, k, 17, f"CAL-A-{i}")
    assert rej / reps <= _binom_upper(lco.ALPHA, reps)


def test_calibration_b_dependence_inside_h_is_not_flagged() -> None:
    reps = 150
    gen = np.random.default_rng(424242)
    rej_n2 = rej_n0 = 0
    for i in range(reps):
        cohorts, size = 50, 4                     # 4 trades exit the same session and share one outcome
        sign = np.repeat(np.where(gen.random(cohorts) < 0.5, -1.0, 1.0), size)
        net = sign * (1 + gen.random(cohorts * size))
        k = np.repeat(np.arange(cohorts) * 5, size)
        rej_n2 += _rejects(net, k, 17, f"CAL-B-{i}")
        rej_n0 += _rejects(net, k, 17, f"CAL-B-{i}", null="n0")
    assert rej_n2 / reps <= _binom_upper(lco.ALPHA, reps)
    assert rej_n0 / reps >= 0.25                  # the naive slot permutation over-rejects local dependence


def test_calibration_c_dependence_beyond_h_is_detected() -> None:
    reps = 60
    gen = np.random.default_rng(777)
    rej = 0
    for i in range(reps):
        n = 200
        net = np.where(gen.random(n) < 0.5, -1.0, 1.0) * (1 + gen.random(n))
        net[80:110] = -np.abs(net[80:110])        # 30 consecutive losses spanning 90 sessions >> h = 17
        k = np.arange(n) * 3
        rej += _rejects(net, k, 17, f"CAL-C-{i}")
    assert rej / reps >= 0.9


# ================================================================ runner (scripts/loss_clustering_overlap.py)
# These tests read the pinned artifacts and exercise the integrity helpers and the analysis core on SYNTHETIC
# inputs. None of them runs the real-data N2/N0 Monte Carlo.

import importlib.util
import json
import shutil
import socket
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("lco_run", ROOT / "scripts" / "loss_clustering_overlap.py")
run_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(run_mod)


def test_runner_frozen_identity() -> None:
    assert run_mod.SPEC_PATH == "docs/loss-clustering-overlap-v1-spec-2026-11-21.md"
    assert run_mod.SPEC_COMMIT == "7387af800a5375dd2820511dfc362b59efa7ea58"
    assert run_mod.N_SIM == 20_000
    assert run_mod.V1_RUN == "artifacts/loss_clustering_diagnostic/loss-clustering-v1_20261120T212809Z"
    assert run_mod.OBSERVED_V1 == {"P1": {"S1": 26, "S2": 7, "S3": 20}, "P2": {"S1": 9, "S2": 4, "S3": 15}}
    assert run_mod.STRUCTURE_PINNED == {
        "P1": {"n": 214, "overlapping_pairs": 964, "max_open_at_entry": 10, "components": 3,
               "median_hold_sessions": 17.0, "h_star": 17},
        "P2": {"n": 142, "overlapping_pairs": 529, "max_open_at_entry": 8, "components": 6,
               "median_hold_sessions": 18.5, "h_star": 19}}


def test_cli_has_no_simulation_count_option() -> None:
    opts = {a.dest for a in run_mod.build_parser()._actions}
    assert opts == {"help", "out", "run_id"}


def test_spec_identity_check_real_and_tampered(tmp_path) -> None:
    assert lc.all_true(run_mod.verify_spec(ROOT))
    (tmp_path / "docs").mkdir()
    p = tmp_path / run_mod.SPEC_PATH
    shutil.copy(ROOT / run_mod.SPEC_PATH, p)
    p.write_bytes(p.read_bytes() + b"x")
    assert run_mod.verify_spec(tmp_path)["sha256_lf"] is False


def test_i1_sources_and_v1_artifacts_verify_and_tamper_fails(tmp_path) -> None:
    assert lc.all_true(run_mod.verify_inputs(ROOT))
    for rel in (run_mod.lcd.SOURCE_RUN, run_mod.V1_RUN):
        shutil.copytree(ROOT / rel, tmp_path / rel)
    f = tmp_path / run_mod.V1_RUN / "iid_benchmark.json"
    f.write_bytes(f.read_bytes() + b" ")
    assert not lc.all_true(run_mod.verify_inputs(tmp_path))


def test_i2_frozen_paths_clean_since_spec_commit() -> None:
    assert lc.all_true(run_mod.frozen_unchanged())
    assert "backtest/loss_clustering.py" in run_mod.FROZEN_PATHS
    assert "artifacts/loss_clustering_diagnostic" in run_mod.FROZEN_PATHS
    assert run_mod.SPEC_PATH in run_mod.FROZEN_PATHS


@pytest.fixture(scope="module")
def real_inputs():
    return run_mod.load_inputs(ROOT)


def _replace(inputs, period, **kw):
    return {**inputs, "periods": {**inputs["periods"], period: {**inputs["periods"][period], **kw}}}


def test_inputs_align_with_v1_sequence(real_inputs) -> None:
    for p in ("P1", "P2"):
        d = real_inputs["periods"][p]
        assert len(d["seq"]) == len(d["exit_k"]) == len(d["hold_sessions"])
        assert np.issubdtype(np.asarray(d["exit_k"]).dtype, np.integer)
    assert real_inputs["h_star"] == {"P1": 17, "P2": 19}


def test_i3_universe_and_trade_set_real_and_perturbed(real_inputs) -> None:
    assert lc.all_true(run_mod.universe_and_trades_ok(real_inputs, ROOT))
    seq = real_inputs["periods"]["P2"]["seq"].copy()
    seq.loc[0, "symbol"] = "ZZZZ"
    assert not lc.all_true(run_mod.universe_and_trades_ok(_replace(real_inputs, "P2", seq=seq), ROOT))


def test_i5_no_future_data(real_inputs) -> None:
    assert lc.all_true(run_mod.no_future_data(real_inputs))
    seq = real_inputs["periods"]["P2"]["seq"].copy()
    seq.loc[len(seq) - 1, "exit_ts"] = pd.Timestamp("2026-06-03 04:00", tz="UTC")
    assert not lc.all_true(run_mod.no_future_data(_replace(real_inputs, "P2", seq=seq)))


def test_i8_observed_statistics_equal_v1(real_inputs) -> None:
    assert lc.all_true(run_mod.observed_equal_v1(real_inputs))


def test_i9_slot_hash_deterministic_and_sensitive(real_inputs) -> None:
    h = run_mod.slot_hash(real_inputs)
    assert h == run_mod.slot_hash(run_mod.load_inputs(ROOT))
    k = real_inputs["periods"]["P1"]["exit_k"].copy()
    k[0] += 1
    assert run_mod.slot_hash(_replace(real_inputs, "P1", exit_k=k)) != h


def test_i10_structure_and_h_star_on_real_data(real_inputs) -> None:
    got = run_mod.structure(real_inputs)
    assert got == run_mod.STRUCTURE_PINNED
    assert {p: got[p]["h_star"] for p in got} == lco.H_STAR_FROZEN == {"P1": 17, "P2": 19}
    assert lc.all_true(run_mod.structure_ok(real_inputs))


def test_v1_iid_pvalues_and_hits_read_from_artifacts() -> None:
    v1 = run_mod.v1_pvalues(ROOT)
    assert v1 == {"P1": {"S1": 0.0, "S2": 0.1095, "S3": 0.00025}, "P2": {"S1": 0.10155, "S2": 0.1179, "S3": 0.32975}}
    assert (lco.hits(v1["P1"]), lco.hits(v1["P2"])) == (2, 0)


# ---------------------------------------------------------------- analysis core on synthetic inputs

def _synthetic_inputs(seed=5):
    gen = np.random.default_rng(seed)
    periods = {}
    for p, n in (("P1", 60), ("P2", 45)):
        net = np.where(gen.random(n) < 0.5, -1.0, 1.0) * (1 + gen.random(n))
        exit_k = np.sort(gen.integers(0, 600, size=n)).astype(np.int64)
        ts = pd.Timestamp("2020-01-06 05:00", tz="UTC") + pd.to_timedelta(exit_k, unit="D")
        seq = pd.DataFrame({"source_row": np.arange(n), "period": p, "symbol": "AAA",
                            "entry_ts": ts - pd.Timedelta(days=3), "exit_ts": ts, "r": net, "net_r": net,
                            "spy_regime": "NEUTRAL"})
        seq["win"], seq["loss"] = seq["net_r"] > 0, seq["net_r"] < 0
        periods[p] = {"seq": seq[list(lc.SEQUENCE_COLUMNS)], "exit_k": exit_k,
                      "hold_sessions": gen.integers(1, 40, size=n)}
    return {"periods": periods, "h_star": {"P1": 17, "P2": 19}}


V1_SYN = {"P1": {"S1": 0.01, "S2": 0.5, "S3": 0.01}, "P2": {"S1": 0.5, "S2": 0.5, "S3": 0.5}}


def test_analyze_files_and_determinism() -> None:
    inp = _synthetic_inputs()
    a = run_mod.analyze(inp, V1_SYN, n_sim=60)
    b = run_mod.analyze(_synthetic_inputs(), V1_SYN, n_sim=60)
    assert set(a["files"]) == {"overlap_structure_P1.json", "overlap_structure_P2.json", "blocks_P1_h17.csv",
                               "blocks_P2_h19.csv", "null_summary.json", "comparison.csv", "p_values.json"}
    assert a["files"] == b["files"]
    assert a["multiset_preserved"] == {
        p: {"N0": True, **{f"N2_h{h}": True for h in (inp["h_star"][p], *lco.H_GRID)}} for p in ("P1", "P2")}


def test_analyze_uses_frozen_seed_streams() -> None:
    inp = _synthetic_inputs()
    a = run_mod.analyze(inp, V1_SYN, n_sim=40)
    net = inp["periods"]["P1"]["seq"]["net_r"].to_numpy()
    sims = lco.n2_simulate(net, inp["periods"]["P1"]["exit_k"], 17, "P1", n_sim=40)
    assert a["pvalues"]["n2_h_star"]["P1"] == lco.primary_pvalues(net, sims)
    assert set(a["pvalues"]["n2_grid"]["P1"]) == {str(h) for h in lco.H_GRID}
    assert a["pvalues"]["n0"]["P2"] == lco.primary_pvalues(
        inp["periods"]["P2"]["seq"]["net_r"].to_numpy(),
        lco.n0_simulate(inp["periods"]["P2"]["seq"]["net_r"].to_numpy(), "P2", n_sim=40))


def test_decision_uses_h_star_only_and_grid_is_descriptive() -> None:
    pv = {"n2_h_star": {p: {"S1": 0.5, "S2": 0.5, "S3": 0.5} for p in ("P1", "P2")},
          "n2_grid": {p: {str(h): {"S1": 0.0, "S2": 0.0, "S3": 0.0} for h in lco.H_GRID} for p in ("P1", "P2")}}
    d = run_mod.decision(pv, V1_SYN, integrity_ok=True)
    assert d["label"] == "CLUSTERING_CONSISTENT_WITH_LOCAL_DEPENDENCE_NULL"
    assert d["qualifier"] == "H_SENSITIVE"
    assert d["k"] == {"P1": 0, "P2": 0} and d["v"] == {"P1": 2, "P2": 0}


def test_integrity_failure_forces_invalid_label() -> None:
    pv = {"n2_h_star": {p: {"S1": 0.0, "S2": 0.0, "S3": 0.0} for p in ("P1", "P2")},
          "n2_grid": {p: {str(h): {"S1": 0.0, "S2": 0.0, "S3": 0.0} for h in lco.H_GRID} for p in ("P1", "P2")}}
    assert run_mod.decision(pv, V1_SYN, integrity_ok=False)["label"] == "INVALID_OVERLAP_NULL"
    ok = lc.all_true({"I1": True, "I2": {"x": False}})
    assert run_mod.decision(pv, V1_SYN, integrity_ok=ok)["label"] == "INVALID_OVERLAP_NULL"


def test_decision_reproducible_from_p_values_bytes() -> None:
    a = run_mod.analyze(_synthetic_inputs(), V1_SYN, n_sim=40)
    d = run_mod.decision(a["pvalues"], V1_SYN, integrity_ok=True)
    assert run_mod.recompute_label(a["files"]["p_values.json"], V1_SYN, integrity_ok=True) == d["label"]


def test_run_executes_inside_network_block(tmp_path, monkeypatch) -> None:
    seen = []

    def spy(*a, **k):
        try:
            socket.socket()
            seen.append(False)
        except run_mod.lcd.NetworkBlocked:
            seen.append(True)
        return {}

    monkeypatch.setattr(run_mod, "_run", spy)
    run_mod.run(tmp_path, run_id="spy")
    assert seen == [True]
    s = socket.socket()                           # restored afterwards
    s.close()


def test_i8_v1_iid_recomputation_equals_v1_artifacts(real_inputs) -> None:
    # Re-runs the v1 iid benchmark with v1 code and seeds (as the v1 tests do); not the N2/N0 Monte Carlo.
    assert lc.all_true(run_mod.v1_reproduced(real_inputs, ROOT))


def test_run_plumbing_with_stubbed_analysis(tmp_path, monkeypatch) -> None:
    """Full _run path (integrity, two passes, I12, writes) with the N2/N0 simulation replaced by a synthetic stub."""
    seen_n_sim = []
    real_analyze = run_mod.analyze

    def stub(inputs, v1p, n_sim=run_mod.N_SIM):
        seen_n_sim.append(n_sim)
        return real_analyze(_synthetic_inputs(), v1p, n_sim=20)

    monkeypatch.setattr(run_mod, "analyze", stub)
    res = run_mod.run(tmp_path, run_id="stub-run")
    assert seen_n_sim == [20_000, 20_000]                 # production contract reaches both passes
    d = tmp_path / "stub-run"
    assert sorted(f.name for f in d.iterdir()) == sorted([
        "overlap_structure_P1.json", "overlap_structure_P2.json", "blocks_P1_h17.csv", "blocks_P2_h19.csv",
        "null_summary.json", "comparison.csv", "p_values.json", "decision.json", "config.json", "report.md"])
    cfg = json.loads((d / "config.json").read_text(encoding="utf-8"))
    assert cfg["integrity_ok"] is True and res["integrity_ok"] is True, cfg["integrity"]
    assert cfg["n_sim"] == 20_000 and cfg["h_star"] == {"P1": 17, "P2": 19}
    assert cfg["spec"]["commit"] == run_mod.SPEC_COMMIT
    dec = json.loads((d / "decision.json").read_text(encoding="utf-8"))
    assert dec["label"] == res["label"] == run_mod.recompute_label(
        (d / "p_values.json").read_bytes(), run_mod.v1_pvalues(ROOT), integrity_ok=True)
    assert run_mod.GUARDRAIL in (d / "report.md").read_text(encoding="utf-8")


def test_run_marks_invalid_when_integrity_fails(tmp_path, monkeypatch) -> None:
    real_analyze = run_mod.analyze
    monkeypatch.setattr(run_mod, "analyze", lambda i, v, n_sim=run_mod.N_SIM: real_analyze(_synthetic_inputs(), v, 20))
    monkeypatch.setattr(run_mod, "no_future_data", lambda inputs: {"P2_exit_le_cutoff": False})
    res = run_mod.run(tmp_path, run_id="bad-run")
    assert res["integrity_ok"] is False and res["label"] == "INVALID_OVERLAP_NULL"
    dec = json.loads((tmp_path / "bad-run" / "decision.json").read_text(encoding="utf-8"))
    assert dec["label"] == "INVALID_OVERLAP_NULL"
