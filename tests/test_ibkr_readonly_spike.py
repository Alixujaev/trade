"""tests/test_ibkr_readonly_spike.py: tools/ibkr_readonly_spike.py (read-only TWS API observation spike).

Offline only. No test connects to TWS / IB Gateway; the manual connection run is
`<sdk python> tools/ibkr_readonly_spike.py --port 7497` and is never part of the default suite.

- Static tests (always run): the spike calls only allowlisted read-only EClient requests, never an order-mutating
  method, and imports no repository trading code (execution/, ai_agent/, ...).
- SDK tests: the installed `ibapi` lives in a separate venv (ibapi 10.50.2 pins protobuf==5.29.5; the main .venv has
  protobuf 7.36.0). They run `--introspect` (no network) with that interpreter via IBKR_SDK_PYTHON, default
  ~/ibkr/.venv-ibkr/Scripts/python.exe, and are skipped when it is absent.
"""

from __future__ import annotations

import ast
import json
import os
from pathlib import Path
import subprocess

import pytest

ROOT = Path(__file__).resolve().parent.parent
SPIKE = ROOT / "tools" / "ibkr_readonly_spike.py"
SRC = SPIKE.read_text(encoding="utf-8")
TREE = ast.parse(SRC)
SDK_PYTHON = Path(os.environ.get("IBKR_SDK_PYTHON", Path.home() / "ibkr" / ".venv-ibkr" / "Scripts" / "python.exe"))
EXPECTED_IBAPI_VERSION = "10.50.2"   # TWS API Stable 1050.02

READ_ONLY = {"reqCurrentTime", "reqManagedAccts", "reqAccountSummary", "cancelAccountSummary", "reqAllOpenOrders",
             "reqPositions", "cancelPositions", "reqExecutions"}
LIFECYCLE = {"connect", "disconnect", "isConnected", "run"}
FORBIDDEN_CALLS = {"placeOrder", "cancelOrder", "reqGlobalCancel", "exerciseOptions", "reqAutoOpenOrders",
                   "reqOpenOrders", "replaceFA", "reqMktData", "reqHistoricalData", "reqRealTimeBars",
                   "reqMktDepth", "reqTickByTickData", "reqScannerSubscription"}


def _client_calls() -> set[str]:
    """Attribute names called on the `client` object anywhere in the spike."""
    return {n.func.attr for n in ast.walk(TREE)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and isinstance(n.func.value, ast.Name) and n.func.value.id == "client"}


def _all_called_attrs() -> set[str]:
    return {n.func.attr for n in ast.walk(TREE) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}


# ------------------------------------------------------------------------------------------- static safety
def test_spike_calls_only_read_only_requests():
    calls = _client_calls()
    assert calls, "no client calls found: the AST check is not seeing the spike"
    assert calls <= READ_ONLY | LIFECYCLE, calls - (READ_ONLY | LIFECYCLE)


def test_place_order_is_never_called():
    assert "placeOrder" not in _all_called_attrs()
    assert ".placeOrder(" not in SRC


def test_cancel_order_is_never_called():
    assert not {"cancelOrder", "reqGlobalCancel"} & _all_called_attrs()
    assert ".cancelOrder(" not in SRC and ".reqGlobalCancel(" not in SRC


def test_no_other_mutating_or_market_data_request_is_called():
    assert not FORBIDDEN_CALLS & _all_called_attrs()


def test_spike_imports_no_repository_trading_code():
    mods = set()
    for n in ast.walk(TREE):
        if isinstance(n, ast.Import):
            mods |= {a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom) and n.module:
            mods.add(n.module.split(".")[0])
    assert not mods & {"execution", "ai_agent", "strategy", "risk", "signals", "screening", "paper", "backtest"}
    assert mods <= {"__future__", "argparse", "datetime", "decimal", "inspect", "json", "pathlib", "sys",
                    "threading", "time", "ibapi"}, mods


@pytest.mark.parametrize("name", ["BrokerPort", "ExecutionStore", "OrderUpdate", "ExecutionCore", "SubmissionGuard",
                                  "EntryOrderRequest", "UpdateKind"])
def test_spike_does_not_touch_the_execution_contract(name):
    assert name not in SRC


def test_execution_package_still_has_no_ibkr_sdk():
    src = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "execution").glob("*.py"))
    assert "ibapi" not in src and "ibkr_readonly_spike" not in src


def test_spike_refuses_client_id_zero_non_loopback_and_in_repo_output():
    assert 'client_id == 0' in SRC and "LOOPBACK_HOSTS" in SRC and "REPO_ROOT in out_path.parents" in SRC


# ------------------------------------------------------------------------------------------- installed SDK
@pytest.fixture(scope="module")
def sdk():
    if not SDK_PYTHON.exists():
        pytest.skip(f"separate ibapi venv not found at {SDK_PYTHON} (set IBKR_SDK_PYTHON)")
    r = subprocess.run([str(SDK_PYTHON), "-I", str(SPIKE), "--introspect"], capture_output=True, text=True,
                       timeout=120, encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_sdk_import_and_version(sdk):
    assert sdk["ibapi_version"] == EXPECTED_IBAPI_VERSION
    assert "site-packages" in sdk["ibapi_file"]


EXPECTED_PARAMS = {
    "orderStatus": ["orderId", "status", "filled", "remaining", "avgFillPrice", "permId", "parentId",
                    "lastFillPrice", "clientId", "whyHeld", "mktCapPrice"],
    "execDetails": ["reqId", "contract", "execution"],
    "execDetailsEnd": ["reqId"],
    "commissionAndFeesReport": ["commissionAndFeesReport"],
    "openOrder": ["orderId", "contract", "order", "orderState"],
    "openOrderEnd": [],
    "position": ["account", "contract", "position", "avgCost"],
    "positionEnd": [],
    "error": ["reqId", "errorTime", "errorCode", "errorString", "advancedOrderRejectJson"],
    "connectAck": [],
    "connectionClosed": [],
    "nextValidId": ["orderId"],
}


@pytest.mark.parametrize("name", sorted(EXPECTED_PARAMS))
def test_callback_signature_matches_installed_sdk(sdk, name):
    got = sdk["wrapper"][name]
    assert got is not None, f"EWrapper.{name} missing in the installed SDK"
    assert got["params"] == EXPECTED_PARAMS[name], got["signature"]


def test_commission_callback_is_commission_and_fees_report(sdk):
    assert sdk["wrapper"]["commissionReport"] is None          # the pre-10.x name does not exist in 10.50.2
    assert sdk["wrapper"]["commissionAndFeesReport"] is not None


def test_every_recorded_callback_exists_in_the_sdk(sdk):
    tree_callbacks = next(ast.literal_eval(n.value) for n in ast.walk(TREE) if isinstance(n, ast.Assign)
                          and any(isinstance(t, ast.Name) and t.id == "CALLBACKS" for t in n.targets))
    assert all(sdk["wrapper"].get(n) for n in tree_callbacks)


def test_read_only_requests_exist_with_expected_signatures(sdk):
    c = sdk["client"]
    assert all(c[n] is not None for n in READ_ONLY | LIFECYCLE)
    assert c["reqAccountSummary"]["params"] == ["reqId", "groupName", "tags"]
    assert c["reqExecutions"]["params"] == ["reqId", "execFilter"]
    assert c["connect"]["params"] == ["host", "port", "clientId"]


def test_runtime_guard_blocks_every_mutating_method(sdk):
    assert sdk["guard_selfcheck"] and set(sdk["guard_selfcheck"].values()) == {"BLOCKED"}, sdk["guard_selfcheck"]
