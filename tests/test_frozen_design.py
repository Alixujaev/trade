"""tests/test_frozen_design.py: the frozen 120-date replay design (pinned calendar only; no network, no replay)."""

from __future__ import annotations

from datetime import date
import json

import pytest

from thesis.canonical import canonical_bytes
from thesis.experiment_design import protocol_boundary_close, robustness_v1
from thesis.frozen_design import (FrozenDesignError, N_DATES, NAME, SEED, design_hash, experiment_id, generate,
                                  verify_frozen, write_frozen)
from thesis.replay import fixture_expiry
from thesis.sample_design import market_time


@pytest.fixture(scope="module")
def spec():
    return generate()


@pytest.fixture(scope="module")
def frozen(tmp_path_factory, spec):
    p = tmp_path_factory.mktemp("design") / f"{NAME}.json"
    write_frozen(p)
    return p


def test_deterministic_selection_and_canonical_bytes(spec):
    again = generate()
    assert again == spec and canonical_bytes(again) == canonical_bytes(spec)
    assert design_hash(again) == spec["design_hash"] == design_hash(spec)


def test_exact_120_dates_and_3000_replays(spec):
    assert len(spec["dates"]) == N_DATES == 120 and spec["expected_dates"] == 120
    assert len(spec["universe"]) == 25 and len(set(spec["universe"])) == 25 and spec["benchmarks"] == ["SPY"]
    assert spec["expected_replay_count"] == 3000 == len(spec["dates"]) * len(spec["universe"])
    sessions = [d["session"] for d in spec["dates"]]
    assert len(set(sessions)) == 120 and sessions == sorted(sessions)
    assert spec["seed"] == SEED == "replay-sample-design-v1" and spec["experiment_id"] == experiment_id()


def test_no_overlap_horizon_and_boundary(spec):
    bclose = protocol_boundary_close(date(2026, 6, 2))
    prev = None
    for d in spec["dates"]:
        day = date.fromisoformat(d["session"])
        exp = fixture_expiry(market_time(day), 10)
        assert json.loads(canonical_bytes(exp)) == d["expiry"] and exp <= bclose
        if prev is not None:
            assert day > prev                                         # strictly after previous expiry session
        prev = exp.astimezone(market_time(day).tzinfo).date()
    assert spec["boundary"]["session"] == "2026-06-02" and spec["outcome_horizon_sessions"] == 10


def test_primary_metric_denominator(spec):
    pm = spec["primary_metric"]
    assert pm["formula"] == "TARGET_HIT / (TARGET_HIT + INVALIDATED)"
    assert pm["denominator"] == ["TARGET_HIT", "INVALIDATED"]
    assert {"EXPIRED", "AMBIGUOUS"} <= set(pm["excluded_from_denominator"])
    assert "NOT a win rate" in pm["interpretation"]
    assert {m["name"] for m in spec["secondary_metrics"]} >= {"TARGET_HIT_SHARE", "INVALIDATED_SHARE",
                                                              "EXPIRED_SHARE", "AMBIGUOUS_SHARE",
                                                              "TARGET_VS_INVALIDATED_BY_DATE", "DATE_CLUSTERED_CI95"}


def test_verify_round_trip_and_experiment_design(frozen, spec):
    s, d = verify_frozen(frozen, spec["design_hash"])
    assert s == spec and len(d.universe) * len(d.market_times) == 3000
    assert [x.isoformat() for x in d.sessions] == [x["session"] for x in spec["dates"]]
    assert all(mt.hour == 17 for mt in d.market_times)
    with pytest.raises(FileExistsError):                              # write-once
        write_frozen(frozen)


def _tamper(tmp_path, spec, mutate, rehash):
    s = json.loads(canonical_bytes(spec))
    mutate(s)
    if rehash:
        s["design_hash"] = design_hash(s)
    p = tmp_path / "t.json"
    p.write_bytes(canonical_bytes(s))
    return p, s["design_hash"]


def test_tampered_design_detected(tmp_path, spec, frozen):
    p, _ = _tamper(tmp_path, spec, lambda s: s["dates"][5].update(session="2020-01-02"), rehash=False)
    with pytest.raises(FrozenDesignError, match="tampered"):
        verify_frozen(p, spec["design_hash"])
    with pytest.raises(FrozenDesignError, match="expected"):
        verify_frozen(frozen, "0" * 64)
    raw = frozen.read_bytes()
    q = tmp_path / "ws.json"
    q.write_bytes(raw + b"\n")
    with pytest.raises(FrozenDesignError, match="canonical"):
        verify_frozen(q, spec["design_hash"])


def test_future_run_cannot_silently_change_frozen_dates(tmp_path, spec):
    # even a self-consistent re-hashed file with one date moved is refused: it no longer matches the rules
    def move(s):
        d = s["dates"][7]
        d["session"] = "2019-12-31" if d["session"] != "2019-12-31" else "2019-12-30"
    p, h = _tamper(tmp_path, spec, move, rehash=True)
    with pytest.raises(FrozenDesignError):
        verify_frozen(p, h)
    # dropping a date (119) and changing the replay count are refused too
    p2, h2 = _tamper(tmp_path, spec, lambda s: (s["dates"].pop(), s.update(expected_replay_count=2975)), rehash=True)
    with pytest.raises(FrozenDesignError, match="120"):
        verify_frozen(p2, h2)
    p3, h3 = _tamper(tmp_path, spec, lambda s: s["primary_metric"].update(denominator=["TARGET_HIT", "INVALIDATED",
                                                                                        "EXPIRED"]), rehash=True)
    with pytest.raises(FrozenDesignError, match="denominator"):
        verify_frozen(p3, h3)


def test_pilot_refuses_frozen_design_without_or_with_wrong_hash(capsys):
    from scripts.pilot_replay_alpaca import main
    assert main(["--live", "--design", NAME]) == 2
    assert "requires --design-sha256" in capsys.readouterr().err
    assert main(["--live", "--design", NAME, "--design-sha256", "0" * 64]) == 2      # file absent or hash wrong
    assert "FROZEN DESIGN REJECTED" in capsys.readouterr().err


def test_robustness_v1_selection_unchanged():
    d = robustness_v1()
    assert len(d.sessions) == 28 and d.sessions[0] == date(2019, 1, 15) and d.sessions[-1] == date(2025, 12, 9)
