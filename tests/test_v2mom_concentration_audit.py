"""tests/test_v2mom_concentration_audit.py: V2-MOM concentration audit (scripts/v2mom_concentration_audit.py),
synthetic data only. No DAY-19/DAY-21 artifact, snapshot, provider or market data is read.
"""

from __future__ import annotations

from fractions import Fraction
import hashlib
import json
from pathlib import Path

import pytest

from scripts import v2mom_concentration_audit as au
from scripts.day29_stability import EQUITY_HEADER, Segment

SESS = ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05", "2025-01-02", "2025-01-03"]


def test_daily_series_sum_c_equals_total_return_difference():
    e_m = [101.0, 99.5, 104.25, 104.0, 110.0, 112.5]
    e_b = [100.5, 100.0, 101.0, 102.75, 103.0, 101.5]
    ds = au.daily_series(SESS, e_m, e_b, 100.0)
    assert sum(ds["c_exact"], Fraction(0)) == (Fraction(112.5) - Fraction(101.5)) / 100
    assert ds["r_mom"][0] == pytest.approx(0.01) and ds["r_b1"][0] == pytest.approx(0.005)
    assert ds["a"] == [m - b for m, b in zip(ds["r_mom"], ds["r_b1"])]


def test_day_stats_counts_and_extremes():
    x = [0.02, -0.01, 0.0, 0.03, -0.04, 0.01]
    st = au.day_stats(SESS, x)
    assert (st["positive_days"], st["negative_days"], st["zero_days"]) == (3, 2, 1)
    assert st["max"] == {"session": "2024-01-05", "value": 0.03}
    assert st["min"] == {"session": "2025-01-02", "value": -0.04}
    assert st["median"] == pytest.approx(0.005)
    assert st["gross_positive"] + st["gross_negative"] == pytest.approx(st["sum"])


def test_day_removal_reconciles_and_handles_short_side():
    x = [0.02, -0.01, 0.0, 0.03, -0.04, 0.01]
    r = au.day_removal(SESS, x, ks=(1, 3, 5))
    assert r["best"]["1"]["sessions"] == ["2024-01-05"]
    assert r["best"]["3"]["sessions"] == ["2024-01-05", "2024-01-02", "2025-01-03"]
    assert r["best"]["5"]["k_available"] == 3                      # zero days are never "positive"
    assert r["worst"]["3"]["sessions"] == ["2025-01-02", "2024-01-03"]
    for side in ("best", "worst"):
        for v in r[side].values():
            assert v["removed_sum"] + v["remaining_net"] == pytest.approx(r["net"], abs=1e-15)
    assert r["best"]["3"]["years"] == {"2024": 2, "2025": 1}


def test_ties_break_in_ascii_order():
    assert au.rank_desc({"BBB": 1.0, "AAA": 1.0, "CCC": 2.0}) == ["CCC", "AAA", "BBB"]
    r = au.day_removal(["2024-01-03", "2024-01-02"], [0.01, 0.01], ks=(1,))
    assert r["best"]["1"]["sessions"] == ["2024-01-02"]


def test_ticker_concentration_and_leave_out():
    uni = ["AAA", "BBB", "CCC", "DDD", "EEE", "FFF"]
    mom = {"AAA": 600.0, "BBB": 300.0, "CCC": -100.0, "DDD": 200.0, "EEE": 0.0}     # FFF never held
    b1 = {t: 50.0 for t in uni}
    t = au.ticker_concentration(mom, b1, uni, 1000.0, ks=(1, 2, 5), bottom_n=2)
    assert t["mom_total_pnl"] == 1000.0 and t["b1_total_pnl"] == 300.0
    assert t["tickers_never_held"] == ["FFF"]
    assert t["top"]["1"] == {"tickers": ["AAA"], "pnl": 600.0, "share_of_net": 0.6, "share_of_gross_positive": 6 / 11}
    assert t["top"]["2"]["tickers"] == ["AAA", "BBB"]
    assert [r["ticker"] for r in t["bottom"]] == ["CCC", "FFF"]
    lo = t["leave_out"]["2"]
    assert lo["mom_residual_pnl"] == 100.0
    assert lo["excess_vs_b1_full"] == pytest.approx((100.0 - 300.0) / 1000.0)
    assert lo["excess_vs_b1_minus_same_tickers"] == pytest.approx((100.0 - 200.0) / 1000.0)
    assert t["top2_abs_share"] == pytest.approx(900 / 1200)
    assert sum(r["pnl"] for r in t["rows"]) == t["mom_total_pnl"]


def test_ticker_outside_universe_is_refused():
    with pytest.raises(au.AuditError):
        au.ticker_concentration({"ZZZ": 1.0}, {"AAA": 1.0}, ["AAA"], 100.0)


def _tree(tmp_path: Path, tamper: bool = False) -> Segment:
    seg = Segment("syn", "runs", SESS[0], SESS[-1], len(SESS), "MOM", "B1")
    pins = {}
    for run, eq in (("MOM", [101.0, 99.5, 104.25, 104.0, 110.0, 112.5]),
                    ("B1", [100.5, 100.0, 101.0, 102.75, 103.0, 101.5])):
        d = tmp_path / "runs" / run / "5bps"
        d.mkdir(parents=True)
        rows = "".join(f"{s},np.float64({v!r}),np.float64(1.0),1\n" for s, v in zip(SESS, eq))
        (d / "equity.csv").write_bytes(f"{EQUITY_HEADER}\n{rows}".encode())
        (d / "metrics.json").write_bytes(json.dumps({"ending_equity": eq[-1], "starting_capital": 100.0}).encode())
        for f in ("equity.csv", "metrics.json"):
            pins[f"{run}/5bps/{f}"] = hashlib.sha256((d / f).read_bytes()).hexdigest()
    if tamper:
        pins["B1/5bps/equity.csv"] = "0" * 64
    s = json.dumps({"segment": {"first": seg.first, "last": seg.last, "sessions": seg.sessions},
                    "result_files_sha256": pins}).encode()
    (tmp_path / "runs" / "run_summary.json").write_bytes(s)
    (tmp_path / "runs" / "run_provenance.json").write_text(json.dumps({"run_summary_sha256": hashlib.sha256(s).hexdigest()}))
    return seg


def test_load_segment_verifies_pins(tmp_path):
    out = au.load_segment(tmp_path, _tree(tmp_path), "5bps")
    assert out["mom"]["equity"][-1] == 112.5 and out["mom"]["sessions"] == SESS


def test_pin_mismatch_aborts(tmp_path):
    with pytest.raises(au.AuditError, match="pin mismatch"):
        au.load_segment(tmp_path, _tree(tmp_path, tamper=True), "5bps")


def test_malformed_cell_is_rejected(tmp_path):
    seg = _tree(tmp_path)
    p = tmp_path / "runs" / "MOM" / "5bps" / "equity.csv"
    with pytest.raises(ValueError):
        au._parse_equity(p.read_bytes().replace(b"np.float64(101.0)", b"np.float64(nan)"))
    assert seg.sessions == 6


def test_crlf_checkout_accepted_only_if_lf_bytes_match_pin(tmp_path):
    lf = b"a\nb\n"
    (tmp_path / "f.txt").write_bytes(lf.replace(b"\n", b"\r\n"))
    pin = {"k": hashlib.sha256(lf).hexdigest()}
    assert au._read_pinned(tmp_path, "f.txt", pin, "k") == lf
    assert au.PIN_FORMS["f.txt"] == "crlf_to_lf"
    with pytest.raises(au.AuditError, match="pin mismatch"):
        au._read_pinned(tmp_path, "f.txt", {"k": hashlib.sha256(b"a\nc\n").hexdigest()}, "k")
