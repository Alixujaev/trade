"""acquisition/edgar/run.py: CLI for the PEAD B1 EDGAR event dataset.

    python -m acquisition.edgar.run collect [--snapshot data/oos_cache/edgar/edgar_<UTC>]   (network; resumable)
    python -m acquisition.edgar.run build --snapshot <dir> --expect-manifest-sha256 <sha>    (offline; write-once)
    python -m acquisition.edgar.run compare --a <dir> --b <dir>                              (offline)

`build` runs the offline normalisation twice in process, requires byte-identical outputs, and writes them once to
artifacts/pead_events/<snapshot id>/. `build` and `compare` refuse network sockets. No price data is read anywhere.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import sys

from acquisition.contract import ROOT_DIR
from acquisition.edgar.client import EdgarClient, EdgarFatal
from acquisition.edgar.collect import SnapshotFrozen, collect
from acquisition.edgar.contract import DATASET_ROOT, RAW_ROOT
from acquisition.edgar.normalize import build, render


def _refuse(*_a, **_k):
    raise RuntimeError("network access is forbidden in the offline EDGAR build")


def code_sha() -> dict[str, str]:
    d = ROOT_DIR / "acquisition" / "edgar"
    return {f"acquisition/edgar/{p.name}": hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(d.glob("*.py"))}


def build_once(snap: Path, sha: str) -> dict[str, bytes]:
    return render(build(snap, sha), code_sha())


def write_dataset(snap: Path, sha: str, out_root: Path = DATASET_ROOT) -> tuple[Path, dict[str, bytes]]:
    a, b = build_once(snap, sha), build_once(snap, sha)
    if a != b:
        diff = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))
        raise SystemExit(f"non-deterministic build; differing outputs: {diff}")
    out = out_root / snap.name
    if out.exists():
        raise SystemExit(f"dataset already exists (write-once): {out}")
    tmp = out_root / f".{snap.name}.tmp-{os.getpid()}"
    tmp.mkdir(parents=True)
    try:
        for name, data in a.items():
            (tmp / name).write_bytes(data)
        os.replace(tmp, out)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return out, a


def compare(a: Path, b: Path) -> dict:
    def last(p: Path) -> dict:
        out = {}
        for line in (p / "requests.jsonl").read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            out[r["url"]] = r
        return out
    la, lb = last(a), last(b)
    urls = sorted(set(la) | set(lb))
    only_a, only_b = [u for u in urls if u not in lb], [u for u in urls if u not in la]
    diff = [{"url": u, "a": la[u]["sha256"], "b": lb[u]["sha256"], "status": [la[u]["status"], lb[u]["status"]]}
            for u in urls if u in la and u in lb and (la[u]["sha256"], la[u]["status"]) != (lb[u]["sha256"], lb[u]["status"])]
    return {"a": a.name, "b": b.name, "urls_a": len(la), "urls_b": len(lb), "only_in_a": only_a, "only_in_b": only_b,
            "differing_bodies": diff, "identical_bodies": len(urls) - len(only_a) - len(only_b) - len(diff)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect")
    c.add_argument("--snapshot")
    bp = sub.add_parser("build")
    bp.add_argument("--snapshot", required=True)
    bp.add_argument("--expect-manifest-sha256", required=True)
    cp = sub.add_parser("compare")
    cp.add_argument("--a", required=True)
    cp.add_argument("--b", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "collect":
        snap = Path(a.snapshot) if a.snapshot else RAW_ROOT / f"edgar_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}"
        snap = snap if snap.is_absolute() else ROOT_DIR / snap
        try:
            st = collect(snap, EdgarClient())
        except (EdgarFatal, SnapshotFrozen) as e:
            print(f"COLLECT STOPPED: {e}; snapshot {snap} is resumable unless frozen", file=sys.stderr)
            return 1
        if not st["complete"]:                         # partial run: recorded, never hidden; becomes part of the manifest
            (snap / "status_last_run.json").write_text(json.dumps(st, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        print(json.dumps({"snapshot": str(snap), "complete": st["complete"], "failures": len(st["failures"]),
                          "manifest_sha256": st.get("manifest_sha256")}, indent=1))
        return 0 if st["complete"] else 1
    socket.socket.connect = _refuse
    if a.cmd == "build":
        snap = Path(a.snapshot)
        snap = snap if snap.is_absolute() else ROOT_DIR / snap
        out, files = write_dataset(snap, a.expect_manifest_sha256)
        v = json.loads(files["validation_report.json"])
        print(json.dumps({"out": str(out), "decision": v["decision"], "counts": v["counts"]}, indent=1))
        return 0
    res = compare(ROOT_DIR / a.a if not Path(a.a).is_absolute() else Path(a.a),
                  ROOT_DIR / a.b if not Path(a.b).is_absolute() else Path(a.b))
    print(json.dumps(res, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
