"""tools/ibkr_readonly_spike.py: READ-ONLY TWS API (ibapi) observation spike. Not an adapter, not production code.

Purpose: confirm, against the INSTALLED official `ibapi` SDK, the callback signatures and that a paper account's
open orders / executions / commissions / positions / account summary can be read. Nothing here places, modifies or
cancels an order, and nothing imports execution/, ai_agent/ or any repository trading code.

Environment: runs only in the separate SDK venv (ibapi 10.50.2 pins protobuf==5.29.5, which conflicts with the main
.venv's protobuf 7.36.0). The main repository .venv and requirements files are not touched.

Modes:
    python tools/ibkr_readonly_spike.py --introspect
        no network: prints the installed SDK version and the actual EWrapper / EClient signatures as JSON.
    python tools/ibkr_readonly_spike.py --port 7497 [--client-id 917] [--out C:/path/outside/repo/events.jsonl]
        MANUAL: connects to a local TWS / IB Gateway (loopback only), issues only the read-only requests in
        READ_ONLY_REQUESTS, records every callback verbatim, then disconnects.

Safety layers:
1. Only the requests in READ_ONLY_REQUESTS are ever sent (reqCurrentTime, reqManagedAccts, reqAccountSummary,
   reqAllOpenOrders, reqPositions, reqExecutions, plus cancelAccountSummary / cancelPositions to end those two
   subscriptions). reqOpenOrders / reqAutoOpenOrders are not used: with clientId 0 they bind TWS orders to the API.
2. ReadOnlyClient overrides every order-mutating EClient method to raise MutationForbidden before anything is sent.
3. clientId 0 is refused; the host must be loopback.
4. Recommended outside this script: enable "Read-Only API" in TWS / IB Gateway API settings.

Recording: one JSON object per callback, args by the SDK's own parameter names (bound with inspect.signature of the
installed EWrapper method), values serialised verbatim (Decimal -> {"__decimal__": str}, SDK objects -> their
attribute dict with "__type__"). No normalisation or interpretation. Exception (repository rule, IBKR observation
doc §5: never record full account numbers): account identifiers are masked to the last 4 characters and the event
lists which fields were masked. Output goes to stdout or to a file OUTSIDE the repository (raw account data).
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from decimal import Decimal
import inspect
import json
from pathlib import Path
import sys
import threading
import time

REPO_ROOT = Path(__file__).resolve().parent.parent
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

# callback name -> raw event category
CALLBACKS = {
    "connectAck": "CONNECT", "nextValidId": "CONNECT", "managedAccounts": "CONNECT", "currentTime": "CONNECT",
    "connectionClosed": "CONNECT",
    "error": "ERROR",
    "openOrder": "OPEN_ORDER", "openOrderEnd": "OPEN_ORDER",
    "orderStatus": "ORDER_STATUS",
    "execDetails": "EXECUTION", "execDetailsEnd": "EXECUTION",
    "commissionAndFeesReport": "COMMISSION",
    "position": "POSITION", "positionEnd": "POSITION",
    "accountSummary": "MESSAGE", "accountSummaryEnd": "MESSAGE",
}
INTROSPECT_CLIENT = ("connect", "disconnect", "isConnected", "run", "startApi", "reqCurrentTime", "reqManagedAccts",
                     "reqAccountSummary", "cancelAccountSummary", "reqAllOpenOrders", "reqOpenOrders",
                     "reqAutoOpenOrders", "reqPositions", "cancelPositions", "reqExecutions", "placeOrder",
                     "cancelOrder", "reqGlobalCancel")
READ_ONLY_REQUESTS = ("reqCurrentTime", "reqManagedAccts", "reqAccountSummary", "cancelAccountSummary",
                      "reqAllOpenOrders", "reqPositions", "cancelPositions", "reqExecutions")
# EClient methods that create, change, cancel or bind orders / exercise / change account state. All are blocked.
MUTATING_METHODS = ("placeOrder", "cancelOrder", "reqGlobalCancel", "exerciseOptions", "reqAutoOpenOrders",
                    "reqOpenOrders", "replaceFA", "placeOrderProtoBuf", "cancelOrderProtoBuf",
                    "globalCancelProtoBuf", "exerciseOptionsProtoBuf")
ACCOUNT_FIELDS = frozenset({"account", "acctNumber", "accountsList", "acctCode"})
ACCOUNT_SUMMARY_TAGS = "NetLiquidation,TotalCashValue,SettledCash,AvailableFunds,BuyingPower,GrossPositionValue"
END_MARKERS = ("accountSummaryEnd", "openOrderEnd", "positionEnd", "execDetailsEnd")
REQ_ACCOUNT_SUMMARY, REQ_EXECUTIONS = 9001, 9002


class MutationForbidden(RuntimeError):
    """An order-mutating EClient method was called in the read-only spike."""


def mask_account(v: str) -> str:
    return ",".join(("****" + p[-4:]) if p else p for p in v.split(",")) if isinstance(v, str) else v


def jsonable(v, masked: list[str], path: str = ""):
    """Verbatim JSON-safe form. Only account identifiers are masked (and listed in `masked`)."""
    if isinstance(v, Decimal):
        return {"__decimal__": str(v)}
    if isinstance(v, float):
        return v if v == v and v not in (float("inf"), float("-inf")) else {"__float__": repr(v)}
    if v is None or isinstance(v, (bool, int, str)):
        return v
    if isinstance(v, (list, tuple)):
        return [jsonable(x, masked, f"{path}/{i}") for i, x in enumerate(v)]
    if isinstance(v, dict):
        return {str(k): jsonable(x, masked, f"{path}/{k}") for k, x in v.items()}
    if hasattr(v, "__dict__"):
        out = {"__type__": type(v).__name__}
        for k, x in vars(v).items():
            if k in ACCOUNT_FIELDS and isinstance(x, str) and x:
                masked.append(f"{path}/{k}")
                x = mask_account(x)
            out[k] = jsonable(x, masked, f"{path}/{k}")
        return out
    return {"__repr__": repr(v)}


def introspect() -> dict:
    import ibapi
    from ibapi.client import EClient
    from ibapi.wrapper import EWrapper

    def sig(cls, name):
        f = getattr(cls, name, None)
        if f is None:
            return None
        return {"signature": str(inspect.signature(f)),
                "params": [p for p in inspect.signature(f).parameters if p != "self"],
                "source": Path(inspect.getsourcefile(f)).name + ":" + str(inspect.getsourcelines(f)[1])}

    names = list(CALLBACKS) + ["commissionReport", "orderStatusProtoBuf", "executionDetailsProtoBuf",
                               "commissionAndFeesReportProtoBuf", "errorProtoBuf"]
    return {"ibapi_version": ibapi.get_version_string(), "ibapi_file": ibapi.__file__,
            "python": sys.version.split()[0],
            "wrapper": {n: sig(EWrapper, n) for n in names},
            "client": {n: sig(EClient, n) for n in INTROSPECT_CLIENT}}


def read_only_client_class():
    """EClient subclass whose order-mutating methods raise before anything is sent."""
    from ibapi.client import EClient

    def _blocked(name):
        def f(self, *a, **k):
            raise MutationForbidden(f"{name} is forbidden in the read-only spike")
        f.__name__ = name
        return f

    return type("ReadOnlyClient", (EClient,), {n: _blocked(n) for n in MUTATING_METHODS})


def guard_selfcheck() -> dict:
    """No network: every mutating method of a fresh ReadOnlyClient must raise MutationForbidden."""
    from ibapi.wrapper import EWrapper
    c = read_only_client_class()(EWrapper())
    out = {}
    for n in MUTATING_METHODS:
        try:
            getattr(c, n)(0, None, None)
            out[n] = "NOT_BLOCKED"
        except MutationForbidden:
            out[n] = "BLOCKED"
        except Exception as e:  # noqa: BLE001
            out[n] = f"OTHER:{type(e).__name__}"
    return out


def run_spike(host: str, port: int, client_id: int, out_path: Path | None, timeout_s: float) -> dict:
    from ibapi.execution import ExecutionFilter
    from ibapi.wrapper import EWrapper

    if host not in LOOPBACK_HOSTS:
        raise SystemExit(f"refusing non-loopback host {host!r}")
    if client_id == 0:
        raise SystemExit("clientId 0 is refused (it binds TWS-owned orders to the API client)")
    if out_path is not None:
        out_path = out_path.resolve()
        if REPO_ROOT in out_path.parents:
            raise SystemExit("raw account events must be written outside the repository")

    sink = out_path.open("a", encoding="utf-8", newline="\n") if out_path else sys.stdout
    lock = threading.Lock()
    seen: dict[str, int] = {}
    state = {"seq": 0}

    def record(category: str, callback: str, args: dict) -> None:
        masked: list[str] = []
        if callback == "managedAccounts":
            args = dict(args, accountsList=mask_account(args["accountsList"]))
            masked.append("/accountsList")
        if callback in ("accountSummary", "position") and isinstance(args.get("account"), str):
            args = dict(args, account=mask_account(args["account"]))
            masked.append("/account")
        row = {"seq": state["seq"], "captured_at_utc": datetime.now(timezone.utc).isoformat(),
               "monotonic_ns": time.monotonic_ns(), "category": category, "callback": callback,
               "args": jsonable(args, masked), "masked_fields": masked}
        with lock:
            state["seq"] += 1
            seen[callback] = seen.get(callback, 0) + 1
            sink.write(json.dumps(row, sort_keys=True) + "\n")
            sink.flush()

    def make(name: str, category: str):
        sdk_sig = inspect.signature(getattr(EWrapper, name))

        def cb(self, *a, **k):
            bound = sdk_sig.bind(self, *a, **k)
            bound.apply_defaults()
            record(category, name, {p: v for p, v in bound.arguments.items() if p != "self"})
        cb.__name__ = name
        return cb

    Recorder = type("Recorder", (EWrapper,), {n: make(n, c) for n, c in CALLBACKS.items()})
    ReadOnlyClient = read_only_client_class()

    wrapper = Recorder()
    client = ReadOnlyClient(wrapper)
    record("MESSAGE", "spike_start", {"host": host, "port": port, "client_id": client_id,
                                      "requests": list(READ_ONLY_REQUESTS)})
    client.connect(host, port, client_id)
    loop = threading.Thread(target=client.run, name="ibapi-run", daemon=True)
    loop.start()
    t0 = time.monotonic()
    while not seen.get("nextValidId") and time.monotonic() - t0 < timeout_s and client.isConnected():
        time.sleep(0.1)
    connected = bool(seen.get("nextValidId")) and client.isConnected()
    if connected:
        client.reqCurrentTime()
        client.reqManagedAccts()
        client.reqAccountSummary(REQ_ACCOUNT_SUMMARY, "All", ACCOUNT_SUMMARY_TAGS)
        client.reqAllOpenOrders()
        client.reqPositions()
        client.reqExecutions(REQ_EXECUTIONS, ExecutionFilter())
        while time.monotonic() - t0 < timeout_s and not all(seen.get(m) for m in END_MARKERS):
            time.sleep(0.1)
        client.cancelAccountSummary(REQ_ACCOUNT_SUMMARY)
        client.cancelPositions()
        time.sleep(1.0)
    client.disconnect()
    loop.join(timeout=10)
    summary = {"connected": connected, "callback_counts": dict(sorted(seen.items())),
               "end_markers_received": {m: bool(seen.get(m)) for m in END_MARKERS},
               "disconnected": not client.isConnected(), "run_thread_stopped": not loop.is_alive()}
    record("MESSAGE", "spike_summary", summary)
    if out_path:
        sink.close()
    return summary


def main() -> None:
    ap = argparse.ArgumentParser(description="read-only TWS API observation spike (no orders)")
    ap.add_argument("--introspect", action="store_true", help="print SDK signatures; no network")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int)
    ap.add_argument("--client-id", type=int, default=917)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--timeout", type=float, default=30.0)
    a = ap.parse_args()
    if a.introspect:
        print(json.dumps(introspect() | {"guard_selfcheck": guard_selfcheck()}, indent=1, sort_keys=True))
        return
    if a.port is None:
        ap.error("--port is required for a connection run (TWS paper 7497, IB Gateway paper 4002)")
    print(json.dumps(run_spike(a.host, a.port, a.client_id, a.out, a.timeout), sort_keys=True), file=sys.stderr)


if __name__ == "__main__":
    main()
